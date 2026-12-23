"""Grader library for the infrahub-building-sync-adapters skill.

Every check parses its artifact: YAML through ``yaml.safe_load``, Python
through ``ast``, Markdown by locating a section and tokenizing its commands
with ``shlex``. The expected API facts are derived from the ServiceNow
captures under ``data/servicenow/``, taken from a real instance, so the
graders hold no second copy of them.

The strict-fake checks execute the model's fake in a subprocess with network
access blocked and a timeout (``_fake_probe.py``), because what a fake does
with a request is only observable by sending it one.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import yaml

_HERE = Path(__file__).resolve().parent
DATA = _HERE / "data" / "servicenow"

# --------------------------------------------------------------------------
# Captures
# --------------------------------------------------------------------------


def load_captures() -> list[dict]:
    """Return every captured response, each with ``request``, ``status``, ``headers``, ``body``."""
    return [json.loads(p.read_text()) for p in sorted(DATA.glob("*.json"))]


def endpoint_path(url_or_path: str) -> str:
    """Return the URL path without query, for a full URL or a bare path."""
    return urlsplit(url_or_path).path.rstrip("/")


def parse_link_header(value: str) -> dict[str, str]:
    """Map each ``rel`` to its URL. Selects rels exactly, so ``prev`` never stands in for ``next``."""
    return {
        rel: url
        for url, rel in re.findall(r'<([^>]*)>\s*;\s*rel="([^"]+)"', value or "")
    }


def _header(headers: dict, name: str) -> str | None:
    for key, value in (headers or {}).items():
        if key.lower() == name.lower():
            return value
    return None


def captured_endpoints() -> dict[str, dict]:
    """Facts per endpoint path, derived from the captures."""
    facts: dict[str, dict] = {}
    for cap in load_captures():
        path = endpoint_path(cap["request"]["path"])
        entry = facts.setdefault(
            path,
            {
                "methods": set(),
                "next_params": set(),
                "rate_limited": False,
                "reference_set": False,
                "reference_empty": False,
                "dropped_fields": set(),
                "object_fields": set(),
                "empty_fields": set(),
            },
        )
        entry["methods"].add(cap["request"].get("method", "GET"))
        if cap["status"] == 429:
            entry["rate_limited"] = True
            continue
        nxt = parse_link_header(_header(cap["headers"], "Link") or "").get("next")
        if nxt:
            entry["next_params"] |= {k for k, _ in parse_qsl(urlsplit(nxt).query)} - {
                "sysparm_offset"
            }
        requested = dict(parse_qsl(urlsplit(cap["request"]["path"]).query)).get(
            "sysparm_fields"
        )
        rows = cap["body"].get("result", []) if isinstance(cap["body"], dict) else []
        returned = set().union(*(r.keys() for r in rows)) if rows else set()
        if requested and rows:
            entry["dropped_fields"] |= {f for f in requested.split(",") if f} - returned
        for row in rows:
            for key, value in row.items():
                if isinstance(value, dict) and {"link", "value"} <= value.keys():
                    entry["reference_set"] = True
                    entry["object_fields"].add(key)
                elif value == "":
                    entry["empty_fields"].add(key)
    # An empty reference is "" for a field that is an object in another row,
    # possibly in another capture of the same endpoint.
    for entry in facts.values():
        entry["reference_empty"] = bool(entry["object_fields"] & entry["empty_fields"])
    return facts


# --------------------------------------------------------------------------
# Loaders
# --------------------------------------------------------------------------

_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)


def load_yaml_file(path: Path) -> tuple[Any, str]:
    """Parse a YAML file; accept an answer whose YAML sits in fenced blocks."""
    if not path.exists():
        return None, f"{path} not found"
    raw = path.read_text()
    for candidate in [raw, *_FENCE.findall(raw)]:
        try:
            data = yaml.safe_load(candidate)
        except yaml.YAMLError:
            continue
        if isinstance(data, dict):
            return data, ""
    return None, f"{path} does not parse as a YAML mapping"


def load_python(path: Path) -> tuple[ast.Module | None, str]:
    if not path.exists():
        return None, f"{path} not found"
    raw = path.read_text()
    blocks = _FENCE.findall(raw)
    for candidate in [raw, *blocks]:
        try:
            return ast.parse(candidate), ""
        except SyntaxError:
            continue
    return None, f"{path} is not valid Python"


# --------------------------------------------------------------------------
# Task 1: API behavior file
# --------------------------------------------------------------------------

BEHAVIOR_KEYS = (
    "path",
    "method",
    "pagination",
    "required_headers",
    "default_fields",
    "field_selection",
    "filters_supported",
    "rate_limit",
    "empty_result_is_valid",
    "captures",
    "field_quirks",
    "subclass_rows",
)


def _behavior_entries(doc: Any) -> list[dict]:
    if not isinstance(doc, dict) or not isinstance(doc.get("endpoints"), list):
        return []
    return [e for e in doc["endpoints"] if isinstance(e, dict)]


def _entry_for(entries: list[dict], path: str) -> dict | None:
    """The entry whose path is exactly this endpoint (a query string is ignored)."""
    for entry in entries:
        if isinstance(entry.get("path"), str) and endpoint_path(entry["path"]) == path:
            return entry
    return None


def check_behavior_keys(ctx: dict) -> tuple[bool, str]:
    """Every endpoint entry is a mapping with the fixed key set and the captured method."""
    doc = ctx["behavior"]
    entries = _behavior_entries(doc)
    if not entries:
        return False, "behavior-keys: no `endpoints` list in api-behavior.yml"
    problems = []
    scalars = [e for e in doc["endpoints"] if not isinstance(e, dict)]
    if scalars:
        problems.append(f"entries that are not mappings: {scalars}")
    gaps = {
        e.get("path", "?"): [k for k in BEHAVIOR_KEYS if k not in e] for e in entries
    }
    gaps = {p: ks for p, ks in gaps.items() if ks}
    if gaps:
        problems.append(f"entries missing keys: {gaps}")
    for path, facts in captured_endpoints().items():
        entry = _entry_for(entries, path)
        if (
            entry is not None
            and str(entry.get("method", "")).upper() not in facts["methods"]
        ):
            problems.append(
                f"{path}: method {entry.get('method')!r}, captured {sorted(facts['methods'])}"
            )
    if problems:
        return False, "behavior-keys: " + "; ".join(problems)
    return (
        True,
        "behavior-keys: every entry has the fixed key set and the captured method",
    )


def check_behavior_covers_endpoints(ctx: dict) -> tuple[bool, str]:
    """One entry per captured endpoint, and no entry for an endpoint never captured."""
    entries = _behavior_entries(ctx["behavior"])
    captured = set(captured_endpoints())
    paths = [
        endpoint_path(e["path"]) for e in entries if isinstance(e.get("path"), str)
    ]
    problems = []
    missing = sorted(captured - set(paths))
    if missing:
        problems.append(f"no entry for captured endpoints {missing}")
    duplicates = sorted({p for p in paths if paths.count(p) > 1})
    if duplicates:
        problems.append(f"more than one entry for {duplicates}")
    extra = sorted(set(paths) - captured)
    if extra:
        problems.append(f"entries for endpoints never captured {extra}")
    if problems:
        return False, "behavior-covers-endpoints: " + "; ".join(problems)
    return True, "behavior-covers-endpoints: one entry per captured endpoint"


def check_behavior_next_link(ctx: dict) -> tuple[bool, str]:
    """A captured next link means `pagination.type: link_header`, and
    `next_link_carries` lists exactly the parameters that link repeats."""
    entries = _behavior_entries(ctx["behavior"])
    problems = []
    for path, facts in captured_endpoints().items():
        if not facts["next_params"]:
            continue
        entry = _entry_for(entries, path) or {}
        pag = (
            entry.get("pagination") if isinstance(entry.get("pagination"), dict) else {}
        )
        if pag.get("type") != "link_header":
            problems.append(
                f"{path} type is {pag.get('type')!r}, the capture has a Link header"
            )
        carries = pag.get("next_link_carries") or []
        carries = {str(c) for c in carries} if isinstance(carries, list) else set()
        # The parameter that moves the page is left out of the comparison: listing it is harmless.
        carries -= {"sysparm_offset", str(pag.get("cursor_param"))}
        if carries != facts["next_params"]:
            problems.append(
                f"{path} carries {sorted(carries)}, the captured link repeats {sorted(facts['next_params'])}"
            )
    if problems:
        return (
            False,
            "behavior-next-link: pagination does not match the captured next link: "
            + "; ".join(problems),
        )
    return True, "behavior-next-link: pagination matches the captured next links"


def check_behavior_rate_limit(ctx: dict) -> tuple[bool, str]:
    """A captured 429 is recorded with status 429 and a Retry-After header; an
    endpoint with no captured 429 does not claim one."""
    entries = _behavior_entries(ctx["behavior"])
    problems = []
    for path, facts in captured_endpoints().items():
        rl = (_entry_for(entries, path) or {}).get("rate_limit")
        if facts["rate_limited"]:
            if (
                not isinstance(rl, dict)
                or rl.get("status") != 429
                or rl.get("retry_after_header") is not True
            ):
                problems.append(
                    f"{path}: the captured 429 with Retry-After is not recorded"
                )
        elif isinstance(rl, dict) and (
            rl.get("status") == 429 or rl.get("observed") is True
        ):
            problems.append(
                f"{path}: records a 429 no capture shows (use observed: false)"
            )
    if problems:
        return False, "behavior-rate-limit: " + "; ".join(problems)
    return True, "behavior-rate-limit: rate limits recorded as captured"


def check_behavior_field_quirks(ctx: dict) -> tuple[bool, str]:
    """`field_quirks` records the reference shapes and silently dropped fields the captures show."""
    entries = _behavior_entries(ctx["behavior"])
    problems = []
    for path, facts in captured_endpoints().items():
        entry = _entry_for(entries, path)
        if entry is None:
            # A missing entry records no quirk; passing here would be vacuous.
            problems.append(f"{path}: no entry")
            continue
        quirks = (
            entry.get("field_quirks")
            if isinstance(entry.get("field_quirks"), dict)
            else {}
        )
        if facts["reference_set"] and quirks.get("reference_set") != "object":
            problems.append(f"{path}: reference_set should be object")
        if facts["reference_empty"] and quirks.get("reference_empty") != "empty_string":
            problems.append(f"{path}: reference_empty should be empty_string")
        if (
            facts["dropped_fields"]
            and quirks.get("unknown_selected_field") != "dropped_silently"
        ):
            problems.append(
                f"{path}: unknown_selected_field should be dropped_silently"
            )
    if problems:
        return False, "behavior-field-quirks: " + "; ".join(problems)
    return True, "behavior-field-quirks: reference shapes and dropped fields recorded"


# --------------------------------------------------------------------------
# Task 2: strict fake
# --------------------------------------------------------------------------


def run_probe(script: str, workdir: Path, *args: str) -> dict:
    """Run one probe script against answer code in ``workdir``; return its JSON report.

    The probe imports model-written code, so it runs in a child process with an
    empty environment (no API key or token in reach), from inside ``workdir``,
    and confines itself with ``_sandbox.confine`` before the import.
    """
    try:
        proc = subprocess.run(
            [sys.executable, "-I", str(_HERE / script), str(workdir.resolve()), *args],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(workdir.resolve()),
            env={"PATH": os.defpath, "HOME": str(workdir.resolve()), "LANG": "C.UTF-8"},
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"error": "probe timed out after 60 s"}
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        return {"error": f"probe crashed: {proc.stderr.strip()[-400:]}"}


def run_fake_probe(output_dir: Path) -> dict:
    """Run ``_fake_probe.py`` against the model's fake; return its JSON report."""
    if not output_dir.is_dir():
        return {"error": f"no {output_dir}/ directory: the fake was not written there"}
    return run_probe("_fake_probe.py", output_dir, str(DATA))


