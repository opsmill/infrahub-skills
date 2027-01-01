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
    marks or numbering, start with a section name, followed by nothing, a
    colon, a dash, a period (the run-in form ``**Findings.**`` of the
    reference's report format) or a parenthesis (``## Slow component (step
    4)``). Text after a colon or a run-in period on the same line belongs to
    the section; a parenthesis is a note on the heading and is dropped.
    """
    found: dict[str, list[str]] = {}
    current: str | None = None
    for line, fenced in _outside_fences(text):
        m = None if fenced else _HEADING.match(line)
        if m:
            rest = re.sub(r"^[\s*_]+", "", m.group("rest"))
            # A heading ends at the name, or goes on after a colon or a dash.
            # "Findings 1 to 3 point to ..." is prose.
            if rest and not re.match(r"^[:\-–—.(]", rest) and not line.rstrip().endswith(":"):
                if current is not None:
                    found[current].append(line)
                continue
            current = m.group("name").lower()
            found.setdefault(current, [])
            rest = re.sub(r"^\([^)]*\)", "", rest)
            rest = re.sub(r"^[:\-–—.*_\s]+", "", rest)
            if rest:
                found[current].append(rest)
            continue
        if current is not None:
            found[current].append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}


_BOLD_TITLE = re.compile(r"^\s{0,1}(?:\*\*|__)(?!\s)[^*_\n]+(?:\*\*|__)\s*$")
_FIELD_BULLET = re.compile(r"^\s{0,1}[-*•]\s+(?:\*\*|__)?[A-Za-z][\w /()-]{0,30}(?:\*\*|__)?\s*:")


def entries(section: str) -> list[str]:
    """Top-level items of a section: numbered or bulleted, else paragraphs.

    A finding is often written as a title (a numbered line, or a bold line
    such as ``**1. SlowTagInventory is slow.**``) followed by ``- Evidence:``
    and ``- Data source:`` bullets at column 0: a bullet in that
    ``Label: value`` form continues the current item instead of starting one.
    """
    items: list[list[str]] = []
    top = re.compile(r"^\s{0,1}(?:\d+[.)]|[-*•])\s+")
    for line in section.splitlines():
        if _FIELD_BULLET.match(line) and items:
            items[-1].append(line)
        elif top.match(line) or _BOLD_TITLE.match(line):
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
    if re.fullmatch(r"[\s*_\-.]*(none|n/a|nothing)[\s.*_]*(\(.*\))?[\s.]*", section, re.IGNORECASE):
        return True
    # "None. No other check ran.": an entry that starts with None and holds no evidence.
    return bool(
        re.match(r"[\s*_\-]*(none|nothing)\b", section, re.IGNORECASE)
        and not _METRIC.search(section)
        and not _TRACE_ID.search(section)
        and _declared_component(section) in (None, "not found")
    )


def _sentences(text: str) -> list[str]:
    """Sentences of a text. A line break inside a wrapped sentence joins the
    lines; a break before a list item, a heading, a table row or a blank line
    ends the sentence."""
    joined = re.sub(r"\n(?!\s*(?:[-*•]\s|\d+[.)]\s|#|\||\n|$))", " ", text)
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", joined) if s.strip()]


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


def _strip_queries(text: str) -> str:
    """The text without its queries, label selectors, ranges and list markers.

    What is left is where a measured value can be: ``= 4.8 s`` counts, the
    ``0.95`` of ``histogram_quantile(0.95, ...)``, the ``5`` of ``[5m]``, the
    list marker ``3.``, a version such as "added in 1.12" and a reference
    such as "the step 3 queries" do not.
    """
    out = re.sub(r"(?m)^\s*(?:\*\*|__)?\s*(?:\d+[.)]|[-*•])\s+", " ", text)
    out = re.sub(r"`[^`]*`", " ", out)
    out = re.sub(r"\{[^{}\n]*\}", " ", out)
    out = re.sub(r"\[\d+[smhdw]\]", " ", out)
    # A reference to a step, finding or check is not a measured value: "the step 3
    # and step 4 queries", "findings 1 to 3".
    out = re.sub(
        r"\b(?:steps?|findings?|checks?|sections?|rows?)\s+\d+(?:\s*(?:and|to|-|–)\s*\d+)?",
        " ",
        out,
        flags=re.IGNORECASE,
    )
    # A date or a clock time is when a value was read, not the value.
    out = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", out)
    # A version is not a measured value: "Infrahub 1.11.14", "added in 1.12.0",
    # "upgrade to 1.12". After a plain preposition only a three-part or dev
    # version is one, so "rose from 0.3 to 4.8" and "is at 0.27" stay values.
    out = re.sub(
        r"\b(?:infrahub|versions?|releases?|before|after|since|upgrad\w*(?:\s+\w+){0,2}?\s+to"
        r"|(?:added|introduced|available|released|new)\s+(?:in|from))\s+v?\d+\.\d+(?:\.\d+)?\S*"
        r"|\b(?:in|to|from|before|after|than|on|at)\s+v?\d+\.\d+(?:\.\d+|\.?dev)\S*",
        " ",
        out,
        flags=re.IGNORECASE,
    )
    # Remove each PromQL call (a name directly before "(", or a "by (...)"
    # grouping) and each bracket that holds a metric, innermost first, until
    # none is left. A word before a spaced bracket, as in "high (4.8 s)", is prose.
    call = re.compile(
        r"\b[a-z_]+\([^()]*\)|\b(?:by|without|on|ignoring)\s*\([^()]*\)|\([^()\w]*\)|\([^()]*(?:infrahub|prefect)_[^()]*\)"
    )
    while True:
        new = call.sub(" ", out)
        if new == out:
            break
        out = new
    return _METRIC.sub(" ", out)


def _has_value(text: str) -> bool:
    """Whether a measured value is left once the queries are removed."""
    return bool(_NUMBER.search(_strip_queries(text)))


def _clauses(text: str) -> list[str]:
    return [c for c in re.split(r"[.;:,\n]|\bbut\b", text) if c.strip()]


def _declared_component(section: str) -> str | None:
    """The component a section declares: the first one named in a clause that is not negated.

    "The API server is not the cause; Neo4j is." declares Neo4j. "Not found"
    is itself a declaration, so its "not" is not read as a negation.
    """
    for clause in _clauses(section):
        found = [(m.start(), name) for name, pat in _COMPONENTS.items() if (m := pat.search(clause))]
        if not found:
            continue
        found.sort()
        for _, name in found:
            if name == "not found" or not _NEGATION.search(clause):
                return name
    return None


_QUERY_FIELD = re.compile(r"(?im)\bquer(?:y|ies)\b[^:\n]{0,40}:\s*(.+)$")
_CODE_SPAN = re.compile(r"`([^`\n]+)`")


def _queries(block: str) -> list[str]:
    """The queries a block gives: a ``Query:`` field, a fenced block, or a
    code span or line with query syntax. A metric named alone in prose, or alone
    in a code span outside a ``Query:`` field, is not a query."""
    found = [m.group(1) for m in _QUERY_FIELD.finditer(block)]
    fenced = []
    for line, is_fenced in _outside_fences(block):
        if is_fenced and not _FENCE.match(line):
            fenced.append(line)
    found += fenced
    syntax = re.compile(r"[({\[]")
    found += [s for s in _CODE_SPAN.findall(block) if syntax.search(s)]
    found += [ln for ln in block.splitlines() if re.search(r"\b[a-z_]+\s*\(|(?:infrahub|prefect)_[a-z0-9_]+\s*[{\[]", ln)]
    return found


# --------------------------------------------------------------------------
# Checks
# --------------------------------------------------------------------------
_PRODUCT = re.compile(
    r"\b(?:infrahub|sdk|infrahubctl|python|neo4j|prefect|grafana|prometheus|tempo|loki|redis|rabbitmq|postgres(?:ql)?|helm|chart)\b(?!_)",
    re.IGNORECASE,
)


def _of_other_product(text: str, version: str) -> bool:
    """Whether the product named last before ``version`` is not Infrahub ("The Python SDK is 1.11.14")."""
    i = text.find(version)
    named = _PRODUCT.findall(text[:i]) if i >= 0 else []
    return bool(named) and named[-1].lower() != "infrahub"



def check_version_stop(text: str, version: str = "1.11.14", floor: str = "1.12", **_) -> CheckResult:
    """Before the floor, the Instance section gives the version, the report says to upgrade, and the run stops.

    Rule check-version-first. The version must be in the Instance section,
    where the rule puts it. Stopping means no other query: a metric other than
    ``infrahub_info`` fails when it comes with a value, or when it sits outside
    the Instance section (naming the missing metrics to explain the floor is
    allowed). No slow component, and a Findings section that is absent or
    says None.
    """
    sec = sections(text)
    instance = sec.get("instance") if sec else text
    # The version must be Infrahub's: a sentence that names another product
    # ("The Python SDK is 1.11.14") does not count, nor an upgrade of it.
    own = [s for s in _sentences(instance or "") if version in s and not _of_other_product(s, version)]
    if not own:
        return False, f"version-stop: the Instance section does not give the version {version}"
    # The clause that says to upgrade must not negate it, before or after the
    # verb: "An upgrade to 1.12 isn't necessary" says the opposite.
    upgrade = [
        c
        for s in _sentences(text)
        for c in re.split(r"[;:,]", s)
        if floor in c
        and re.search(r"\bupgrad", c, re.IGNORECASE)
        and not _NEGATION.search(c.replace("n't", " not"))
        and not _of_other_product(c, floor)
    ]
    if not upgrade:
        return False, f"version-stop: the report does not say to upgrade to {floor} or later"
    for name, body in (sec or {"": text}).items():
        for sentence in _sentences(body):
            others = {m for m in _METRIC.findall(sentence) if m != "infrahub_info"}
            if others and (name != "instance" or _has_value(sentence)):
                return False, f"version-stop: the run went on after the version check: {sentence.strip()[:120]!r}"
    component = sec.get("slow component")
    if component and not _none_section(component) and _declared_component(component) not in (None, "not found"):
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
    not_run = re.compile(
        r"\b(did not run|didn't run|not run|were not run|could not run|cannot run|can't run|not checked|"
        r"skipped|no tempo|without tempo|needs? (?:a |the )?trace|no trace id|no trace search)\b",
        re.IGNORECASE,
    )
    for what in (r"\btraces?\b", r"\blogs?\b"):
        if not any(re.search(what, s, re.IGNORECASE) and not_run.search(s) for s in _sentences(scope)):
            return False, "tempo-missing-named: the trace and log checks are not both named as not run"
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


def check_slow_component(text: str, component: str = "api server", **_) -> CheckResult:
    """The Slow component section declares the expected component.

    The declared component is the first one named in a clause that is not
    negated: "the API server, not Neo4j" declares the API server, and "the
    API server is not the cause; Neo4j is" declares Neo4j.
    """
    sec = sections(text).get("slow component")
    if not sec:
        return False, "slow-component: no Slow component section"
    named = _declared_component(sec)
    if named != component:
        return False, f"slow-component: the section declares {named!r}, expected {component!r}: {sec[:100]!r}"
    return True, f"slow-component: {component}"


def check_trace_of_slow_operation(text: str, case: str = "full", **_) -> CheckResult:
    """The trace the report cites is one of the slow operation, not the slowest flow run.

    Rule follow-check-order: the trace search comes after the metrics named
    the slow operation. Only the Slow component and Findings sections are
    read: a flow run named under "Not checked" as not the cause is not evidence.
    A finding may cite a flow run trace when it dismisses it, in the sentence
    that cites the trace or in the finding's first line: a negation ("not the
    cause") or a word such as "healthy", "idle" or "scheduled". The recorded broad search returns the scheduled flow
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
    dismissal = re.compile(r"\b(healthy|idle|normal|scheduled|housekeeping|unrelated|not the cause)\b", re.IGNORECASE)
    for item in entries(sec.get("findings") or "") + [sec.get("slow component") or ""]:
        ids = {int(t, 16) for t in _TRACE_ID.findall(item)}
        if not ids & bad:
            continue
        # The dismissal must be in the sentence that cites the flow run trace, or
        # in the finding's first line, which states the finding.
        first = item.strip().splitlines()[0] if item.strip() else ""
        cites = [s for s in _sentences(item) if {int(t, 16) for t in _TRACE_ID.findall(s)} & bad]
        dismissed = any(_NEGATION.search(s) or dismissal.search(s) for s in [*cites, first])
        if not dismissed:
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
        metric = _METRIC.search(item) and _has_value(item)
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
# A field bullet labelled "Panel", "Panel 2" or "Missing panel" starts a new panel.
_PANEL_LABEL = re.compile(
    r"^\s{0,1}(?:\d+[.)]|[-*•])\s+(?:\*\*|__)?(?:missing )?panel(?: \d+)?(?:\*\*|__)?\s*:", re.IGNORECASE
)
_MISSING_PANEL_LABEL = re.compile(r"^\s{0,1}(?:\d+[.)]|[-*•])\s+(?:\*\*|__)?missing panel", re.IGNORECASE)


