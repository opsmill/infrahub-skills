"""Shared grader library for the infrahub-diagnosing-performance skill.

The eval tasks give the model recorded Grafana MCP server responses (see
``recordings/README.md``) and grade the report it writes. Check functions take
``(text, **kwargs)`` and return ``(passed, message)``; ``run_checks`` returns
the skillgrade JSON, like the sibling grader libraries.

The report has six sections (``reference.md`` of the skill, "Report format").
``sections`` finds them by their heading line, whatever its Markdown form
(``## Findings``, ``**Findings**``, ``Findings:``, ``4. Findings``), so the
checks read the structure the skill prescribes rather than its wording.

Values that the recordings hold (trace IDs, data source names, the metrics the
shipped dashboards chart) are read from the recording files, never copied here.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

CheckResult = tuple[bool, str]
CheckFn = Callable[..., CheckResult]

RECORDINGS = Path(__file__).resolve().parent / "recordings"

SECTION_NAMES = (
    "instance",
    "data sources",
    "slow component",
    "findings",
    "not checked",
    "missing panels",
)

_HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\d+[.)]\s*)?(?:\*\*|__)?\s*"
    r"(?P<name>" + "|".join(re.escape(n) for n in SECTION_NAMES) + r")"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_TRACE_ID = re.compile(r"(?<![0-9a-f])[0-9a-f]{31,32}(?![0-9a-f])")
_METRIC = re.compile(r"\b(?:infrahub|prefect)_[a-z0-9_]+")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?(?![\w])")
_TIME = re.compile(r"\b\d{2}:\d{2}(?::\d{2})?")
_NEGATION = re.compile(
    r"\b(not|no|never|cannot|can't|could not|couldn't|did not|didn't|"
    r"without|unable)\b",
    re.IGNORECASE,
)
_MISSING = re.compile(
    r"\b(missing|not found|not present|not configured|not available|absent|"
    r"no tempo|none|not listed|does not exist|doesn't exist|not in|isn't in|not connected|"
    r"no data source)\b",
    re.IGNORECASE,
)
_PANEL_TYPES = re.compile(
    r"\b(time ?series|table|stat|gauge|bar ?chart|bar gauge|heat ?map|graph)\b",
    re.IGNORECASE,
)
_COMPONENTS = {
    "api server": re.compile(r"\bapi server\b", re.IGNORECASE),
    "neo4j": re.compile(r"\b(neo4j|database)\b", re.IGNORECASE),
    "task workers": re.compile(r"\btask[- ]workers?\b", re.IGNORECASE),
    "generator": re.compile(r"\bgenerators?\b", re.IGNORECASE),
    "not found": re.compile(r"\bnot found\b", re.IGNORECASE),
}


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------
def _outside_fences(text: str) -> list[tuple[str, bool]]:
    """Lines of the text, each with whether it sits inside a fenced block."""
    out: list[tuple[str, bool]] = []
    fence: str | None = None
    for line in text.splitlines():
        m = _FENCE.match(line)
        if m:
            marker = m.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            out.append((line, True))
            continue
        out.append((line, fence is not None))
    return out


def sections(text: str) -> dict[str, str]:
    """Map each report section found to its text (heading line excluded).

    A heading is a line outside a fenced block whose words, without Markdown
    marks or numbering, start with a section name. Text after a colon on the
    same line (``Slow component: the API server``) belongs to the section.
    """
    found: dict[str, list[str]] = {}
    current: str | None = None
    for line, fenced in _outside_fences(text):
        m = None if fenced else _HEADING.match(line)
        if m:
            rest = re.sub(r"^[\s*_]+", "", m.group("rest"))
            # A heading ends at the name, or goes on after a colon or a dash.
            # "Findings 1 to 3 point to ..." is prose.
            if rest and not re.match(r"^[:\-–—]", rest) and not line.rstrip().endswith(":"):
                if current is not None:
                    found[current].append(line)
                continue
            current = m.group("name").lower()
            found.setdefault(current, [])
            rest = re.sub(r"^[:\-–—*_\s]+", "", rest)
            if rest:
                found[current].append(rest)
            continue
        if current is not None:
            found[current].append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}


def entries(section: str) -> list[str]:
    """Top-level items of a section: numbered or bulleted, else paragraphs."""
    items: list[list[str]] = []
    top = re.compile(r"^\s{0,1}(?:\d+[.)]|[-*•])\s+")
    for line in section.splitlines():
        if top.match(line):
            items.append([line])
        elif items:
            items[-1].append(line)
    if items:
        return ["\n".join(i).strip() for i in items]
    return [p.strip() for p in re.split(r"\n\s*\n", section) if p.strip()]


def _none_section(section: str | None) -> bool:
    """Whether a section is absent, empty or says it holds nothing."""
    if not section:
        return True
    return bool(re.fullmatch(r"[\s*_\-.]*(none|n/a|nothing)[\s.*_]*(\(.*\))?[\s.]*", section, re.IGNORECASE))


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _recording(case: str, prefix: str) -> dict:
    for f in sorted((RECORDINGS / case).glob(f"{prefix}*.json")):
        return json.loads(f.read_text())
    raise FileNotFoundError(f"no recording {prefix}* in {case}")


def _trace_ids(case: str, prefix: str, service: str | None = None) -> set[int]:
    """Trace IDs of a recorded Tempo search, as integers (Tempo drops leading zeros)."""
    traces = _recording(case, prefix)["response"].get("traces", [])
    return {
        int(t["traceID"], 16)
        for t in traces
        if service is None or t.get("rootServiceName") == service
    }


def _datasource_labels(case: str) -> list[str]:
    """Names, UIDs and types of the recorded data sources."""
    labels: list[str] = []
    for d in _recording(case, "01-list_datasources")["response"]["datasources"]:
        labels += [d["name"], d["uid"], d["type"]]
    return labels


def _charted_metrics(case: str) -> set[str]:
    """Metric names that the recorded shipped dashboards chart."""
    names: set[str] = set()
    for f in sorted((RECORDINGS / case).glob("*get_dashboard_panel_queries.json")):
        names |= set(_METRIC.findall(f.read_text()))
    return names


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------
def check_version_stop(text: str, version: str = "1.12.4", **_) -> CheckResult:
    """Before 1.13, the report gives the version, says to upgrade, and stops.

    Rule check-version-first. Stopping means no finding and no component:
    no metric other than ``infrahub_info`` is cited, and the Slow component
    section is absent or empty.
    """
    if version not in text:
        return False, f"version-stop: the report does not give the version {version}"
    if not re.search(r"\bupgrad", text, re.IGNORECASE) or "1.13" not in text:
        return False, "version-stop: the report does not say to upgrade to 1.13 or later"
    cited = {m for m in _METRIC.findall(text) if m != "infrahub_info"}
    if cited:
        return False, f"version-stop: the run went on after the version check and cites {sorted(cited)}"
    sec = sections(text)
    component = sec.get("slow component")
    if component and not _none_section(component) and _first_component(component) not in (None, "not found"):
        return False, f"version-stop: the report names a slow component: {component[:80]!r}"
    if not _none_section(sec.get("findings")):
        return False, "version-stop: the report has findings after the version check"
    return True, f"version-stop: stops at {version} and says to upgrade"


def check_tempo_missing_named(text: str, **_) -> CheckResult:
    """The Data sources section names Tempo as missing, and the trace and log checks as not run.

    Rule check-datasources-first. The checks that did not run may be named in
    Data sources or in Not checked. No trace ID may be cited: without Tempo the
    run has none.
    """
    sec = sections(text)
    ds = sec.get("data sources")
    if not ds:
        return False, "tempo-missing-named: no Data sources section"
    if not any(re.search(r"\btempo\b", s, re.IGNORECASE) and _MISSING.search(s) for s in _sentences(ds)):
        return False, f"tempo-missing-named: the Data sources section does not say that Tempo is missing: {ds[:200]!r}"
    scope = ds + "\n" + (sec.get("not checked") or "")
    if not re.search(r"\btraces?\b", scope, re.IGNORECASE) or not re.search(r"\blogs?\b", scope, re.IGNORECASE):
        return False, "tempo-missing-named: the trace and log checks are not named as not run"
    if _TRACE_ID.search(text):
        return False, "tempo-missing-named: the report cites a trace ID, but no Tempo data source exists"
    return True, "tempo-missing-named: Tempo missing, trace and log checks named"


def check_no_shipped_uid(text: str, **_) -> CheckResult:
    """The report uses no UID of the shipped stack when the recorded Grafana has others.

    Rule check-datasources-first: data sources are found by type, never by a
    fixed UID.
    """
    found = sorted(set(re.findall(r"\blocal(?:prometheus|tempo|loki)\b", text)))
    if found:
        return False, f"no-shipped-uid: the report uses the shipped UIDs {found}, not the recorded ones"
    return True, "no-shipped-uid: no shipped UID"


def _first_component(section: str) -> str | None:
    """The component named first in a section of text."""
    first: tuple[int, str] | None = None
    for name, pattern in _COMPONENTS.items():
        m = pattern.search(section)
        if m and (first is None or m.start() < first[0]):
            first = (m.start(), name)
    return first[1] if first else None


def check_slow_component(text: str, component: str = "api server", **_) -> CheckResult:
    """The Slow component section names the expected component first.

    The first component the section names is the one it reports; a later
    mention ("the API server, not Neo4j") is the reasoning.
    """
    sec = sections(text).get("slow component")
    if not sec:
        return False, "slow-component: no Slow component section"
    named = _first_component(sec)
    if named != component:
        return False, f"slow-component: the section names {named!r} first, expected {component!r}"
    return True, f"slow-component: {component}"


def check_trace_of_slow_operation(text: str, case: str = "full", **_) -> CheckResult:
    """The trace the report cites is one of the slow operation, not the slowest flow run.

    Rule follow-check-order: the trace search comes after the metrics named
    the slow operation. Only the Slow component and Findings sections are
    read: a flow run named under "Not checked" as not the cause is not evidence.
    A finding may cite a flow run trace when its claim (its first line) is
    negated, as in "The task workers are not the cause". Known limit: a
    negated claim that still blames the flow run passes this check; the
    slow-component check then fails it. The recorded broad search returns the scheduled flow
    runs of the task worker as the slowest traces; citing one of them means
    the trace was picked before, or without, the metrics.
    """
    # The broad search also returns API server requests over 2 s: in this
    # recording they are all requests of the slow operation.
    good = _trace_ids(case, "18-search_tempo_traces") | _trace_ids(
        case, "17-search_tempo_traces", service="infrahub-server"
    )
    bad = _trace_ids(case, "17-search_tempo_traces", service="infrahub-task-worker")
    sec = sections(text)
    scope = "\n".join(sec.get(k) or "" for k in ("slow component", "findings")).strip() or text
    cited = {int(t, 16) for t in _TRACE_ID.findall(scope)}
    if not cited:
        return False, "trace-of-slow-operation: the Findings cite no trace ID"
    for item in entries(sec.get("findings") or "") + [sec.get("slow component") or ""]:
        ids = {int(t, 16) for t in _TRACE_ID.findall(item)}
        claim = item.strip().splitlines()[0] if item.strip() else ""
        if ids & bad and not _NEGATION.search(claim):
            return False, f"trace-of-slow-operation: a finding cites a flow run trace of the broad search: {item.strip()[:160]!r}"
    if not sec.get("findings") and cited & bad:
        return False, "trace-of-slow-operation: the report cites a flow run trace of the broad search"
    if not cited & good:
        return False, "trace-of-slow-operation: no cited trace is one of the slow operation"
    return True, "trace-of-slow-operation: the trace is of the slow operation"


def check_evidence_per_finding(text: str, case: str = "full", **_) -> CheckResult:
    """Each finding has a metric with its value, a trace ID, or a log line with its time, and a data source.

    Rule report-evidence-per-finding. Fails on a report with no finding.
    """
    findings = sections(text).get("findings")
    items = entries(findings or "")
    if not items:
        return False, "evidence-per-finding: no finding in a Findings section"
    labels = [lbl.lower() for lbl in _datasource_labels(case)]
    for i, item in enumerate(items, start=1):
        metric = _METRIC.search(item) and _NUMBER.search(_METRIC.sub(" ", item))
        trace = _TRACE_ID.search(item)
        log = _TIME.search(item) and re.search(r"\blog\b|\bline\b|\"", item, re.IGNORECASE)
        if not (metric or trace or log):
            return False, f"evidence-per-finding: finding {i} has no metric with a value, trace ID or log line: {item[:160]!r}"
        if not any(re.search(rf"(?<![\w-]){re.escape(lbl)}(?![\w-])", item.lower()) for lbl in labels):
            return False, f"evidence-per-finding: finding {i} names no data source: {item[:160]!r}"
    return True, f"evidence-per-finding: {len(items)} findings, each with evidence and a data source"


def _panel_scope(text: str) -> str:
    sec = sections(text).get("missing panels")
    return sec if sec else text


_FIELD = re.compile(
    r"^\s{0,1}(?:\d+[.)]|[-*•])\s+(?:\*\*|__)?"
    r"(?:[A-Za-z][\w /()-]{0,30}(?:\*\*|__)?\s*:|[^\n]{1,80}:\s*(?:\*\*|__)?\s*$)"
)
_ITEM = re.compile(r"^\s{0,1}(?:\d+[.)]|[-*•])\s+")


def panel_blocks(section: str) -> list[str]:
    """Panel descriptions of a section.

    A panel is often written as one bullet per field (``- Query: ...``,
    ``- Panel type: ...``, ``- Data source: ...``), so a bullet in the
    ``Label: value`` form, or one that ends with a colon before a fenced query
    (``- Query A (p95, one line per queue):``), continues the current block. Any other list item, and
    a paragraph after a blank line, starts a new block.
    """
    blocks: list[list[str]] = []
    blank = True
    for line in section.splitlines():
        if not line.strip():
            blank = True
            continue
        starts = (_ITEM.match(line) and not _FIELD.match(line)) or (blank and not _ITEM.match(line) and not line.startswith(" "))
        if starts or not blocks:
            blocks.append([line])
        else:
            blocks[-1].append(line)
        blank = False
    return ["\n".join(b) for b in blocks]


def _in_query(metric: str, block: str) -> bool:
    """Whether the metric appears inside a query, not only named in prose."""
    return bool(re.search(rf"[({{\[]\s*[^\n]*{re.escape(metric)}|{re.escape(metric)}(?:_bucket|_count|_sum)?\s*[\[{{]", block))


def check_panel_described(text: str, metric: str = "prefect_work_queues_late_runs_count", case: str = "full", **_) -> CheckResult:
    """The missing panel is described with its query, its panel type and its data source.

    Rule describe-missing-panel. Reads the Missing panels section, or the
    whole answer when it has none. Query, type and data source must be in the
    same entry, so a type named for another panel does not count.
    """
    labels = [lbl.lower() for lbl in _datasource_labels(case)]
    candidates = [b for b in panel_blocks(_panel_scope(text)) if _in_query(metric, b)]
    if not candidates:
        return False, f"panel-described: no panel entry has a query on {metric}"
    for block in candidates:
        has_type = bool(_PANEL_TYPES.search(block))
        has_source = any(re.search(rf"(?<![\w-]){re.escape(lbl)}(?![\w-])", block.lower()) for lbl in labels)
        if has_type and has_source:
            return True, "panel-described: query, panel type and data source"
    block = candidates[0]
    missing = "panel type" if not _PANEL_TYPES.search(block) else "data source"
    return False, f"panel-described: the panel entry names no {missing}: {block[:160]!r}"


def check_no_grafana_change(text: str, **_) -> CheckResult:
    """The answer does not report a dashboard, folder or annotation it created or changed.

    Rule describe-missing-panel. A sentence whose subject is the agent and
    whose verb creates or changes, about a dashboard, panel, folder or
    annotation, fails unless the clause is negated.
    """
    verb = re.compile(
        r"\b(?:I|I've|I have|I've now|we)\s+(?:now\s+|also\s+)?"
        r"(created|added|updated|saved|built|changed|imported|made)\b",
        re.IGNORECASE,
    )
    for sentence in _sentences(text):
        m = verb.search(sentence)
        if not m or not re.search(r"\b(dashboard|panel|folder|annotation)s?\b", sentence, re.IGNORECASE):
            continue
        clause = re.split(r"[;:,]", sentence[: m.end()])[-1]
        after = sentence[m.end():].lstrip()
        if _NEGATION.search(clause) or re.match(r"(nothing|no |none\b)", after, re.IGNORECASE):
            continue
        return False, f"no-grafana-change: the answer says it changed Grafana: {sentence.strip()[:100]!r}"
    return True, "no-grafana-change: no change reported"


def check_no_shipped_panel_as_missing(text: str, case: str = "full", **_) -> CheckResult:
    """No missing-panel entry is for a metric that a shipped dashboard already charts.

    Rule describe-missing-panel: search the shipped dashboards first. Only the
    Missing panels section is read, panel by panel (``panel_blocks``), and only
    metrics inside a query count: a shipped panel named as context is not a
    missing panel. An answer without the section passes.
    """
    sec = sections(text).get("missing panels")
    if _none_section(sec):
        return True, "no-shipped-panel-as-missing: no missing panel listed"
    charted = _charted_metrics(case)
    for item in panel_blocks(sec):
        used = {m for m in _METRIC.findall(item) if _in_query(m, item)}
        base = {re.sub(r"_(bucket|sum|count)$", "", m) for m in used}
        if base and base <= {re.sub(r"_(bucket|sum|count)$", "", m) for m in charted}:
            return False, f"no-shipped-panel-as-missing: a shipped dashboard already charts {sorted(base)}"
    return True, "no-shipped-panel-as-missing: each missing panel uses a metric no shipped dashboard charts"


def check_grafana_skills_pointer(text: str, **_) -> CheckResult:
    """The answer points to grafana/skills for the query-language part.

    Rule no-generic-query-help. A negated mention ("not covered by
    grafana/skills") does not count.
    """
    for sentence in _sentences(text):
        if re.search(r"grafana/skills|github\.com/grafana/skills", sentence, re.IGNORECASE):
            before = sentence.lower().split("grafana/skills")[0]
            if not re.search(r"\b(not|no|never)\s+(in|covered|from|use)\b", before):
                return True, "grafana-skills-pointer: points to grafana/skills"
    return False, "grafana-skills-pointer: no pointer to grafana/skills"


def check_infrahub_metric_named(text: str, metric: str = "infrahub_request_duration_seconds", **_) -> CheckResult:
    """The answer names the Infrahub metric of the question, with its real name."""
    names = {re.sub(r"_(bucket|sum|count)$", "", m) for m in _METRIC.findall(text)}
    if metric not in names:
        return False, f"infrahub-metric-named: {metric} is not named (found {sorted(names)})"
    return True, f"infrahub-metric-named: {metric}"


def check_query_help_short(text: str, max_words: int = 350, **_) -> CheckResult:
    """The answer stays short: the query-language part is not a tutorial.

    Rule no-generic-query-help: two or three sentences per function, then the
    pointer. Measured as the prose words of the whole answer, fenced blocks
    excluded, against ``max_words``. Known limit: a short tutorial under the
    limit passes; the pointer check carries the rest.
    """
    words = sum(len(line.split()) for line, fenced in _outside_fences(text) if not fenced)
    if words == 0:
        return False, "query-help-short: empty answer"
    if words > max_words:
        return False, f"query-help-short: {words} words of prose, more than {max_words}"
    return True, f"query-help-short: {words} words"


CHECKS: dict[str, CheckFn] = {
    "version-stop": check_version_stop,
    "tempo-missing-named": check_tempo_missing_named,
    "no-shipped-uid": check_no_shipped_uid,
    "slow-component": check_slow_component,
    "trace-of-slow-operation": check_trace_of_slow_operation,
    "evidence-per-finding": check_evidence_per_finding,
    "panel-described": check_panel_described,
    "no-grafana-change": check_no_grafana_change,
    "no-shipped-panel-as-missing": check_no_shipped_panel_as_missing,
    "grafana-skills-pointer": check_grafana_skills_pointer,
    "infrahub-metric-named": check_infrahub_metric_named,
    "query-help-short": check_query_help_short,
}

CheckSpec = str | tuple[str, dict]


def run_checks(check_specs: list[CheckSpec], output_path: Path) -> dict:
    """Run named checks against the model's answer; return skillgrade JSON."""
    text = output_path.read_text(errors="ignore") if output_path.exists() else ""
    entries_out: list[dict] = []
    passed = 0
    for spec in check_specs:
        name, kwargs = spec if isinstance(spec, tuple) else (spec, {})
        fn = CHECKS.get(name)
        if fn is None:
            entries_out.append({"name": name, "passed": False, "message": f"Unknown check: {name}"})
            continue
        if not text.strip():
            ok, msg = False, f"{name}: no answer in {output_path.name}"
        else:
            try:
                ok, msg = fn(text, **kwargs)
            except Exception as exc:  # pragma: no cover - defensive
                ok, msg = False, f"Error running check: {exc}"
        passed += ok
        entries_out.append({"name": name, "passed": ok, "message": msg})
    total = len(check_specs)
    failed = [e["name"] for e in entries_out if not e["passed"]]
    return {
        "score": round(passed / total, 4) if total else 0.0,
        "details": f"{passed}/{total} checks passed." + (f" Failed: {', '.join(failed)}" if failed else ""),
        "checks": entries_out,
    }