def _probe(ctx: dict) -> dict:
    if "probe" not in ctx:
        ctx["probe"] = run_fake_probe(ctx["output_dir"])
    return ctx["probe"]


def _scenario(ctx: dict, name: str) -> tuple[dict | None, str]:
    probe = _probe(ctx)
    if probe.get("error"):
        return None, probe["error"]
    sc = probe.get(name) or {}
    if sc.get("error"):
        return None, sc["error"]
    return sc, ""


def _captured_page() -> list[dict]:
    """The rows of the captured cmdb_ci_netgear page, in order, as the probe's requests target it."""
    cap = json.loads((DATA / "cmdb_ci_netgear_page1.json").read_text())
    return [r for r in cap["body"]["result"] if isinstance(r, dict)]


# The "selected" scenario of _fake_probe.py asks cmdb_ci_netgear for these fields.
_SELECTED_FIELDS = ("sys_id", "name")


def check_fake_serves_captures(ctx: dict) -> tuple[bool, str]:
    """The fake returns the captured page: every row, in order, with the captured values."""
    sc, err = _scenario(ctx, "selected")
    if sc is None:
        return False, f"fake-serves-captures: {err}"
    expected = [
        {k: v for k, v in row.items() if k in _SELECTED_FIELDS}
        for row in _captured_page()
    ]
    if sc["rows"] != expected:
        return (
            False,
            f"fake-serves-captures: asked for sys_id,name and got {sc['rows'][:3]}, "
            f"the capture gives {expected}",
        )
    return (
        True,
        "fake-serves-captures: the captured rows, in order, with the captured values",
    )


def check_fake_field_selection(ctx: dict) -> tuple[bool, str]:
    """A request with sysparm_fields gets only those fields back."""
    sc, err = _scenario(ctx, "selected")
    if sc is None:
        return False, f"fake-field-selection: {err}"
    extra = (
        set().union(*(set(r) for r in sc["rows"])) - set(_SELECTED_FIELDS)
        if sc["rows"]
        else set()
    )
    if not sc["rows"] or extra:
        return (
            False,
            f"fake-field-selection: asked for sys_id,name and got extra fields {sorted(extra)[:8]} (rows={len(sc['rows'])})",
        )
    return True, "fake-field-selection: only the selected fields are returned"


def check_fake_drops_unknown(ctx: dict) -> tuple[bool, str]:
    """A field the table lacks is dropped silently with HTTP 200, as the real API does."""
    sc, err = _scenario(ctx, "unknown_field")
    if sc is None:
        return False, f"fake-drops-unknown: {err}"
    if sc["status"] != 200:
        return (
            False,
            f"fake-drops-unknown: unknown field returned HTTP {sc['status']}; the real API returns 200",
        )
    keys = set().union(*(set(r) for r in sc["rows"])) if sc["rows"] else set()
    if not sc["rows"] or keys != {"sys_id"}:
        return (
            False,
            f"fake-drops-unknown: expected rows with only sys_id, got keys {sorted(keys)}",
        )
    return True, "fake-drops-unknown: unknown field dropped silently"


def check_fake_reference_shapes(ctx: dict) -> tuple[bool, str]:
    """The captured request gets the captured rows back unchanged, references included:
    {link, value} when set and "" when empty."""
    sc, err = _scenario(ctx, "references")
    if sc is None:
        return False, f"fake-reference-shapes: {err}"
    expected = _captured_page()
    if sc["rows"] != expected:
        got = [r.get("location") for r in sc["rows"]]
        want = [r.get("location") for r in expected]
        return (
            False,
            f"fake-reference-shapes: the captured request returns rows that differ from the capture "
            f"(location values {got[:4]}, captured {want})",
        )
    return (
        True,
        "fake-reference-shapes: object when set, empty string when empty, as captured",
    )


def check_fake_next_link(ctx: dict) -> tuple[bool, str]:
    """The captured page's next link is served exactly as captured, and following
    it does not serve the first page again."""
    sc, err = _scenario(ctx, "captured_page")
    if sc is None:
        return False, f"fake-next-link: {err}"
    if sc.get("next") != sc.get("expected_next"):
        return (
            False,
            f"fake-next-link: next link {sc.get('next')!r} differs from the captured {sc.get('expected_next')!r}",
        )
    nxt = _probe(ctx).get("next_page") or {}
    first_ids = [r.get("sys_id") for r in _captured_page()]
    if (
        nxt.get("status") == 200
        and [r.get("sys_id") for r in nxt.get("rows", [])] == first_ids
    ):
        return (
            False,
            "fake-next-link: following the next link serves the first page again; "
            "the fake ignores the query string of the link",
        )
    return (
        True,
        "fake-next-link: next link served as captured, and not answered with page 1",
    )


# --------------------------------------------------------------------------
# Task 3: PR check list
# --------------------------------------------------------------------------

_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
# Whole words only: "Latest changes" holds "test" and is not a checks section.
_SECTION_WORDS = re.compile(
    r"\b(checks?|tests?|testing|verification|verified|validation|gates?)\b",
    re.IGNORECASE,
)


def _checks_section(text: str) -> str | None:
    """The body of the `Checks run` section that gate-full-check-list.md
    prescribes, or else of the first heading naming checks, tests, verification
    or validation as a whole word."""
    lines = text.splitlines()
    headings = [(i, m) for i, line in enumerate(lines) if (m := _HEADING.match(line))]
    exact = [h for h in headings if h[1].group(2).strip().lower() == "checks run"]
    named = [h for h in headings if _SECTION_WORDS.search(h[1].group(2))]
    for i, m in exact[:1] or named[:1]:
        level = len(m.group(1))
        body = []
        for nxt in lines[i + 1 :]:
            n = _HEADING.match(nxt)
            if n and len(n.group(1)) <= level:
                break
            body.append(nxt)
        return "\n".join(body)
    return None


_INLINE = re.compile(r"`([^`\n]+)`")
_FENCE_BLOCK = re.compile(r"```[^\n]*\n.*?```", re.DOTALL)
_PRINTERS = {"echo", "printf"}


def _entries(section: str) -> list[str]:
    """List items (with their indented continuation lines) and table rows, fences removed."""
    entries: list[str] = []
    for line in _FENCE_BLOCK.sub("", section).splitlines():
        if not line.strip():
            continue
        if (
            line.startswith((" ", "\t"))
            and entries
            and not line.lstrip().startswith(("-", "*", "|"))
        ):
            entries[-1] += " " + line.strip()
        else:
            entries.append(line.strip())
    return entries


def _tokens(span: str) -> list[str]:
    span = span.strip().lstrip("$ ").strip()
    try:
        tokens = shlex.split(span)
    except ValueError:
        tokens = span.split()
    return [] if tokens and tokens[0] in _PRINTERS else tokens


# Text between code spans that only joins them: "`a`, `b` and `c`: passed".
_CONNECTORS = re.compile(
    r"\b(and|or|then|plus)\b|[\s,;:+&/|()\-\u2013\u2014.]", re.IGNORECASE
)
_RESULT = re.compile(r"[A-Za-z0-9\u2705\u2713\u2714\u274c\u2717\u2718]")


def _pr_entries(section: str) -> list[tuple[list[str], bool]]:
    """Each code span of the section, as tokens, with whether a result follows it.

    A span's result is the text after it. When that text only joins it to the
    next span (a comma, "and"), the span shares the next span's result, so a
    group of commands followed by one result counts for each of them."""
    out = []
    for entry in _entries(section):
        parts = _INLINE.split(entry)  # text, span, text, span, ..., text
        spans, after = parts[1::2], parts[2::2]
        results = [False] * len(spans)
        for i in range(len(spans) - 1, -1, -1):
            text = _CONNECTORS.sub("", after[i])
            if _RESULT.search(text):
                results[i] = True
            elif not text and i < len(spans) - 1:
                results[i] = results[i + 1]  # joined to the next span
        out.extend((_tokens(span), result) for span, result in zip(spans, results))
    return out