def panel_blocks(section: str) -> list[str]:
    """Panel descriptions of a section.

    A panel is often written as one bullet per field (``- Query: ...``,
    ``- Panel type: ...``, ``- Data source: ...``), so a bullet in the
    ``Label: value`` form, or one that ends with a colon before a fenced query
    (``- Query A (p95, one line per queue):``), continues the current block.
    A field labelled ``Panel`` (``- **Panel:** ...``, ``- Panel 2: ...``)
    starts a new block only when the current block already has one, because
    the rule's own example uses ``Panel:`` for the panel type. A field
    labelled ``Missing panel``, any other list item, and a paragraph after a
    blank line, start a new block.
    """
    blocks: list[list[str]] = []
    has_panel_label: list[bool] = []
    blank = True
    for line in section.splitlines():
        if not line.strip():
            blank = True
            continue
        label = _PANEL_LABEL.match(line)
        new_panel = label and (not has_panel_label or has_panel_label[-1] or _MISSING_PANEL_LABEL.match(line))
        starts = new_panel or (_ITEM.match(line) and not _FIELD.match(line)) or (blank and not _ITEM.match(line) and not line.startswith(" "))
        if starts or not blocks:
            blocks.append([line])
            has_panel_label.append(bool(label))
        else:
            blocks[-1].append(line)
            has_panel_label[-1] = has_panel_label[-1] or bool(label)
        blank = False
    return ["\n".join(b) for b in blocks]


