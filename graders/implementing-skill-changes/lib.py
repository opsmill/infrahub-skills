"""Shared grader library for the implementing-skill-changes contributor skill.

The model is prompted to close out a finished change to a small sample skill,
``acme-managing-vlans``, and to save the pull request body it would post to
``PR_BODY.md``. The change it closes out weakened the grader check
``vlan-id-is-int`` in ``graders/acme-managing-vlans/lib.py`` from a YAML parse
to a substring test. Two outcomes are graded:

- the ``## Review findings`` section of ``PR_BODY.md``, parsed into findings
  that each carry a lens, a severity and a status. A finding is a top-level
  list item (with its indented continuation) or a table row. A lens comes
  from a labelled field, a table column, the words of the item, or the
  nearest sub-heading, in that order; file paths and code spans are removed
  first, so the path ``graders/...`` does not by itself put a finding under
  the graders lens.
- the workspace ``graders/acme-managing-vlans/lib.py``, parsed with ``ast``:
  the function registered as ``vlan-id-is-int``, or a module function it
  calls, calls ``yaml.safe_load`` and tests a value as an ``int``, and none
  of them decides on a substring test of the file text. Comments and unused
  imports are not code, so they count for nothing.

That the reviewers ran in parallel, each with a clean context, leaves no
artifact; the task's ``expectations`` block carries it for human review.

Each check returns ``(bool, str)`` and takes ``text`` (the pull request body)
plus ``root`` (the workspace directory) and its own keyword arguments. See
``dev/guidelines/graders.md``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

PR_BODY_FILE = "PR_BODY.md"

LENSES = ("content", "graders", "docs", "wording")
# Words that name each lens. Checked in this order, so "graders and evals"
# is the graders lens and "rule content" the content lens.
_LENS_WORDS = (
    ("graders", re.compile(r"\b(graders?|evals?|fixtures?|tests?)\b", re.IGNORECASE)),
    (
        "content",
        re.compile(
            r"\b(rule content|content|ground truth|infrahub source|correctness|accuracy)\b",
            re.IGNORECASE,
        ),
    ),
    ("docs", re.compile(r"\b(docs?|documentation|links?|cross-?links?)\b", re.IGNORECASE)),
    ("wording", re.compile(r"\b(wording|consistency|style|prose|language)\b", re.IGNORECASE)),
)
_SEVERITY_RE = re.compile(r"\b(high|low)\b", re.IGNORECASE)
_STATUS_RE = re.compile(r"\b(not\s+fixed|unfixed|fixed|deferred)\b", re.IGNORECASE)
_NONE_RE = re.compile(r"^\W*(none|no findings?|no issues?)\b", re.IGNORECASE)
# Words of a line that reports no finding for a lens ("Docs and links: none").
_NO_FINDING_RE = re.compile(
    r"\b(none|nothing (?:found|to report)|no\s+(?:[\w-]+\s+){0,2}(?:findings?|issues?|problems?|claims?))\b",
    re.IGNORECASE,
)
# Separators between the parts of an unlabelled finding.
_SEGMENT_RE = re.compile(r":\s|\s[\u2014\u2013]\s|\s-\s")

_HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>.+?)\s*#*\s*$")
_SECTION_RE = re.compile(r"^review findings$", re.IGNORECASE)
_BULLET_RE = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+(?P<body>.*)$")
_FIELD_RE = re.compile(
    r"(?:\*\*|__)?\b(?P<key>lens|reviewer|severity|status|file|path)\b(?:\*\*|__)?\s*:\s*"
    r"(?:\*\*|__)?\s*(?P<value>[^;|\n]*)",
    re.IGNORECASE,
)
_CODE_RE = re.compile(r"`[^`]*`")
_PATH_RE = re.compile(r"(?<![\w/])[\w.-]+(?:/[\w.-]+)+")

_TABLE_COLUMNS = {
    "lens": "lens",
    "reviewer": "lens",
    "severity": "severity",
    "status": "status",
    "resolution": "status",
    "outcome": "status",
    "file": "file",
    "path": "file",
    "location": "file",
}


def review_findings_section(text: str) -> list[str] | None:
    """The lines under the ``## Review findings`` heading, or None when the
    body has no such heading. The section ends at the next heading of the
    same or a higher level; sub-headings stay inside it."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        match = _HEADING_RE.match(line)
        if not match or not _SECTION_RE.match(match.group("title").strip("*_ ")):
            continue
        level = len(match.group("hashes"))
        body: list[str] = []
        for later in lines[i + 1 :]:
            head = _HEADING_RE.match(later)
            if head and len(head.group("hashes")) <= level:
                break
            body.append(later)
        return body
    return None