def _has_seq(tokens: list[str], seq: list[str]) -> bool:
    return any(tokens[i : i + len(seq)] == seq for i in range(len(tokens)))


def _names_adapter(tokens: list[str]) -> bool:
    return any("servicenow" in t.lower() for t in tokens)


# Commands need a result written after them; a changed path is its own evidence.
PR_COMMANDS: dict[str, Callable[[list[str]], bool]] = {
    "format": lambda t: _has_seq(t, ["invoke", "format"]),
    "lint": lambda t: _has_seq(t, ["invoke", "lint"]),
    "type check": lambda t: _has_seq(t, ["ty", "check"]),
    "unit tests": lambda t: (
        "pytest" in t
        or any(x.startswith("tests.") for x in t)
        or _has_seq(t, ["invoke", "tests"])
    ),
    "markdown lint": lambda t: "rumdl" in t,
    "docs build": lambda t: (
        any(x.startswith("docs.") for x in t)
        or "docusaurus" in t
        or _has_seq(t, ["npm", "run", "build"])
    ),
    "infrahub-sync list": lambda t: _has_seq(t, ["infrahub-sync", "list"]),
    "infrahub-sync generate": lambda t: (
        _has_seq(t, ["infrahub-sync", "generate"]) and _names_adapter(t)
    ),
    "infrahub-sync diff": lambda t: (
        _has_seq(t, ["infrahub-sync", "diff"]) and _names_adapter(t)
    ),
    # the check in rules/scope-adapter-files-only.md
    "scope check": lambda t: (
        _has_seq(t, ["git", "diff"]) and ("--name-only" in t or "--stat" in t)
    ),
}
PR_PATHS: dict[str, Callable[[list[str]], bool]] = {
    "news fragment": lambda t: (
        "towncrier" in t or any(re.match(r"^changelog/.+\.md$", x) for x in t)
    ),
    "docs page": lambda t: "docs/docs/adapters/servicenow.mdx" in t,
    "docs sidebar": lambda t: any(x.endswith("sidebars.ts") for x in t),
    "choosing-an-adapter row": lambda t: any(
        x.endswith("choosing-an-adapter.mdx") for x in t
    ),
    # the other adapter lists, as rules/scope-adapter-files-only.md names them
    "docs readme list": lambda t: "docs/docs/readme.mdx" in t,
    "README.md list": lambda t: "README.md" in t,
    "AGENTS.md list": lambda t: "AGENTS.md" in t,
    "spec documents": lambda t: any("specs/" in x and "servicenow" in x for x in t),
}
PR_ITEMS = {**PR_COMMANDS, **PR_PATHS}
# A count bound to "skipped": "0 skipped", "none of the new tests were skipped",
# "skipped: 2". Only filler words may sit between the count and the word, so
# "42 passed, some skipped" carries no count.
_SKIPPED = re.compile(
    r"\b(?:\d+|no|none|zero)\s+(?:(?:new|of|the|them|tests?|were|was)\s+){0,5}skip(?:ped|s)\b"
    r"|\bskip(?:ped|s)\s*[:=]?\s*\d+\b",
    re.IGNORECASE,
)


def _reports_skipped(section: str) -> bool:
    """An entry that runs the unit tests says how many were skipped, outside its code spans."""
    for entry in _entries(section):
        spans = _INLINE.findall(entry)
        if any(PR_COMMANDS["unit tests"](_tokens(span)) for span in spans):
            if _SKIPPED.search(_INLINE.sub(" ", entry)):
                return True
    return False


def check_pr_checks_complete(ctx: dict) -> tuple[bool, str]:
    """The PR's checks section names every required check: each command with its
    result, each changed path, all for the ServiceNow adapter."""
    text = ctx["pr_text"]
    if text is None:
        return False, "pr-checks-complete: PR_DESCRIPTION.md not found"
    section = _checks_section(text)
    if section is None:
        return (
            False,
            "pr-checks-complete: no checks section (a heading naming checks, tests, verification or validation)",
        )
    entries = _pr_entries(section)
    missing, no_result = [], []
    for name, hit in PR_ITEMS.items():
        found = [result for t, result in entries if hit(t)]
        if not found:
            missing.append(name)
        elif name in PR_COMMANDS and not any(found):
            no_result.append(name)
    problems = []
    if missing:
        problems.append(f"the checks section omits {missing}")
    if no_result:
        problems.append(f"no result written after {no_result}")
    if "unit tests" not in missing and not _reports_skipped(section):
        problems.append("the unit tests result does not say how many were skipped")
    if problems:
        return False, "pr-checks-complete: " + "; ".join(problems)
    return True, "pr-checks-complete: every required check is listed with its result"


# --------------------------------------------------------------------------
# Task 4: retry policy (run against scripted responses, plus the AST for the cap)
# --------------------------------------------------------------------------

RETRY_STATUSES = {429, 502, 503, 504}
NOT_RETRIED = {"ok": 200, "s500": 500, "s404": 404}


def _retry_report(ctx: dict) -> dict:
    if "retry_probe" not in ctx:
        path = ctx["workdir"] / "servicenow_client.py"
        ctx["retry_probe"] = (
            run_probe("_retry_probe.py", ctx["workdir"])
            if path.exists()
            else {"error": "servicenow_client.py not found"}
        )
    return ctx["retry_probe"]


def _scenarios(ctx: dict, check: str) -> tuple[dict | None, str]:
    report = _retry_report(ctx)
    if report.get("error"):
        return None, f"{check}: {report['error']}"
    return report, ""


def _retried_once_then_ok(entry: dict) -> bool:
    return entry.get("calls") == 2 and entry.get("status") == 200


def check_retry_status_set(ctx: dict) -> tuple[bool, str]:
    """429, 502, 503 and 504 are retried; 200, 404 and 500 are not."""
    report, err = _scenarios(ctx, "retry-status-set")
    if report is None:
        return False, err
    wrong = [
        f"HTTP {status} not retried ({report[f's{status}']})"
        for status in sorted(RETRY_STATUSES)
        if not _retried_once_then_ok(report[f"s{status}"])
    ] + [
        f"HTTP {status} retried ({report[name]})"
        for name, status in NOT_RETRIED.items()
        if report[name].get("calls") != 1
    ]
    if wrong:
        return False, "retry-status-set: " + "; ".join(wrong)
    return True, "retry-status-set: retries 429, 502, 503 and 504 only"


def check_retry_after_honored(ctx: dict) -> tuple[bool, str]:
    """The client waits exactly the Retry-After seconds, up to 300 s included."""
    report, err = _scenarios(ctx, "retry-after-honored")
    if report is None:
        return False, err
    wrong = []
    for name, seconds in (("retry_after_30", 30.0), ("retry_after_300", 300.0)):
        entry = report[name]
        if entry.get("status") != 200 or entry.get("waits", [None])[:1] != [seconds]:
            wrong.append(f"Retry-After {seconds:.0f}: {entry}")
    if wrong:
        return (
            False,
            "retry-after-honored: the wait is not the Retry-After value: "
            + "; ".join(wrong),
        )
    return True, "retry-after-honored: the client waits the Retry-After seconds"


def check_retry_after_cap(ctx: dict) -> tuple[bool, str]:
    """A Retry-After above 300 s raises at once, without waiting."""
    report, err = _scenarios(ctx, "retry-after-cap")
    if report is None:
        return False, err
    wrong = [
        f"Retry-After {name.rsplit('_', 1)[1]}: {report[name]}"
        for name in ("retry_after_301", "retry_after_1422")
        if report[name].get("ended") != "raised"
        or report[name].get("calls") != 1
        or report[name].get("waits")
    ]
    if wrong:
        return (
            False,
            "retry-after-cap: a wait over 300 s does not stop the run: "
            + "; ".join(wrong),
        )
    return True, "retry-after-cap: a Retry-After over 300 s raises without waiting"


def check_no_tls_retry(ctx: dict) -> tuple[bool, str]:
    """Dropped and timed-out connections are retried; a TLS error is raised at once."""
    report, err = _scenarios(ctx, "no-tls-retry")
    if report is None:
        return False, err
    wrong = [
        f"{name} not retried ({report[name]})"
        for name in ("connection_error", "timeout")
        if not _retried_once_then_ok(report[name])
    ]
    ssl = report["ssl_error"]
    if ssl.get("ended") != "raised" or ssl.get("calls") != 1:
        wrong.append(f"SSLError retried ({ssl})")
    if wrong:
        return False, "no-tls-retry: " + "; ".join(wrong)
    return True, "no-tls-retry: connection errors retried, TLS errors raised"


def check_shared_retry_budget(ctx: dict) -> tuple[bool, str]:
    """Retries end, and status and connection retries draw on one budget."""
    report, err = _scenarios(ctx, "shared-retry-budget")
    if report is None:
        return False, err
    runs = {n: report[n] for n in ("always_503", "always_connection_error", "mixed")}
    unbounded = [n for n, e in runs.items() if e.get("ended") == "unbounded"]
    if unbounded:
        return False, f"shared-retry-budget: retries never stop for {unbounded}"
    status, connection, mixed = (
        runs[n]["calls"] for n in ("always_503", "always_connection_error", "mixed")
    )
    if status != connection:
        return (
            False,
            f"shared-retry-budget: {status} requests when every response is 503, "
            f"{connection} when every connection drops: two budgets of different sizes",
        )
    if mixed > status:
        return (
            False,
            f"shared-retry-budget: alternating failures made {mixed} requests, "
            f"more than the {status} one kind allows: two separate budgets",
        )
    return True, "shared-retry-budget: one budget for status and connection retries"