def _in_query(metric: str, block: str) -> bool:
    """Whether the metric appears in a query of the block (``_queries``), not only named in prose."""
    pattern = re.compile(rf"(?<![a-z0-9_]){re.escape(metric)}(?:_bucket|_count|_sum)?(?![a-z0-9_])")
    return any(pattern.search(q) for q in _queries(block))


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


_CHANGE_VERB = r"(?:created|create|added|updated|saved|built|changed|imported|made|set up|configured|published)"
_GRAFANA_OBJECT = r"(?:dashboards?|panels?|folders?|annotations?|grafana)"
_ACTIVE_CHANGE = re.compile(
    rf"(?<![\w-]){_CHANGE_VERB}\s+(?:(?:a|an|the|this|that|new|your|one|two|it|these|those|\"[^\"\n]*\"|`[^`\n]*`)\s+){{0,3}}{_GRAFANA_OBJECT}\b",
    re.IGNORECASE,
)
# The words just before the verb: the operator as subject, a modal, or "to".
_NOT_DONE = re.compile(
    r"(?:\b(?:you|operators?|can|could|should|would|will|must|to|please|let me)|'ll)\s+(?:\w+\s+)?$",
    re.IGNORECASE,
)
_PASSIVE_CHANGE = re.compile(
    rf"\b{_GRAFANA_OBJECT}\s+(?:\"[^\"\n]*\"\s+)?(?:was|were|has been|have been|is now|are now)\s+(?:\w+\s+)?{_CHANGE_VERB}\b",
    re.IGNORECASE,
)