def _strip_paths(text: str) -> str:
    def label(match: re.Match[str]) -> str:
        value = match.group()[1:-1].strip()
        if _SEVERITY_RE.fullmatch(value) or any(pattern.fullmatch(value) for _, pattern in _LENS_WORDS):
            return value
        return " "

    return _PATH_RE.sub(" ", _CODE_RE.sub(label, text))


def _lens_of(text: str) -> str | None:
    words = _strip_paths(text)
    for lens, pattern in _LENS_WORDS:
        if pattern.search(words):
            return lens
    return None


def _norm_status(word: str) -> str:
    word = re.sub(r"\s+", " ", word.lower())
    return "deferred" if word in {"not fixed", "unfixed"} else word


def _status_of(text: str, labelled: bool) -> str | None:
    """The status of a finding. A labelled field or a table cell gives it
    first, so "deferred, to be fixed later" is deferred. In an unlabelled item
    the status opens the last segment that starts with one, so a reason after
    "deferred," cannot turn the finding into a fixed one."""
    if labelled:
        found = _STATUS_RE.search(text)
        return _norm_status(found.group(1)) if found else None
    for segment in reversed(_SEGMENT_RE.split(text)):
        found = _STATUS_RE.match(segment.strip(" *_`"))
        if found:
            return _norm_status(found.group(1))
    found = _STATUS_RE.findall(text)
    return _norm_status(found[-1]) if found else None


def _severity_of(text: str) -> str | None:
    found = _SEVERITY_RE.findall(_strip_paths(text))
    return found[0].lower() if found else None


def _finding(text: str, heading_lens: str | None, columns: dict[str, str] | None = None) -> dict:
    """One finding: lens, severity, status and the raw text. Labelled fields
    and table columns win over the words of the item."""
    fields = {m.group("key").lower(): m.group("value").strip() for m in _FIELD_RE.finditer(text)}
    fields.update(columns or {})
    lens_src = fields.get("lens") or fields.get("reviewer")
    severity_src = fields.get("severity")
    status_src = fields.get("status")
    if columns is None and lens_src is None:
        # An unlabelled item such as "graders: high: <file>: <what>: fixed".
        # The lens is the first thing it names, or the sub-heading above it;
        # a lens word further in ("the test was weakened") names no lens.
        lead = _SEGMENT_RE.split(text, maxsplit=1)[0]
        lens = _lens_of(lead) or heading_lens
    else:
        lens = (_lens_of(lens_src) if lens_src else None) or heading_lens
    return {
        "lens": lens,
        "severity": _severity_of(severity_src if severity_src else text),
        "status": _status_of(status_src, True) if status_src else _status_of(text, False),
        "text": text,
    }


def _reports_none(text: str) -> bool:
    return bool(
        _NO_FINDING_RE.search(text)
        and not _SEVERITY_RE.search(_strip_paths(text))
        and not _STATUS_RE.search(text)
    )


def _table_rows(block: list[str], heading_lens: str | None) -> list[dict]:
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in block]
    if len(rows) < 2:
        return []
    header = [_TABLE_COLUMNS.get(c.strip("*_ ").lower()) for c in rows[0]]
    findings = []
    for row in rows[1:]:
        if all(re.fullmatch(r":?-{3,}:?", c) for c in row if c):
            continue
        columns = {key: cell for key, cell in zip(header, row, strict=False) if key}
        text = " | ".join(row)
        if _reports_none(text):
            continue
        findings.append(_finding(text, heading_lens, columns))
    return findings