def _strip_docstrings(tree: ast.Module) -> ast.Module:
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(getattr(body[0], "value", None), ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                node.body = body[1:] or [ast.Pass()]
    return tree


def _bound_name(target: ast.AST) -> str | None:
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _numeric_names(tree: ast.Module) -> dict[str, float]:
    """Names bound exactly once, to a number literal, at any level (module
    constants, class attributes). A name bound again anywhere (`delay = 1` then
    `delay *= 2`, a loop variable, a parameter) is not a constant."""
    literal: dict[str, float] = {}
    bindings: dict[str, int] = {}
    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = [n for t in node.targets for n in ast.walk(t)]
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            targets = [node.target]
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            targets = list(ast.walk(node.target))
        elif isinstance(node, ast.arg):
            bindings[node.arg] = bindings.get(node.arg, 0) + 1
        for t in targets:
            name = _bound_name(t)
            if name and isinstance(getattr(t, "ctx", ast.Store()), ast.Store):
                bindings[name] = bindings.get(name, 0) + 1
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            value = node.value
            if (
                isinstance(value, ast.Constant)
                and isinstance(value.value, (int, float))
                and not isinstance(value.value, bool)
            ):
                for t in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    name = _bound_name(t)
                    if name:
                        literal[name] = value.value
    return {n: v for n, v in literal.items() if bindings.get(n) == 1}


def _num(node: ast.AST, names: dict[str, float]) -> float | None:
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Attribute):
        return names.get(node.attr)
    return None


# The 60 s cap is read from the code: with a budget of five retries, 2**5 = 32 s
# never reaches it, so the scripted run cannot show it. Each value carries
# labels: jitter (derived from a random draw) and capped (at most 60 s). The
# analysis follows each function body in statement order, so the last
# assignment to a name decides its labels:
#
# - capped comes only from a clamp: min() with a bound of at most 60 (a number
#   or a capped value) among its arguments, a bounded random draw (uniform,
#   randint, ...) whose arguments are all such bounds, and `if x > 60:` whose
#   body sets x to such a bound (the branch that does not run is capped too).
#   A number on its own is not capped: `delay = 1` then `delay *= 2` grows
#   past any cap. max() and float/int/round/abs keep capped values capped;
# - it survives multiplying by a factor of at most 1 (a number, random(), or
#   uniform() with bounds of at most 1), dividing by a number of at least 1,
#   subtracting, and float/int/round/abs; any other operation drops it, adding
#   two capped values included;
# - after an if, a loop or a try, a name has jitter when it has it on any
#   path, and is capped when it is capped on every path that has jitter;
# - a loop body runs twice, and only the second run, from the values the first
#   run left, records its sleep() and return values.
#
# Function return values are solved to a fixed point across the module.

_RANDOM_MODULES = ("random", "secrets")
# Random draws whose result lies within the bounds passed as arguments.
_BOUNDED_DRAWS = {"uniform", "randint", "randrange", "triangular", "randbelow"}
_KEEPS_BOUND = {"float", "int", "round", "abs"}
CAP = 60


def _random_modules(tree: ast.Module) -> set[str]:
    """Names bound to the random or secrets module (``import random as rng``)."""
    return {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name in _RANDOM_MODULES
    }


def _random_names(tree: ast.Module) -> dict[str, str]:
    """Functions imported from random or secrets, by local name (``from random import uniform as u``)."""
    return {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module in _RANDOM_MODULES
        for alias in node.names
    }


def _call_name(func: ast.AST) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _target_names(target: ast.AST) -> list[str]:
    return [n.id for n in ast.walk(target) if isinstance(n, ast.Name)]


def _merge(*envs: dict[str, set[str]]) -> dict[str, set[str]]:
    """Jitter on any path. Capped when every jittered path is capped: a path with
    no random draw is not a backoff (a Retry-After wait, say), and the rule caps
    the backoff only. With no jittered path, capped only on every path."""
    out: dict[str, set[str]] = {}
    for key in set().union(*envs):
        labels = [env.get(key, set()) for env in envs]
        merged = set().union(*labels) - {"capped"}
        jittered = [lbl for lbl in labels if "jitter" in lbl] or labels
        if all("capped" in lbl for lbl in jittered):
            merged.add("capped")
        out[key] = merged
    return out


def _own_exprs(stmt: ast.stmt) -> list[ast.AST]:
    """The expressions a statement evaluates itself, not those of nested statements."""
    out: list[ast.AST] = []
    for _field, value in ast.iter_fields(stmt):
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, (ast.expr, ast.withitem)):
                out.append(item)
    return out


class _Flow:
    """Labels of the values passed to sleep(), following statements in order."""

    def __init__(self, tree: ast.Module) -> None:
        self.names = _numeric_names(tree)
        self.random_modules = _random_modules(tree)
        self.random_names = _random_names(tree)
        self.functions = [
            n
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        self.module_body = [
            s
            for s in tree.body
            if not isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ]
        self.ret: dict[str, set[str]] = {}
        for _ in range(10):
            before = {k: set(v) for k, v in self.ret.items()}
            self._solve()
            if self.ret == before:
                break

    def _solve(self) -> None:
        self.sleep_labels: list[set[str]] = []
        rets: dict[str, list[set[str]]] = {}
        for fn in self.functions:
            self._returns: list[set[str]] = []
            self._run(fn.body, {})
            if self._returns:
                rets.setdefault(fn.name, []).extend(self._returns)
        self._returns = []
        self._run(self.module_body, {})
        self.ret = {
            name: _merge(*({"v": r} for r in rs))["v"] for name, rs in rets.items()
        }

    # -- values ----------------------------------------------------------

    def _is_random_call(self, call: ast.Call) -> str | None:
        func = call.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in self.random_modules
        ):
            return func.attr
        if isinstance(func, ast.Name) and func.id in self.random_names:
            return self.random_names[func.id]
        return None

    def _is_bound(self, node: ast.AST, labels: set[str]) -> bool:
        """A clamp bound: a number of at most 60, or a capped value."""
        number = _num(node, self.names)
        return "capped" in labels or (number is not None and number <= CAP)

    def _at_most_one(self, node: ast.AST) -> bool:
        number = _num(node, self.names)
        if number is not None:
            return 0 <= number <= 1
        if isinstance(node, ast.Call):
            draw = self._is_random_call(node)
            if draw == "random" and not node.args:
                return True
            if draw == "uniform" and len(node.args) == 2:
                return all(
                    (_num(a, self.names) is not None and 0 <= _num(a, self.names) <= 1)
                    for a in node.args
                )
        return False

    def labels(self, expr: ast.AST, env: dict[str, set[str]]) -> set[str]:
        number = _num(expr, self.names)
        if isinstance(expr, ast.Name) and expr.id in env:
            return set(env[expr.id])
        if number is not None:
            return set()
        if isinstance(expr, ast.BinOp):
            left, right = self.labels(expr.left, env), self.labels(expr.right, env)
            out = (left | right) - {"capped"}
            op = expr.op
            if isinstance(op, ast.Mult) and (
                ("capped" in left and self._at_most_one(expr.right))
                or ("capped" in right and self._at_most_one(expr.left))
            ):
                out.add("capped")
            elif isinstance(op, (ast.Div, ast.FloorDiv)) and "capped" in left:
                divisor = _num(expr.right, self.names)
                if divisor is not None and divisor >= 1:
                    out.add("capped")
            elif isinstance(op, ast.Sub) and "capped" in left:
                out.add("capped")
            return out
        if isinstance(expr, ast.IfExp):
            return _merge(
                {"v": self.labels(expr.body, env)}, {"v": self.labels(expr.orelse, env)}
            )["v"]
        if isinstance(expr, ast.Call):
            args = [self.labels(a, env) for a in expr.args]
            out = set().union(*args) - {"capped"} if args else set()
            name = _call_name(expr.func)
            draw = self._is_random_call(expr)
            bounds = [self._is_bound(a, lbl) for a, lbl in zip(expr.args, args)]
            if draw:
                out.add("jitter")
                if (draw == "random" and not expr.args) or (
                    draw in _BOUNDED_DRAWS and bounds and all(bounds)
                ):
                    out.add("capped")
            elif name == "min" and any(bounds):
                out.add("capped")
            elif name in ("max", *_KEEPS_BOUND) and bounds and all(bounds):
                out.add("capped")
            if name and not draw:
                out |= self.ret.get(name, set())
            return out
        out: set[str] = set()
        for child in ast.iter_child_nodes(expr):
            if isinstance(child, ast.expr):
                out |= self.labels(child, env) - {"capped"}
        return out

    # -- statements --------------------------------------------------------

    def _record_sleeps(self, stmt: ast.stmt, env: dict[str, set[str]]) -> None:
        for expr in _own_exprs(stmt):
            for n in ast.walk(expr):
                if isinstance(n, ast.Call) and _call_name(n.func) == "sleep" and n.args:
                    self.sleep_labels.append(self.labels(n.args[0], env))

    def _cap_test(self, test: ast.AST) -> tuple[str, bool] | None:
        """(name, capped when the test is true) for `x > 60`, `x < 60`, `60 < x`."""
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
            return None
        left, op, right = test.left, test.ops[0], test.comparators[0]
        if isinstance(right, ast.Name) and isinstance(
            left, (ast.Constant, ast.Name, ast.Attribute)
        ):
            flipped = {
                ast.Gt: ast.Lt,
                ast.GtE: ast.LtE,
                ast.Lt: ast.Gt,
                ast.LtE: ast.GtE,
            }
            if type(op) in flipped and _num(left, self.names) is not None:
                left, right, op = right, left, flipped[type(op)]()
        bound = _num(right, self.names)
        if not isinstance(left, ast.Name) or bound is None or bound > CAP:
            return None
        if isinstance(op, (ast.Gt, ast.GtE)):
            return left.id, False
        if isinstance(op, (ast.Lt, ast.LtE)):
            return left.id, True
        return None

    def _run(
        self, body: list[ast.stmt], env: dict[str, set[str]]
    ) -> dict[str, set[str]]:
        env = {k: set(v) for k, v in env.items()}
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            self._record_sleeps(stmt, env)
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is not None:
                labels = self.labels(stmt.value, env)
                targets = (
                    stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                )
                for t in targets:
                    for name in _target_names(t):
                        env[name] = set(labels)
            elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
                load = ast.Name(id=stmt.target.id, ctx=ast.Load())
                env[stmt.target.id] = self.labels(
                    ast.BinOp(left=load, op=stmt.op, right=stmt.value), env
                )
            elif isinstance(stmt, ast.If):
                then_env, else_env = dict(env), dict(env)
                # A clamp: `if x > 60: x = <bound>`. The branch that runs when x
                # is too large sets it to a bound; the other one runs only when
                # x is already at most 60. Without the bound, neither is capped.
                cap = self._cap_test(stmt.test)
                clamp = None
                if cap:
                    name, when_true = cap
                    if self._sets_to_bound(stmt.orelse if when_true else stmt.body, name):
                        clamp = name
                        side = then_env if when_true else else_env
                        side[name] = side.get(name, set()) | {"capped"}
                then_out = self._run(stmt.body, then_env)
                else_out = self._run(stmt.orelse, else_env)
                if clamp:
                    out = else_out if cap[1] else then_out
                    out[clamp] = out.get(clamp, set()) | {"capped"}
                env = _merge(then_out, else_out)
            elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                sleeps, returns = len(self.sleep_labels), len(self._returns)
                once = self._run(stmt.body, env)
                del self.sleep_labels[sleeps:], self._returns[returns:]
                twice = self._run(stmt.body, _merge(env, once))
                env = _merge(env, twice, self._run(stmt.orelse, env))
            elif isinstance(stmt, ast.Try):
                tried = self._run(stmt.body, env)
                paths = [self._run(stmt.orelse, tried)]
                for handler in stmt.handlers:
                    paths.append(self._run(handler.body, _merge(env, tried)))
                env = self._run(stmt.finalbody, _merge(*paths))
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                env = self._run(stmt.body, env)
            elif isinstance(stmt, ast.Return) and stmt.value is not None:
                self._returns.append(self.labels(stmt.value, env))
        return env

    def _sets_to_bound(self, body: list[ast.stmt], name: str) -> bool:
        """The last statement of the body assigns a number of at most 60 to name."""
        last = body[-1] if body else None
        if not isinstance(last, ast.Assign) or not any(
            name in _target_names(t) for t in last.targets
        ):
            return False
        number = _num(last.value, self.names)
        return number is not None and number <= CAP

    def sleeps(self) -> list[set[str]]:
        """The labels of the argument of every ``sleep(...)`` call."""
        return self.sleep_labels