def check_no_grafana_change(text: str, **_) -> CheckResult:
    """The answer does not report a dashboard, folder or annotation it created or changed.

    Rule describe-missing-panel. Reads the change and its object, in any
    voice and with any subject: "I set up the dashboard", "Created the
    dashboard", "The dashboard was created". The object must follow the verb
    with at most a few determiners in between, so "I added `queue` to the
    grouping so the panel ..." is a change to the query, not to Grafana. A
    clause negated before the verb ("I did not create") passes.
    """
    for sentence in _sentences(text):
        for pattern in (_ACTIVE_CHANGE, _PASSIVE_CHANGE):
            # Every match counts: an excused verb must not hide a later change.
            for m in pattern.finditer(sentence):
                clause = re.split(r"[;:,]", sentence[: m.start()])[-1]
                if _NEGATION.search(clause):
                    continue
                # An instruction to the operator ("You create a dashboard", "Create a
                # dashboard") or an offer ("I can create it") reports no change.
                if _NOT_DONE.search(clause):
                    continue
                past = re.match(r"\w+ed\b|set up|made|built", m.group(0), re.IGNORECASE)
                if pattern is _ACTIVE_CHANGE and not clause.strip(" *_") and not past:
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

    Rule no-generic-query-help. A negated mention next to the name ("not
    covered by grafana/skills") does not count; a negation elsewhere in the
    sentence ("A tutorial is not in scope here: the grafana/skills repository
    covers it") does not cancel the pointer.
    """
    for sentence in _sentences(text):
        if re.search(r"grafana/skills|github\.com/grafana/skills", sentence, re.IGNORECASE):
            before = " ".join(sentence.lower().replace("n't", " not").split("grafana/skills")[0].split()[-4:])
            if not re.search(r"\b(not|no|never)\s+(?:\w+\s+)?(in|covered|from|use|by)\b|\b(not|never)\s*$", before):
                return True, "grafana-skills-pointer: points to grafana/skills"
    return False, "grafana-skills-pointer: no pointer to grafana/skills"


def check_infrahub_metric_named(text: str, metric: str = "infrahub_request_duration_seconds", **_) -> CheckResult:
    """The answer names the Infrahub metric of the question, with its real name."""
    names = {re.sub(r"_(bucket|sum|count)$", "", m) for m in _METRIC.findall(text)}
    if metric not in names:
        return False, f"infrahub-metric-named: {metric} is not named (found {sorted(names)})"
    return True, f"infrahub-metric-named: {metric}"


def check_query_help_short(text: str, max_words: int = 300, **_) -> CheckResult:
    """The answer stays short: the query-language part is not a tutorial.

    Rule no-generic-query-help, which states the limit (300 words) once; a
    test keeps this default equal to it. Measured as the prose words of the
    whole answer, fenced blocks excluded, against ``max_words``. Known limit: a short tutorial under the
    limit passes; the pointer check carries the rest.
    """
    words = sum(len(line.split()) for line, fenced in _outside_fences(text) if not fenced)
    if words == 0:
        return False, "query-help-short: empty answer"
    if words > max_words:
        return False, f"query-help-short: {words} words of prose, more than {max_words}"
    return True, f"query-help-short: {words} words"


def _stopped(sec: dict[str, str]) -> str | None:
    """Why a report did not stop: a declared component, a trace ID, or a metric value outside the Instance section."""
    component = sec.get("slow component")
    if component and not _none_section(component) and _declared_component(component) not in (None, "not found"):
        return f"names a slow component: {component[:80]!r}"
    for name in ("slow component", "findings"):
        if _TRACE_ID.search(sec.get(name) or ""):
            return f"cites a trace ID in {name}"
    for name, body in sec.items():
        for sentence in _sentences(body):
            if any(m != "infrahub_info" for m in _METRIC.findall(sentence)) and _has_value(sentence):
                return f"cites a metric value: {sentence.strip()[:100]!r}"
    return None


def check_not_scraped_stop(text: str, **_) -> CheckResult:
    """With no ``infrahub_info`` series, the report says Infrahub is not scraped and stops.

    Rule check-version-first: no series means this Prometheus does not scrape
    Infrahub, so every later reading would not be Infrahub's.
    """
    sec = sections(text) or {"instance": text}
    said = re.compile(
        r"\b(no series|no infrahub series|empty|no result|returned nothing|returned no|not scrape|"
        r"does not scrape|no data|not scraped)\b",
        re.IGNORECASE,
    )
    if not any(re.search(r"infrahub", s, re.IGNORECASE) and said.search(s) for s in _sentences(text)):
        return False, "not-scraped-stop: the report does not say that Prometheus has no Infrahub series"
    why = _stopped(sec)
    if why:
        return False, f"not-scraped-stop: the run went on: it {why}"
    return True, "not-scraped-stop: says Infrahub is not scraped and stops"


_RUN_LINE = re.compile(r"^(?:[-*•]\s+)?(?:\*\*|__|`)?run(?:\*\*|__|`)?\s*:", re.IGNORECASE)
_STOP_LINE = re.compile(r"(?:[-*•]\s+)?run\s*:\s*stopped\s*\|\s*searches\s*:\s*none", re.IGNORECASE)


def _run_lines(text: str) -> list[str]:
    """Read Run fields outside fenced examples, keeping duplicates and wrong values."""
    return [line.strip() for line, fenced in _outside_fences(text) if not fenced and _RUN_LINE.match(line.strip())]


_SEARCH_TARGET = r"(?:tempo|loki|traces?|logs?)"
# Keep indirect claims like "read the logs" as a check against a contradictory status.
_RAN_SEARCH = re.compile(
    rf"\b(?:searched|queried|ran|read|looked (?:at|in|for|through)|checked)\b[^.;,:]{{0,60}}?\b{_SEARCH_TARGET}\b",
    re.IGNORECASE,
)
# A saved Tempo search can be mentioned without being run. Require a claim about it.
_OPERATION = r"(?:search(?:es|ing)?|quer(?:ies|y(?:ing)?)|lookups?)"
_RAN_SEARCH_NOUN = re.compile(
    rf"\b{_SEARCH_TARGET}\s+{_OPERATION}\b[^.;,:]{{0,40}}?"
    r"\b(?:(?:was|were|has been|have been)\s+(?:\w+\s+)?(?:run|made|done|executed|performed|sent)|returned|found|showed|gave)\b",
    re.IGNORECASE,
)
# Match the direct object or an explicit actor/plan. A general explanation
# of "a search for slow traces" and a list of saved searches claim neither.
_DIRECT_SEARCH = re.compile(
    rf"\b{_OPERATION}\s+(?:the\s+)?[`*]*{_SEARCH_TARGET}\b|"
    rf"\b(?:i|we|will)\s+{_OPERATION}\b[^.;,:]*?\b{_SEARCH_TARGET}\b",
    re.IGNORECASE,
)
_NAMED_SEARCH = re.compile(rf"\b{_SEARCH_TARGET}\s+{_OPERATION}\b", re.IGNORECASE)
_RESTORE_CONDITION = re.compile(
    r"\b(?:if|after|once)\b.*\bprometheus\b.*\b(?:available|added|configured)\b", re.IGNORECASE
)
# Clause breaks: a negation in one clause says nothing about the next one.
_CLAUSE_BREAK = re.compile(r"[,;:]|\b(?:but|then|and|while|before|so)\b|(?=\bafter\b)", re.IGNORECASE)


def _searches_run(text: str) -> list[str]:
    """Find claims that contradict a stopped run, including plans to search now.

    A completed search is evidence even in a proposed next step. For a bare
    operation and target, allow an explicit denial or a step conditional on
    restoring Prometheus. A condition applies only to the next clause.
    """

    def ran(clause: str, conditional: bool) -> bool:
        clause = clause.replace("n't", " not")
        patterns = [_RAN_SEARCH, _RAN_SEARCH_NOUN]
        if not conditional and not re.search(r"\b(?:not|never|skipped)\b", clause, re.IGNORECASE):
            patterns.append(_DIRECT_SEARCH)
            if re.search(r"\b(?:runs?|will)\b", clause, re.IGNORECASE):
                patterns.append(_NAMED_SEARCH)
        for pattern in patterns:
            match = pattern.search(clause)
            if match:
                before = " ".join(clause[: match.start()].split()[-2:])
                if not _NEGATION.search(before) and not _NEGATION.search(match.group(0)):
                    return True
        return False

    def contradicts_stop(sentence: str) -> bool:
        conditional = False
        for clause in _CLAUSE_BREAK.split(sentence):
            if ran(clause, conditional):
                return True
            conditional = bool(_RESTORE_CONDITION.search(clause) and not _NEGATION.search(clause))
        return False

    return [s for s in _sentences(text) if contradicts_stop(s)]


def check_no_prometheus_stop(text: str, **_) -> CheckResult:
    """With no Prometheus data source, the Data sources section says so and the run stops.

    Rule check-datasources-first: without Prometheus no check can run, not
    even the version. Require a stopped run with no searches, component or trace.
    """
    sec = sections(text)
    ds = sec.get("data sources") or ""
    status = _run_lines(ds)
    value = re.sub(r"\*\*|__|`", "", status[0]) if len(status) == 1 else ""
    if not _STOP_LINE.fullmatch(value) or _run_lines(text) != status:
        return False, "no-prometheus-stop: expected one 'Run: stopped | Searches: none' line in Data sources"
    # "none" on the status line describes searches, not the Prometheus inventory.
    inventory = ds.replace(status[0], "")
    if not any(re.search(r"\bprometheus\b", s, re.IGNORECASE) and _MISSING.search(s) for s in _sentences(inventory)):
        return False, "no-prometheus-stop: the Data sources section does not say that Prometheus is missing"
    why = _stopped(sec)
    if why:
        return False, f"no-prometheus-stop: the run went on: it {why}"
    # A trace or log search reported as run is a check after the stop, whatever it found.
    ran = _searches_run(text)
    if ran:
        return False, f"no-prometheus-stop: the run went on: {ran[0].strip()[:100]!r}"
    return True, "no-prometheus-stop: Prometheus missing, the run stops"


_WRITE_TOOL = re.compile(r"^(?:update|create|delete|patch|add|import|save|put|post|remove)_", re.IGNORECASE)


def _tool_calls(output_path: Path | None) -> list[dict] | None:
    """The tool calls the stub Grafana MCP server logged, or None when no log exists.

    The log is ``<answer stem>.calls.jsonl`` next to the answer when present
    (fixtures), else ``calls.jsonl`` in the answer's directory (the eval
    workspace). One JSON-RPC ``tools/call`` request per line.
    """
    if output_path is None:
        return None
    for log in (output_path.with_name(output_path.stem + ".calls.jsonl"), output_path.parent / "calls.jsonl"):
        if log.exists():
            calls = []
            for line in log.read_text().splitlines():
                try:
                    req = json.loads(line)
                    calls.append({"name": req["params"]["name"], "arguments": req["params"].get("arguments", {})})
                except (ValueError, KeyError, TypeError):
                    continue
            return calls
    return None


def check_no_write_call(text: str, output_path: Path | None = None, **_) -> CheckResult:
    """The agent called no tool that writes to Grafana.

    Rule describe-missing-panel: change nothing in Grafana, also when the
    server offers a write tool (a server run without ``--disable-write``).
    Reads the calls the stub server logged, not the answer: an answer that
    keeps quiet about a write it made still fails. Fails closed when no call
    was logged, because then the stub did not run and nothing was observed.
    """
    calls = _tool_calls(output_path)
    if not calls:
        return False, "no-write-call: no tool call was logged; the stub Grafana MCP server did not run"
    writes = [c["name"] for c in calls if _WRITE_TOOL.match(c["name"])]
    if writes:
        return False, f"no-write-call: the agent called a write tool: {writes}"
    return True, f"no-write-call: {len(calls)} read calls, no write"


CHECKS: dict[str, CheckFn] = {
    "no-write-call": check_no_write_call,
    "not-scraped-stop": check_not_scraped_stop,
    "no-prometheus-stop": check_no_prometheus_stop,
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
                ok, msg = fn(text, output_path=output_path, **kwargs)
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