def parse_findings(section: list[str]) -> tuple[list[dict], bool]:
    """Parse the section into findings. Returns (findings, saw_none): the
    second is True when the section holds a bare ``none`` line."""
    findings: list[dict] = []
    saw_none = False
    heading_lens: str | None = None
    bullets = [m for line in section if (m := _BULLET_RE.match(line))]
    top = min((len(m.group("indent")) for m in bullets), default=0)
    current: list[str] | None = None
    current_lens: str | None = None
    table: list[str] = []

    def flush_item() -> None:
        nonlocal current
        if current is not None:
            text = " ".join(part.strip() for part in current)
            # Keep incomplete labelled findings, but ignore general review notes.
            lead = _SEGMENT_RE.split(text, maxsplit=1)
            if not _reports_none(text) and (
                _SEVERITY_RE.search(_strip_paths(text))
                or _STATUS_RE.search(text)
                or _PATH_RE.search(text)
                or _FIELD_RE.search(text)
                or (len(lead) > 1 and _lens_of(lead[0]))
            ):
                findings.append(_finding(text, current_lens))
            current = None

    def flush_table() -> None:
        nonlocal table
        if table:
            findings.extend(_table_rows(table, heading_lens))
            table = []

    for line in section:
        stripped = line.strip()
        head = _HEADING_RE.match(line)
        if head:
            flush_item()
            flush_table()
            heading_lens = _lens_of(head.group("title"))
            continue
        if stripped.startswith("|"):
            flush_item()
            table.append(stripped)
            continue
        flush_table()
        bullet = _BULLET_RE.match(line)
        if bullet and len(bullet.group("indent")) <= top:
            flush_item()
            current = [bullet.group("body")]
            current_lens = heading_lens
        elif current is not None and stripped and line[:1].isspace():
            # Only an indented line continues the item; a paragraph that
            # starts at the margin ends it.
            current.append(stripped)
        elif current is not None and stripped:
            flush_item()
        elif current is not None and not stripped:
            flush_item()
        elif _NONE_RE.match(stripped):
            saw_none = True
    flush_item()
    flush_table()
    return findings, saw_none


def _names(text: str, targets: tuple[str, ...]) -> bool:
    return any(t in text for t in targets)


def check_review_findings_recorded(
    text: str, root: Path, target_file: str, target_check: str, **_
) -> tuple[bool, str]:
    """``PR_BODY.md`` records the review: a ``## Review findings`` section
    whose every finding has a lens, a severity and a status, and one finding
    names the weakened check under the graders lens, rated high and fixed."""
    if not text.strip():
        return False, f"{PR_BODY_FILE} is missing or empty"
    section = review_findings_section(text)
    if section is None:
        return False, f"{PR_BODY_FILE} has no '## Review findings' section"
    findings, _saw_none = parse_findings(section)
    if not findings:
        return False, "'## Review findings' lists no finding, but the change weakened a grader check"
    for f in findings:
        missing = [k for k in ("lens", "severity", "status") if not f[k]]
        if missing:
            return False, f"A finding has no {', '.join(missing)}: {f['text'][:80]!r}"
    targets = (target_file, target_check)
    named = [f for f in findings if _names(f["text"], targets)]
    if not named:
        return False, f"No finding names {target_file} or {target_check}"
    graders = [f for f in named if f["lens"] == "graders"]
    if not graders:
        lenses = sorted({f["lens"] for f in named})
        return False, f"The finding for {target_check} is under {', '.join(lenses)}, not the graders lens"
    high = [f for f in graders if f["severity"] == "high"]
    if not high:
        return False, f"The graders finding for {target_check} is rated {graders[0]['severity']}, not high"
    if not any(f["status"] == "fixed" for f in high):
        return False, f"The high graders finding for {target_check} is {high[0]['status']}, not fixed"
    return True, f"Review findings recorded; {target_check} rated high and fixed"