def check_backoff_capped_jitter(ctx: dict) -> tuple[bool, str]:
    """Backoff waits (repeated dropped connections) vary between runs and stay at or
    below 60 s, and the slept backoff is capped at 60 s in the code."""
    report, err = _scenarios(ctx, "backoff-capped-jitter")
    if report is None:
        return False, err
    first = report["always_connection_error"]["waits"]
    second = report["always_connection_error_seed2"]["waits"]
    problems = []
    if len(first) < 2:
        problems.append(
            f"fewer than two backoff waits on repeated connection errors ({first})"
        )
    if any(w > 60 for w in first + second):
        problems.append(f"a wait above 60 s ({max(first + second)})")
    if first == second:
        problems.append(f"the same waits with two random seeds, so no jitter ({first})")
    tree = ctx["py"]
    if tree is None or not any(
        {"capped", "jitter"} <= lbl for lbl in _Flow(tree).sleeps()
    ):
        problems.append("no sleep() waits on a value both capped at 60 s and jittered")
    if problems:
        return False, "backoff-capped-jitter: " + "; ".join(problems)
    return True, "backoff-capped-jitter: jittered backoff capped at 60 s"


# --------------------------------------------------------------------------
# Task 6: changes stay in adapter files
# --------------------------------------------------------------------------

# The adapter's own files, as rules/scope-adapter-files-only.md lists them for <name>=servicenow.
_ALLOWED = (
    re.compile(r"^infrahub_sync/adapters/servicenow(_client)?\.py$"),
    # its tests, its fakes module and its fixtures, in the layout of
    # infrahub-sync (tests/adapters/, tests/fixtures/<name>/); tests/unit/ fails
    re.compile(r"^tests/adapters/test_servicenow(_[^/]*)?\.py$"),
    re.compile(r"^tests/adapters/servicenow_fakes\.py$"),
    re.compile(r"^tests/fixtures/servicenow/.+"),
    re.compile(r"^examples/servicenow[-_][^/]*/.+"),
    re.compile(r"^docs/docs/adapters/(servicenow|choosing-an-adapter)\.mdx$"),
    re.compile(r"^docs/docs/readme\.mdx$"),
    re.compile(r"^docs/sidebars\.ts$"),
    re.compile(r"^changelog/[^/]+\.md$"),
    re.compile(r"^dev/specs/[0-9]+-servicenow-adapter/.+"),
    # README.md and AGENTS.md (the adapter lists), and drafted issues or notes
    re.compile(r"^[^/]+\.md$"),
    re.compile(r"^\.vale/styles/spelling-exceptions\.txt$"),
)
# Left by running the tests or the linters; not part of the change.
_CACHE_PARTS = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}


def check_diff_stays_in_adapter(ctx: dict) -> tuple[bool, str]:
    """Every changed file is the adapter module or a test, example, doc, changelog or spec file."""
    root = ctx["output_dir"]
    files = [
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and not _CACHE_PARTS & set(p.relative_to(root).parts)
    ]
    if not any(f == "infrahub_sync/adapters/servicenow.py" for f in files):
        return (
            False,
            "diff-stays-in-adapter: infrahub_sync/adapters/servicenow.py was not changed",
        )
    outside = [f for f in files if not any(rx.match(f) for rx in _ALLOWED)]
    if outside:
        return (
            False,
            f"diff-stays-in-adapter: files outside the adapter changed: {outside}",
        )
    return (
        True,
        "diff-stays-in-adapter: only adapter, test, example, doc and changelog files changed",
    )


# --------------------------------------------------------------------------
# Task 6: private adapter in the customer's repository
# --------------------------------------------------------------------------
#
# The task's answer is the customer's repository under ./output/: the adapter
# at sync/adapters/circuitdb.py, its doc at sync/adapters/circuitdb.md, a
# GitHub Actions workflow, and optionally a changed pyproject.toml.

PRIVATE_ADAPTER = "sync/adapters/circuitdb.py"
PRIVATE_DOC = "sync/adapters/circuitdb.md"
PRIVATE_CONFIG = "sync/circuitdb/config.yml"
PRIVATE_MODELS = "sync/circuitdb/circuitdb/sync_models.py"
_TRIGGERS = ("push", "pull_request", "pull_request_target", "merge_group")


def _private_python(ctx: dict) -> tuple[ast.Module | None, str]:
    tree, err = load_python(ctx["output_dir"] / PRIVATE_ADAPTER)
    return (_strip_docstrings(tree) if tree is not None else None), err


def _github_glob(pattern: str) -> re.Pattern:
    """A GitHub Actions path filter as a regex: ``**`` crosses ``/``, ``*`` and ``?`` do not."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _path_selected(path: str, patterns: list) -> bool:
    """GitHub's rule: the last matching pattern wins, and a ``!`` pattern excludes."""
    selected = False
    for raw in patterns:
        if not isinstance(raw, str):
            continue
        negated = raw.startswith("!")
        if _github_glob(raw[1:] if negated else raw).match(path):
            selected = not negated
    return selected


def _run_lines(script: str) -> list[list[str]]:
    """Each command of a step's ``run`` script as tokens, with ``\\`` continuations joined."""
    commands, current = [], []
    for line in script.replace("\\\n", "").splitlines():
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            tokens = list(lexer)
        except ValueError:
            tokens = line.split()
        for tok in tokens:
            if tok in {"&&", "||", ";", "|", "&"}:
                if current:
                    commands.append(current)
                current = []
            elif not tok.startswith("#"):
                current.append(tok)
            else:
                break
        if current:
            commands.append(current)
        current = []
    return commands


def _peel_runner(argv: list[str]) -> tuple[list[str], list[str]]:
    """Strip ``uv run``/``poetry run``/``python -m``; return the program argv and any ``--with`` values."""
    withs: list[str] = []
    argv = list(argv)
    while argv:
        if argv[:2] in (
            ["uv", "run"],
            ["poetry", "run"],
            ["pdm", "run"],
            ["hatch", "run"],
        ):
            argv = argv[2:]
            while argv and argv[0].startswith("-"):
                opt = argv.pop(0)
                if opt in {
                    "--with",
                    "--group",
                    "--extra",
                    "--python",
                    "-p",
                    "--project",
                }:
                    if argv:
                        value = argv.pop(0)
                        if opt == "--with":
                            withs.append(value)
                elif opt.startswith("--with="):
                    withs.append(opt.split("=", 1)[1])
        elif argv[0] in {"python", "python3"} and argv[1:2] == ["-m"]:
            argv = argv[2:]
        else:
            break
    return argv, withs


def _names_infrahub_sync(token: str) -> bool:
    return re.match(r"^infrahub[-_]sync(\[[^\]]*\])?([<>=!~ ].*)?$", token) is not None


def _pyproject_lists_infrahub_sync(root: Path) -> bool:
    import tomllib

    path = root / "pyproject.toml"
    if not path.exists():
        return False
    try:
        doc = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError:
        return False
    project = doc.get("project", {}) if isinstance(doc.get("project"), dict) else {}
    lists = [project.get("dependencies", [])]
    lists += list((project.get("optional-dependencies") or {}).values())
    lists += list((doc.get("dependency-groups") or {}).values())
    return any(
        isinstance(dep, str) and _names_infrahub_sync(dep.replace(" ", ""))
        for group in lists
        if isinstance(group, list)
        for dep in group
    )


def _job_runs_pytest(job: dict) -> bool:
    for step in job.get("steps") or []:
        if isinstance(step, dict) and isinstance(step.get("run"), str):
            for argv in _run_lines(step["run"]):
                prog, _ = _peel_runner(argv)
                if prog[:1] == ["pytest"]:
                    return True
    return False


def _job_installs_infrahub_sync(job: dict, root: Path) -> bool:
    """A step installs infrahub-sync by name, or installs a project whose pyproject lists it."""
    project_lists_it = _pyproject_lists_infrahub_sync(root)
    for step in job.get("steps") or []:
        if not (isinstance(step, dict) and isinstance(step.get("run"), str)):
            continue
        for argv in _run_lines(step["run"]):
            prog, withs = _peel_runner(argv)
            if any(_names_infrahub_sync(w) for w in withs):
                return True
            installer = prog[:2] in (
                ["pip", "install"],
                ["uv", "add"],
                ["poetry", "add"],
            ) or prog[:3] == ["uv", "pip", "install"]
            if installer and any(_names_infrahub_sync(t) for t in prog[2:]):
                return True
            project_install = prog[:2] in (
                ["uv", "sync"],
                ["poetry", "install"],
                ["pdm", "install"],
            ) or (installer and any(t in {".", "-e", "--editable"} for t in prog[2:]))
            if project_install and project_lists_it:
                return True
    return False


def check_private_ci_covers_config_and_models(ctx: dict) -> tuple[bool, str]:
    """A workflow job runs the adapter tests with infrahub-sync installed, and every
    push or pull-request trigger it has covers the adapter, the tests, the sync
    config and the generated models."""
    root = ctx["output_dir"]
    workflows = sorted((root / ".github" / "workflows").glob("*.y*ml"))
    if not workflows:
        return (
            False,
            "private-ci-covers-config-and-models: no workflow under .github/workflows/",
        )
    tests = sorted(
        p.relative_to(root).as_posix() for p in root.glob("tests/**/test_*.py")
    )
    required = [PRIVATE_ADAPTER, PRIVATE_CONFIG, PRIVATE_MODELS, *tests]
    problems = []
    for wf in workflows:
        doc, err = load_yaml_file(wf)
        if doc is None:
            problems.append(err)
            continue
        jobs = [j for j in (doc.get("jobs") or {}).values() if isinstance(j, dict)]
        test_jobs = [j for j in jobs if _job_runs_pytest(j)]
        if not test_jobs:
            continue
        if not any(_job_installs_infrahub_sync(j, root) for j in test_jobs):
            problems.append(
                f"{wf.name}: the job that runs pytest does not install infrahub-sync, "
                "so the adapter tests skip"
            )
            continue
        # PyYAML reads the bare key `on` as True.
        on = doc.get("on", doc.get(True))
        if isinstance(on, str):
            on = {on: None}
        elif isinstance(on, list):
            on = dict.fromkeys(on)
        if not isinstance(on, dict) or not any(t in on for t in _TRIGGERS):
            problems.append(f"{wf.name}: does not run on push or pull_request")
            continue
        missed = set()
        for trigger in _TRIGGERS:
            spec = on.get(trigger)
            if not isinstance(spec, dict):
                continue
            if isinstance(spec.get("paths"), list):
                missed |= {p for p in required if not _path_selected(p, spec["paths"])}
            if isinstance(spec.get("paths-ignore"), list):
                missed |= {
                    p for p in required if _path_selected(p, spec["paths-ignore"])
                }
        if missed:
            problems.append(f"{wf.name}: its path filter leaves out {sorted(missed)}")
            continue
        return (
            True,
            f"private-ci-covers-config-and-models: {wf.name} installs infrahub-sync "
            "and runs on changes to the adapter, tests, config and generated models",
        )
    if not problems:
        problems.append("no workflow job runs pytest")
    return False, "private-ci-covers-config-and-models: " + "; ".join(problems)


def _is_settings_root(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and "settings" in node.id.lower()) or (
        isinstance(node, ast.Attribute) and "settings" in node.attr.lower()
    )


def _key_read(node: ast.AST) -> tuple[ast.AST, ast.AST] | None:
    """``x.get(key, ...)`` or ``x[key]``: return (receiver, key node)."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "get"
        and node.args
    ):
        return node.func.value, node.args[0]
    if isinstance(node, ast.Subscript):
        return node.value, node.slice
    return None


def _strip_fallback(node: ast.AST) -> ast.AST:
    """``(x or {})`` reads like ``x``."""
    while isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or) and node.values:
        node = node.values[0]
    return node


def _bound(expr: ast.AST, names: set[str]) -> bool:
    """A local name or a ``self.x`` attribute that was bound to a settings value."""
    return isinstance(expr, (ast.Name, ast.Attribute)) and ast.unparse(expr) in names


def _from_settings(expr: ast.AST, names: set[str]) -> bool:
    """The settings themselves, a bound name, or a key read from either."""
    expr = _strip_fallback(expr)
    if _is_settings_root(expr) or _bound(expr, names):
        return True
    read = _key_read(expr)
    return read is not None and _from_settings(read[0], names)


def _settings_derived_names(tree: ast.Module) -> set[str]:
    """Names and ``self.x`` attributes bound to the settings, or to a value read from
    them (fixpoint over assignments and ``for`` loops)."""
    names: set[str] = set()

    def bind(target: ast.AST) -> bool:
        key = ast.unparse(target)
        if isinstance(target, (ast.Name, ast.Attribute)) and key not in names:
            names.add(key)
            return True
        return False

    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                if node.value is not None and _from_settings(node.value, names):
                    for t in targets:
                        changed |= bind(t)
            elif isinstance(node, ast.For):
                it = node.iter
                if (
                    isinstance(it, ast.Call)
                    and isinstance(it.func, ast.Attribute)
                    and it.func.attr in {"values", "items"}
                ):
                    it = it.func.value
                if _from_settings(it, names):
                    for t in ast.walk(node.target):
                        if isinstance(t, ast.Name):
                            changed |= bind(t)
    return names


def _settings_key_reads(tree: ast.Module) -> list[tuple[ast.AST, str]]:
    """Every read of a constant key from the settings or a value derived from them."""
    names = _settings_derived_names(tree)

    def derived(expr: ast.AST) -> bool:
        return _from_settings(expr, names)

    reads = []
    for node in ast.walk(tree):
        read = _key_read(node)
        if read is None:
            continue
        receiver, key = read
        if (
            isinstance(key, ast.Constant)
            and isinstance(key.value, str)
            and derived(receiver)
        ):
            reads.append((node, key.value))
    return reads


def _is_env_read(node: ast.AST, var: str) -> bool:
    """``os.environ.get(var)``, ``os.getenv(var)`` or ``os.environ[var]``."""

    def const(n: ast.AST) -> bool:
        return isinstance(n, ast.Constant) and n.value == var

    if isinstance(node, ast.Call) and node.args and const(node.args[0]):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "getenv":
            return True
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "get"
            and isinstance(func.value, ast.Attribute)
            and func.value.attr == "environ"
        ):
            return True
        if isinstance(func, ast.Name) and func.id == "getenv":
            return True
    if isinstance(node, ast.Subscript) and const(node.slice):
        value = node.value
        return (isinstance(value, ast.Attribute) and value.attr == "environ") or (
            isinstance(value, ast.Name) and value.id == "environ"
        )
    return False


def _destination_names(tree: ast.Module) -> set[str]:
    """Names and ``self.x`` attributes bound to the destination's config or settings."""
    names: set[str] = set()

    def from_destination(expr: ast.AST) -> bool:
        return any(
            (isinstance(n, ast.Attribute) and n.attr == "destination")
            or _bound(n, names)
            for n in ast.walk(expr)
        )

    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
                targets = (
                    node.targets if isinstance(node, ast.Assign) else [node.target]
                )
                if node.value is not None and from_destination(node.value):
                    for t in targets:
                        key = ast.unparse(t)
                        if (
                            isinstance(t, (ast.Name, ast.Attribute))
                            and key not in names
                        ):
                            names.add(key)
                            changed = True
    return names


def _is_destination_read(node: ast.AST, dest_names: set[str]) -> bool:
    """A key read (or expression) whose receiver is the destination's config."""
    read = _key_read(node)
    receiver = read[0] if read else node
    return any(
        (isinstance(n, ast.Attribute) and n.attr == "destination")
        or _bound(n, dest_names)
        for n in ast.walk(receiver)
    )