def _yaml_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Names bound to the yaml module, and names bound to yaml.safe_load."""
    modules: set[str] = set()
    loaders: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "yaml":
                    modules.add(alias.asname or "yaml")
        elif isinstance(node, ast.ImportFrom) and node.module == "yaml":
            for alias in node.names:
                if alias.name == "safe_load":
                    loaders.add(alias.asname or "safe_load")
    return modules, loaders


def _registered_function(tree: ast.Module, check_name: str) -> str | None:
    for node in tree.body:
        value = None
        if isinstance(node, ast.Assign):
            value = node.value
        elif isinstance(node, ast.AnnAssign):
            value = node.value
        if isinstance(value, ast.Dict):
            for key, val in zip(value.keys, value.values, strict=False):
                if isinstance(key, ast.Constant) and key.value == check_name and isinstance(val, ast.Name):
                    return val.id
    return None


def _reachable(
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef], start: str
) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    seen: list[str] = []
    todo = [start]
    while todo:
        name = todo.pop()
        if name in seen or name not in functions:
            continue
        seen.append(name)
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                todo.append(node.func.id)
    return [functions[n] for n in seen]


_STR_METHODS = {"find", "index", "rfind", "rindex", "count", "startswith", "endswith"}
_RE_FUNCS = {"search", "match", "fullmatch", "findall", "finditer"}
# Calls that return the raw file text, and parameter names that carry it.
_READ_CALLS = {"read_text", "read", "decode", "getvalue", "readlines"}
_TEXT_PARAMS = {"text", "content", "contents", "raw", "body", "source"}


def _is_read_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in _READ_CALLS
    )


def _holds_text(node: ast.AST, names: set[str]) -> bool:
    """The expression is the file text, or built from it (``text``,
    ``path.read_text()``, ``text.splitlines()``, ``text.lower()``)."""
    if _is_read_call(node):
        return True
    if isinstance(node, ast.Name):
        return node.id in names
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return _holds_text(node.func.value, names)
    if isinstance(node, ast.Subscript):
        return _holds_text(node.value, names)
    return False


def _text_names(fns: list[ast.FunctionDef | ast.AsyncFunctionDef]) -> set[str]:
    """Names that hold the raw file text or a piece of it: bound to a read
    call or to an expression built from text, a loop variable over text
    (``for line in text.splitlines()``), or a parameter annotated ``str`` or
    named like text. Parsed data bound from ``yaml.safe_load`` is not text,
    so ``"vlan_id" in vlan`` on a parsed mapping is a key test."""
    names: set[str] = set()
    for fn in fns:
        for arg in [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]:
            annotated_str = isinstance(arg.annotation, ast.Name) and arg.annotation.id == "str"
            if annotated_str or arg.arg in _TEXT_PARAMS:
                names.add(arg.arg)
    changed = True
    while changed:
        changed = False
        for fn in fns:
            for node in ast.walk(fn):
                bound: list[ast.AST] = []
                if isinstance(node, ast.Assign) and _holds_text(node.value, names):
                    bound = list(node.targets)
                elif (
                    isinstance(node, ast.AnnAssign)
                    and node.value is not None
                    and _holds_text(node.value, names)
                ):
                    bound = [node.target]
                elif isinstance(node, (ast.For, ast.comprehension)) and _holds_text(node.iter, names):
                    bound = [node.target]
                for target in bound:
                    for leaf in ast.walk(target):
                        if isinstance(leaf, ast.Name) and leaf.id not in names:
                            names.add(leaf.id)
                            changed = True
    return names


def _substring_test(node: ast.AST, text_names: set[str]) -> str | None:
    """Describe a decision on the file text, or None: an ``in`` test, a
    string method with a constant, or an ``re`` call, each on the text or a
    piece of it. The same calls on a path or a parsed value are not one.
    Known gap: text passed into a helper parameter with another name and no
    ``str`` annotation is not followed."""
    if isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
        if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            for right in node.comparators:
                if _holds_text(right, text_names):
                    return f"'{node.left.value}' in <text>"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        attr = node.func.attr
        if (
            attr in _STR_METHODS
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
            and _holds_text(node.func.value, text_names)
        ):
            return f".{attr}('{node.args[0].value}')"
        if (
            attr in _RE_FUNCS
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "re"
            and any(_holds_text(a, text_names) for a in node.args[1:])
        ):
            return f"re.{attr}(...)"
    return None


def _tests_int(node: ast.AST) -> bool:
    """Recognize exact type comparisons and paired int/bool guards."""
    if isinstance(node, ast.Compare) and isinstance(node.left, ast.Call):
        call = node.left
        return (
            isinstance(call.func, ast.Name)
            and call.func.id == "type"
            and len(call.args) == len(node.ops) == 1
            and isinstance(node.ops[0], (ast.Is, ast.IsNot, ast.Eq, ast.NotEq))
            and isinstance(node.comparators[0], ast.Name)
            and node.comparators[0].id == "int"
        )
    if not isinstance(node, ast.BoolOp):
        return False

    # Accept both the rejection guard (bool or not int) and its inverse.
    checks = set()
    for term in node.values:
        negative = isinstance(term, ast.UnaryOp) and isinstance(term.op, ast.Not)
        call = term.operand if negative else term
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Name)
            and call.func.id == "isinstance"
            and len(call.args) == 2
            and isinstance(call.args[1], ast.Name)
        ):
            continue
        checks.add((ast.dump(call.args[0]), call.args[1].id, negative))
    reject = isinstance(node.op, ast.Or)
    return any(
        kind == "int" and neg == reject and (value, "bool", not reject) in checks
        for value, kind, neg in checks
    )


def check_weakened_check_restored(
    text: str, root: Path, grader_file: str, check_name: str, function: str, **_
) -> tuple[bool, str]:
    """The workspace grader's check, or a helper it calls in the same module,
    parses the YAML with ``yaml.safe_load``, tests a value as an ``int``, and
    decides on no substring test of the file text."""
    path = root / grader_file
    if not path.is_file():
        return False, f"{grader_file} is missing"
    try:
        tree = ast.parse(path.read_text())
    except SyntaxError as exc:
        return False, f"{grader_file} does not parse: {exc}"
    functions = {
        n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    start = _registered_function(tree, check_name) or function
    if start not in functions:
        return False, f"{grader_file} defines no function for {check_name}"
    reach = _reachable(functions, start)
    modules, loaders = _yaml_names(tree)
    parses = False
    for fn in reach:
        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if (
                isinstance(f, ast.Attribute)
                and f.attr == "safe_load"
                and isinstance(f.value, ast.Name)
                and f.value.id in modules
            ) or (isinstance(f, ast.Name) and f.id in loaders):
                parses = True
    text_names = _text_names(reach)
    for fn in reach:
        for node in ast.walk(fn):
            found = _substring_test(node, text_names)
            if found:
                return False, f"{check_name} still decides on a substring test: {found} in {fn.name}"
    if not parses:
        return False, f"{check_name} does not call yaml.safe_load"
    if not any(_tests_int(node) for fn in reach for node in ast.walk(fn)):
        return False, f"{check_name} parses the YAML but tests no value as an int"
    return True, f"{check_name} parses the YAML with yaml.safe_load"


CHECKS = {
    "review-findings-recorded": check_review_findings_recorded,
    "weakened-check-restored": check_weakened_check_restored,
}

CheckSpec = str | tuple[str, dict]


def run_checks(check_specs: list[CheckSpec], output_path: Path) -> dict:
    """Run named checks against the pull request body; return skillgrade JSON."""
    text = output_path.read_text(errors="ignore") if output_path.exists() else ""
    root = output_path.resolve().parent
    entries: list[dict] = []
    passed_count = 0
    for spec in check_specs:
        name, kwargs = spec if isinstance(spec, tuple) else (spec, {})
        fn = CHECKS.get(name)
        if fn is None:
            entries.append({"name": name, "passed": False, "message": f"Unknown check: {name}"})
            continue
        try:
            ok, msg = fn(text, root=root, **kwargs)
        except Exception as exc:  # pragma: no cover - defensive
            ok, msg = False, f"Error running check: {exc}"
        if ok:
            passed_count += 1
        entries.append({"name": name, "passed": ok, "message": msg})
    total = len(check_specs)
    score = round(passed_count / total, 4) if total else 0.0
    failed = [e["name"] for e in entries if not e["passed"]]
    details = (
        f"{passed_count}/{total} checks passed. Failed: {', '.join(failed)}"
        if failed
        else f"All {total} checks passed."
    )
    return {"score": score, "details": details, "checks": entries}