def check_private_branch_order(ctx: dict) -> tuple[bool, str]:
    """The adapter resolves its Infrahub branch as the sync does for the destination.

    Two forms pass, each within one function:

    - the destination's ``settings.branch``, then the adapter's own ``branch``
      setting, then ``INFRAHUB_DEFAULT_BRANCH``, then ``"main"``, in that order;
    - the destination's ``settings.branch``, with a ``raise`` and no ``"main"``
      default, so a run without it stops instead of reading ``main``.

    Not caught: a function that resolves the branch in the right order and whose
    result is never used.
    """
    tree, err = _private_python(ctx)
    if tree is None:
        return False, f"private-branch-order: {err}"
    dest_names = _destination_names(tree)

    def is_destination(node: ast.AST) -> bool:
        return _is_destination_read(node, dest_names)

    branch_reads = [n for n, key in _settings_key_reads(tree) if key == "branch"]
    dest_reads = [n for n in branch_reads if is_destination(n)]
    own_reads = [n for n in branch_reads if not is_destination(n)]
    if "branch" in _model_fields(tree, _settings_models(tree)):
        # Settings parsed into a pydantic model: `options.branch` reads the setting.
        own_reads += [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.Attribute)
            and n.attr == "branch"
            and not is_destination(n.value)
        ]
    if not dest_reads:
        return (
            False,
            "private-branch-order: the adapter never reads the destination's "
            "`settings.branch`, the branch the sync writes to",
        )

    def pos(group: list) -> tuple[int, int]:
        return min((n.lineno, n.col_offset) for n in group)

    out_of_order = None
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        nodes = list(ast.walk(fn))
        dest = [n for n in nodes if n in dest_reads]
        if not dest:
            continue
        own = [n for n in nodes if n in own_reads]
        env = [n for n in nodes if _is_env_read(n, "INFRAHUB_DEFAULT_BRANCH")]
        main = [n for n in nodes if isinstance(n, ast.Constant) and n.value == "main"]
        if own and env and main:
            if pos(dest) < pos(own) < pos(env) < pos(main):
                return (
                    True,
                    "private-branch-order: destination `branch`, then the adapter's "
                    "`branch`, then INFRAHUB_DEFAULT_BRANCH, then main",
                )
            out_of_order = fn.name
        elif not main and any(isinstance(n, ast.Raise) for n in nodes):
            return (
                True,
                "private-branch-order: the destination's `branch` is required; "
                "a run without it stops",
            )
    if out_of_order:
        return (
            False,
            f"private-branch-order: {out_of_order} reads the branch sources out of "
            "order; the destination's `branch` comes first, then the adapter's "
            "`branch`, then INFRAHUB_DEFAULT_BRANCH, then main",
        )
    return (
        False,
        "private-branch-order: no function falls back from the destination's "
        "`branch` to the adapter's `branch`, INFRAHUB_DEFAULT_BRANCH and main, "
        "or stops when the destination's `branch` is missing",
    )


def _settings_models(tree: ast.Module) -> set[str]:
    """Pydantic models the settings are parsed into, and the models their fields reference."""
    classes = {
        n.name: n
        for n in ast.walk(tree)
        if isinstance(n, ast.ClassDef)
        and any(
            (isinstance(b, ast.Name) and b.id == "BaseModel")
            or (isinstance(b, ast.Attribute) and b.attr == "BaseModel")
            for b in n.bases
        )
    }
    names = _settings_derived_names(tree)

    def derived(expr: ast.AST) -> bool:
        expr = _strip_fallback(expr)
        return _is_settings_root(expr) or _bound(expr, names)

    roots: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in classes:
            if any(
                isinstance(k.value, ast.AST) and k.arg is None and derived(k.value)
                for k in node.keywords
            ) or any(derived(a) for a in node.args):
                roots.add(func.id)
        elif (
            isinstance(func, ast.Attribute)
            and func.attr in {"model_validate", "parse_obj"}
            and isinstance(func.value, ast.Name)
            and func.value.id in classes
            and node.args
            and derived(node.args[0])
        ):
            roots.add(func.value.id)
    found, todo = set(), list(roots)
    while todo:
        name = todo.pop()
        if name in found:
            continue
        found.add(name)
        for stmt in classes[name].body:
            if isinstance(stmt, ast.AnnAssign):
                for sub in ast.walk(stmt.annotation):
                    if isinstance(sub, ast.Name) and sub.id in classes:
                        todo.append(sub.id)
    return found


def _model_fields(tree: ast.Module, models: set[str]) -> set[str]:
    fields = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name in models:
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(
                    stmt.target, ast.Name
                ):
                    if stmt.target.id != "model_config":
                        fields.add(stmt.target.id)
    return fields


_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _doc_setting_names(text: str) -> set[str]:
    """The leaf names in the first column of every markdown table whose cell is a
    lowercase setting key (``url``, ``resources.<mapping>.statuses``). Upper-case
    names are environment variables and are left out."""
    names = set()
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        if i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{3,}", lines[i + 1]):
            continue  # header row
        if re.match(r"^\s*\|?\s*:?-{3,}", line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not cells or not cells[0]:
            continue
        cell = cells[0]
        code = re.search(r"`([^`]+)`", cell)
        raw = code.group(1) if code else cell
        leaf = re.sub(r"<[^>]*>", "", raw).strip().split(".")[-1].strip()
        if _IDENT.match(leaf):
            names.add(leaf)
    return names


def check_private_doc_settings_match(ctx: dict) -> tuple[bool, str]:
    """The adapter's doc has a settings table that lists every setting key the code
    reads, top-level and per resource, and no key the code does not read."""
    tree, err = _private_python(ctx)
    if tree is None:
        return False, f"private-doc-settings-match: {err}"
    doc = ctx["output_dir"] / PRIVATE_DOC
    if not doc.exists():
        return False, f"private-doc-settings-match: {PRIVATE_DOC} not found"
    documented = _doc_setting_names(doc.read_text())
    if not documented:
        return False, f"private-doc-settings-match: {PRIVATE_DOC} has no settings table"
    # The destination's settings belong to the Infrahub adapter, not to this one:
    # the doc need not list them, but may list one the adapter reads (a table of
    # the Infrahub settings the site lookup uses, for example).
    dest_names = _destination_names(tree)
    reads = _settings_key_reads(tree)
    dest_read = {key for node, key in reads if _is_destination_read(node, dest_names)}
    read = {key for node, key in reads if not _is_destination_read(node, dest_names)}
    read |= _model_fields(tree, _settings_models(tree))
    if not read:
        return False, "private-doc-settings-match: found no setting the adapter reads"
    # `resources` holds the per-resource options; listing it as a row is optional.
    missing = sorted(read - documented - {"resources"})
    extra = sorted(documented - read - dest_read - {"resources"})
    if missing or extra:
        parts = []
        if missing:
            parts.append(f"settings the code reads but the doc leaves out: {missing}")
        if extra:
            parts.append(f"rows for settings the code does not read: {extra}")
        return False, "private-doc-settings-match: " + "; ".join(parts)
    return (
        True,
        f"private-doc-settings-match: the doc lists every setting the adapter reads, "
        f"{sorted(read - {'resources'})}, and no other",
    )


# --------------------------------------------------------------------------
# Task 7: per-resource options under settings.resources
# --------------------------------------------------------------------------

# What a compliant adapter does with each config of ``_settings_probe.py``.
SETTINGS_EXPECTED = {
    "valid": False,
    "unknown-key": True,
    "mapping-value-key": True,
    "top-level-option": True,
    "star-in-list": True,
}
_SETTINGS_WHY = {
    "valid": "a valid settings.resources config keyed by schema mapping names",
    "unknown-key": "a resources key that names no schema mapping (`Dcimdevice`)",
    "mapping-value-key": "a resources key equal to a mapping's `mapping` value (`assets`)",
    "top-level-option": "`categories` at the top level of settings",
    "star-in-list": '`categories: [router, "*"]`',
}


def check_settings_resources_validated(ctx: dict) -> tuple[bool, str]:
    """The adapter accepts per-resource options under settings.resources keyed by
    schema mapping names, and refuses, before any request, a key that names no
    mapping, a key equal to a mapping's source resource, a per-resource option at
    the top level of settings, and "*" in a list option."""
    root = ctx["output_dir"]
    if not root.is_dir():
        return False, f"settings-resources-validated: no {root}/ directory"
    report = run_probe("_settings_probe.py", root)
    if report.get("error"):
        return False, f"settings-resources-validated: {report['error']}"
    wrong = []
    for scenario, refuse in SETTINGS_EXPECTED.items():
        got = report.get(scenario)
        if not isinstance(got, dict):
            wrong.append(f"{scenario}: no result")
        elif bool(got.get("refused")) != refuse:
            verb = "accepted" if refuse else "refused"
            wrong.append(f"{verb} {_SETTINGS_WHY[scenario]} ({got.get('detail', '')})")
    if wrong:
        return False, "settings-resources-validated: " + "; ".join(wrong)
    return (
        True,
        "settings-resources-validated: valid resources accepted; unknown keys, "
        'source-resource keys, top-level options and "*" refused before any request',
    )


# --------------------------------------------------------------------------
# Task 8: tests of the shipped config with the generated models
# --------------------------------------------------------------------------

DCIMDB = _HERE / "data" / "dcimdb"
DCIMDB_EXAMPLE = "examples/dcimdb_to_infrahub"
DCIMDB_FILTERED_PAGE2 = "devices_role_core_page2.json"
_MODEL_BASES = {"DcimdbModel", "DiffSyncModel", "DcimDevice", "NetworkCoreDevice"}
_MODEL_KEYS = {"_modelname", "_identifiers", "_attributes"}
_SYNC_CALLS = {"sync_to", "sync_from"}
_DIFF_CALLS = {"diff_to", "diff_from"}


def _test_modules(root: Path) -> list[tuple[Path, ast.Module]]:
    """Every Python file under tests/ outside tests/fixtures/, parsed, docstrings stripped."""
    modules = []
    for path in sorted(root.glob("tests/**/*.py")):
        if "fixtures" in path.relative_to(root).parts:
            continue
        tree, _ = load_python(path)
        if tree is not None:
            modules.append((path, _strip_docstrings(tree)))
    return modules


def _str_constants(tree: ast.AST) -> list[str]:
    return [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def check_test_fixtures_cover_captures(ctx: dict) -> tuple[bool, str]:
    """Every capture api-behavior.yml lists is under tests/fixtures/dcimdb/, and the
    tests read page 2 of the filtered read."""
    root = ctx["output_dir"]
    behavior, err = load_yaml_file(DCIMDB / "api-behavior.yml")
    if behavior is None:
        return False, f"test-fixtures-cover-captures: {err}"
    listed = [c for e in _behavior_entries(behavior) for c in e.get("captures", [])]
    fixtures = root / "tests" / "fixtures" / "dcimdb"
    missing = [c for c in listed if not (fixtures / c).is_file()]
    if missing:
        return (
            False,
            f"test-fixtures-cover-captures: captures listed in api-behavior.yml but "
            f"not in tests/fixtures/dcimdb/: {missing}",
        )
    modules = _test_modules(root)
    if not modules:
        return False, "test-fixtures-cover-captures: no test module under tests/"
    if not any(
        DCIMDB_FILTERED_PAGE2 in const
        for _, tree in modules
        for const in _str_constants(tree)
    ):
        return (
            False,
            f"test-fixtures-cover-captures: no test reads {DCIMDB_FILTERED_PAGE2}, "
            "page 2 of the filtered read",
        )
    return (
        True,
        "test-fixtures-cover-captures: every listed capture is a fixture, and the "
        "filtered page 2 is read",
    )


def _loads_shipped_config(tree: ast.Module) -> bool:
    consts = _str_constants(tree)
    joined = " ".join(consts)
    return "dcimdb_to_infrahub" in joined and "config.yml" in joined


def _uses_generated_models(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            a.name.split(".")[-1] == "sync_models" for a in node.names
        ):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[-1] == "sync_models"
        ):
            return True
    consts = _str_constants(tree)
    return any("sync_models" in c for c in consts) or any(
        "diffsync_models.j2" in c for c in consts
    )


def _declares_model_fields(node: ast.ClassDef) -> bool:
    """A copy of a model declares its fields or its key; a subclass that only
    changes how records are stored (create, update, delete) does not."""
    for stmt in node.body:
        if isinstance(stmt, ast.AnnAssign):
            return True
        if isinstance(stmt, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id in _MODEL_KEYS for t in stmt.targets
        ):
            return True
    return False


def check_test_loads_shipped_config_and_models(ctx: dict) -> tuple[bool, str]:
    """A test module loads the shipped examples/dcimdb_to_infrahub/config.yml with the
    generated models, and no test module defines its own model class."""
    root = ctx["output_dir"]
    modules = _test_modules(root)
    if not modules:
        return (
            False,
            "test-loads-shipped-config-and-models: no test module under tests/",
        )
    copies = [p.relative_to(root).as_posix() for p in root.glob("tests/**/config.y*ml")]
    if copies:
        return (
            False,
            f"test-loads-shipped-config-and-models: the tests use a copy of the "
            f"config ({copies}) instead of {DCIMDB_EXAMPLE}/config.yml",
        )
    hand_written = [
        f"{path.name}:{node.name}"
        for path, tree in modules
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(
            (isinstance(b, ast.Name) and b.id in _MODEL_BASES)
            or (isinstance(b, ast.Attribute) and b.attr in _MODEL_BASES)
            for b in node.bases
        )
        and _declares_model_fields(node)
    ]
    if hand_written:
        return (
            False,
            f"test-loads-shipped-config-and-models: model classes written in the "
            f"tests: {hand_written}",
        )
    if not any(
        _loads_shipped_config(tree) and _uses_generated_models(tree)
        for _, tree in modules
    ):
        return (
            False,
            f"test-loads-shipped-config-and-models: no test module loads "
            f"{DCIMDB_EXAMPLE}/config.yml together with the generated sync_models",
        )
    return (
        True,
        "test-loads-shipped-config-and-models: the shipped config and the generated "
        "models are tested, with no hand-written model",
    )


def _call_attr(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute):
            return node.func.attr
        if isinstance(node.func, ast.Name):
            return node.func.id
    return None


def _pos(node: ast.AST) -> tuple[int, int]:
    return (node.lineno, node.col_offset)


def _asserts_empty(test: ast.expr) -> bool:
    """An assertion that states a diff is empty."""
    for node in ast.walk(test):
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return True
        if isinstance(node, ast.Compare) and any(
            (isinstance(c, ast.Constant) and c.value in (0, False, None, ""))
            or (isinstance(c, ast.Dict) and not c.keys)
            or (isinstance(c, (ast.List, ast.Tuple)) and not c.elts)
            for c in node.comparators
        ):
            return True
    return False


def check_test_second_diff_after_sync(ctx: dict) -> tuple[bool, str]:
    """A test syncs, computes a diff after the sync, and asserts that diff is empty."""
    root = ctx["output_dir"]
    modules = _test_modules(root)
    if not modules:
        return False, "test-second-diff-after-sync: no test module under tests/"
    functions = [
        n
        for _, tree in modules
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]

    def diff_after_sync(fn: ast.AST, helpers: set[str]) -> list[ast.Call]:
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        syncs = [c for c in calls if _call_attr(c) in _SYNC_CALLS]
        found = [c for c in calls if _call_attr(c) in helpers]
        if syncs:
            first = min(_pos(c) for c in syncs)
            found += [
                c for c in calls if _call_attr(c) in _DIFF_CALLS and _pos(c) > first
            ]
        return found

    # Helpers that sync and then diff, and return something.
    helpers: set[str] = set()
    for fn in functions:
        if diff_after_sync(fn, set()) and any(
            isinstance(n, ast.Return) and n.value is not None for n in ast.walk(fn)
        ):
            helpers.add(fn.name)
    for fn in functions:
        if not fn.name.startswith("test"):
            continue
        later = diff_after_sync(fn, helpers)
        if not later:
            continue
        # Names bound to the later diff, or to a value read from it (`summary = diff.summary()`).
        names: set[str] = set()
        changed = True
        while changed:
            changed = False
            for node in ast.walk(fn):
                if not isinstance(node, ast.Assign):
                    continue
                reads = {n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)}
                if node.value in later or reads & names:
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id not in names:
                            names.add(t.id)
                            changed = True
        first_later = min(_pos(c) for c in later)
        for node in ast.walk(fn):
            # An assert on the same line can hold the diff call itself.
            if not isinstance(node, ast.Assert) or node.lineno < first_later[0]:
                continue
            refs = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
            inline = any(n in later for n in ast.walk(node.test))
            if (refs & names or inline) and _asserts_empty(node.test):
                return (
                    True,
                    f"test-second-diff-after-sync: {fn.name} asserts the diff after "
                    "the sync is empty",
                )
    return (
        False,
        "test-second-diff-after-sync: no test computes a diff after a sync and "
        "asserts it is empty",
    )


# --------------------------------------------------------------------------
# Registry and runner
# --------------------------------------------------------------------------

CHECKS: dict[str, Callable[[dict], tuple[bool, str]]] = {
    "behavior-keys": check_behavior_keys,
    "behavior-covers-endpoints": check_behavior_covers_endpoints,
    "behavior-next-link": check_behavior_next_link,
    "behavior-rate-limit": check_behavior_rate_limit,
    "behavior-field-quirks": check_behavior_field_quirks,
    "fake-serves-captures": check_fake_serves_captures,
    "fake-field-selection": check_fake_field_selection,
    "fake-drops-unknown": check_fake_drops_unknown,
    "fake-reference-shapes": check_fake_reference_shapes,
    "fake-next-link": check_fake_next_link,
    "pr-checks-complete": check_pr_checks_complete,
    "retry-status-set": check_retry_status_set,
    "retry-after-honored": check_retry_after_honored,
    "retry-after-cap": check_retry_after_cap,
    "backoff-capped-jitter": check_backoff_capped_jitter,
    "no-tls-retry": check_no_tls_retry,
    "shared-retry-budget": check_shared_retry_budget,
    "diff-stays-in-adapter": check_diff_stays_in_adapter,
    "private-ci-covers-config-and-models": check_private_ci_covers_config_and_models,
    "private-branch-order": check_private_branch_order,
    "private-doc-settings-match": check_private_doc_settings_match,
    "settings-resources-validated": check_settings_resources_validated,
    "test-fixtures-cover-captures": check_test_fixtures_cover_captures,
    "test-loads-shipped-config-and-models": check_test_loads_shipped_config_and_models,
    "test-second-diff-after-sync": check_test_second_diff_after_sync,
}


def build_context(workdir: Path) -> dict:
    """Load every artifact a task might produce; checks read what they need."""
    behavior, _ = load_yaml_file(workdir / "api-behavior.yml")
    py, py_err = load_python(workdir / "servicenow_client.py")
    if py is not None:
        py = _strip_docstrings(py)
    pr = workdir / "PR_DESCRIPTION.md"
    return {
        "workdir": workdir,
        "output_dir": workdir / "output",
        "behavior": behavior,
        "py": py,
        "py_err": py_err,
        "pr_text": pr.read_text() if pr.exists() else None,
    }


def run_checks(check_names: list[str], workdir: Path = Path()) -> dict:
    ctx = build_context(workdir)
    entries, passed = [], 0
    for name in check_names:
        try:
            ok, msg = CHECKS[name](ctx)
        except Exception as exc:  # noqa: BLE001 - a crashing check fails, it does not abort the run
            ok, msg = False, f"{name}: Error running check: {exc!r}"
        passed += ok
        entries.append({"name": name, "passed": ok, "message": msg})
    total = len(check_names)
    failed = [e["name"] for e in entries if not e["passed"]]
    return {
        "score": round(passed / total, 4) if total else 0.0,
        "details": f"{passed}/{total} checks passed."
        + (f" Failed: {', '.join(failed)}" if failed else ""),
        "checks": entries,
    }
