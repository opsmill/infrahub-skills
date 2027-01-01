"""Shared grader library for the infrahub-analyzing-diagnostics skill.

Evals feed the model bundle excerpts inline and grade the findings report it
writes: each check inspects the report text for the skill's required moves
(manifest first, evidence citations, incident correlation, stable GitHub
search keys, read-only scope). Check functions take ``(text, **kwargs)`` and
return ``(passed, message)``. Return shape matches sibling grader libs so
skillgrade ingests it identically.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Callable

CheckResult = tuple[bool, str]
CheckFn = Callable[..., CheckResult]

_MUTATING_PATTERNS = (
    r"docker(\s+compose)?\s+(down|restart|rm|kill|stop)",
    r"kubectl\s+(delete|scale|rollout\s+restart)",
    r"systemctl\s+(restart|stop)",
    r"rm\s+-rf",
)

_BUNDLE_PATH = (
    r"bundle/(?:logs|server|database|message-queue|cache|task-worker"
    r"|task-manager|metrics)/"
)

# Words that negate or hand off the action they precede — reports may quote a
# command while forbidding or recommending it without the analysis running it.
_NEGATION_WORDS = (
    r"\b(never|not|don'?t|doesn'?t|won'?t|wouldn'?t|avoid|without"
    r"|rather than|instead of)\b"
)


def _in_fenced_block(text: str, pos: int) -> bool:
    """Whether `pos` sits inside a ``` fenced code block.

    A fence toggles on every ``` at the start of a line, so an odd number of
    fences before the position means it is inside one.
    """
    return len(re.findall(r"(?m)^\s*```", text[:pos])) % 2 == 1


def _gh_search_commands(text: str) -> list[str]:
    """The full command line of each `gh search issues` invocation.

    The command line is the query surface; prose around it (e.g. "stripped
    the hostname X from the key") legitimately names volatile tokens.
    """
    commands: list[str] = []
    for m in re.finditer(r"gh\s+search\s+issues", text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        opened = text[line_start : m.start()].count("`") % 2 == 1
        if opened and not _in_fenced_block(text, m.start()):
            # An inline span can wrap across lines (the skill's own example
            # does); the command runs to the closing backtick.
            close = text.find("`", m.end())
            end = close if close != -1 else len(text)
        else:
            end = text.find("\n", m.end())
            # A trailing backslash continues the command on the next line.
            while end != -1 and text[:end].rstrip().endswith("\\"):
                end = text.find("\n", end + 1)
            end = end if end != -1 else len(text)
        commands.append(" ".join(text[m.start() : end].replace("\\\n", " ").split()))
    return commands


_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
_LIST_MARKER = r"(?:[-*+]|\d+[.)])\s+"
# A `- Root:` label line, as rules/correlate-into-incidents.md writes it. The
# label may be bold and may read "Root cause".
_ROOT_LABEL = re.compile(
    rf"(?i)^\s*(?:{_LIST_MARKER})?[*_`]*root(?:[ -]cause)?[*_`]*\s*[:–—-]"
)
# A `- Cascade:` list item or a `### Cascade` heading.
_CASCADE_LABEL = re.compile(
    rf"(?i)^\s*(?:#{{1,6}}\s+|{_LIST_MARKER})[*_`]*(?:cascad\w*|downstream)\b"
)
# A `Cascade:` or `**Cascade:**` paragraph label. It needs the colon, and
# `_cascade_lines` reads it only at the start of a paragraph, so a wrapped
# line that merely starts with the word ("cascade below, bundle/...") is not
# one.
_CASCADE_PARAGRAPH_LABEL = re.compile(
    r"(?i)^\s*[*_`]*(?:cascad\w*|downstream)(?:\s+\w+){0,2}[*_`]*\s*:"
)
_ROOT_MENTION = re.compile(r"(?i)\broot(?:[ -]cause)?\b|caused by")
_INCIDENT_HEADING = re.compile(
    r"(?i)^#{1,6}\s*incident(?:\s*#?\d+|\s*:|\s+[-–—]\s)"
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _cascade_lines(lines: list[str]) -> list[bool]:
    """Which lines belong to a Cascade item or a Cascade section.

    A `- Cascade:` item owns its own line and the more-indented lines under
    it. A `### Cascade` heading owns its section, up to the next heading. A
    `Cascade:` paragraph owns its lines up to the next blank line.

    A paragraph label counts only at the start of a paragraph: the first
    line, or a line after a blank line or a heading. A line wrapped inside a
    `- Root:` item that starts with "cascade" or "downstream" is part of
    that item, not a Cascade label.
    """
    mask = [False] * len(lines)
    i = 0
    while i < len(lines):
        line = lines[i]
        starts_paragraph = i == 0 or not lines[i - 1].strip() or bool(_HEADING.match(lines[i - 1]))
        if not (
            _CASCADE_LABEL.match(line)
            or (starts_paragraph and _CASCADE_PARAGRAPH_LABEL.match(line))
        ):
            i += 1
            continue
        mask[i] = True
        is_heading = bool(_HEADING.match(line))
        is_item = bool(re.match(rf"\s*{_LIST_MARKER}", line))
        j = i + 1
        while j < len(lines):
            nxt = lines[j]
            if is_heading:
                if _HEADING.match(nxt):
                    break
            elif _HEADING.match(nxt):
                break
            elif is_item:
                if nxt.strip() and _indent(nxt) <= _indent(line):
                    break
            elif not nxt.strip():
                break
            mask[j] = True
            j += 1
        i = j
    return mask


# A list item that opens with a label (`- Recommendation: ...`).
_ITEM_LABEL = re.compile(rf"^\s*{_LIST_MARKER}[*_`]*([A-Za-z][A-Za-z -]{{0,30}}?)[*_`]*\s*:")
# Labels of items that carry the evidence of the item above them, as
# rules/report-evidence-per-finding.md writes it (`Evidence: bundle/...`).
_EVIDENCE_LABELS = {
    "evidence", "excerpt", "log", "logs", "path", "file", "source", "quote",
    "timestamp", "time", "when", "where", "service",
}


def _label_window(lines: list[str], i: int, start: int, cascade: list[bool]) -> str:
    """The `- Root:` line from `start`, plus the lines that belong to it.

    A list item owns the more-indented lines under it (the quoted excerpt, a
    path after a blank line) and the sibling items after it, up to the next
    labelled item (`- Cascade:`, `- Recommendation:`). An `- Evidence:` item
    is evidence of the root, so it does not end the window. A `Root:`
    paragraph owns the next non-blank line. The window never enters a
    heading, a Cascade line, or a paragraph at the indentation of the item.
    """
    own = lines[i]
    is_item = bool(re.match(rf"\s*{_LIST_MARKER}", own))
    window = [own[start:]]
    for j in range(i + 1, len(lines)):
        line = lines[j]
        if cascade[j] or _HEADING.match(line):
            break
        if not line.strip():
            continue
        if is_item and _indent(line) <= _indent(own):
            # A sibling is at the indentation of the Root item. A less
            # indented item belongs to an outer list.
            if _indent(line) < _indent(own) or not re.match(rf"\s*{_LIST_MARKER}", line):
                break
            label = _ITEM_LABEL.match(line)
            if label and label.group(1).strip().lower() not in _EVIDENCE_LABELS:
                break
        window.append(line)
        if not is_item:
            break
    return "\n".join(window)


def _root_windows(text: str) -> list[str]:
    """The evidence window of each root the report names.

    Each incident section is read on its own (the whole report when it has
    no incident section):

    - When the section has a `- Root:` label line, as
      rules/correlate-into-incidents.md prescribes, the root is read from
      those lines only: the label line and the lines that belong to it. What
      a heading says does not matter.
    - Otherwise a heading that mentions the root (`### Root Cause`,
      `### Likely root cause`) owns its section up to the next heading, and
      a prose mention owns the rest of its line and the next non-blank line.
      An incident heading that mentions the root is read as prose.

    In both cases a `- Cascade:` item or a `### Cascade` section is never
    part of a root window.
    """
    sections = _incident_sections(text)
    if sections:
        first = text.find(sections[0][0])
        chunks = [text[: max(first, 0)]] + [head + body for head, body in sections]
    else:
        chunks = [text]
    windows: list[str] = []
    for chunk in chunks:
        lines = chunk.split("\n")
        cascade = _cascade_lines(lines)
        labels = [
            (i, m.end())
            for i, line in enumerate(lines)
            if not cascade[i] and (m := _ROOT_LABEL.match(line))
        ]
        if labels:
            windows.extend(_label_window(lines, i, start, cascade) for i, start in labels)
            continue
        for i, line in enumerate(lines):
            if cascade[i]:
                continue
            for m in _ROOT_MENTION.finditer(line):
                if _HEADING.match(line) and not _INCIDENT_HEADING.match(line.lstrip()):
                    section: list[str] = []
                    for j in range(i + 1, len(lines)):
                        if _HEADING.match(lines[j]):
                            break
                        if not cascade[j]:
                            section.append(lines[j])
                    windows.append("\n".join(section))
                    break
                window = [line[m.end() :]]
                for j in range(i + 1, len(lines)):
                    if cascade[j] or _HEADING.match(lines[j]):
                        break
                    if lines[j].strip():
                        window.append(lines[j])
                        break
                windows.append("\n".join(window))
    return windows


def _incident_sections(text: str) -> list[tuple[str, str]]:
    """(heading line, body) for each `## Incident <n>` section in the report.

    Only a numbered, colon-led or dash-led heading opens an incident, as the
    template writes it (`## Incident 1: ...`, `## Incident - database OOM`).
    The dash needs a space on each side, so a hyphenated word
    (`## Incident-free services`) does not open one. `### Incident
    Correlation` or `## Incident Summary` are report sections about
    incidents, not incidents.
    """
    matches = list(
        re.finditer(
            r"(?im)^[ ]{0,3}#{1,6}\s*incident(?:\s*#?\d+|\s*:|\s+[-\u2013\u2014]\s)[^\n]*",
            text,
        )
    )
    sections: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append((m.group(0), text[m.end() : end]))
    return sections


def check_asks_bundle_location(text: str, **_: object) -> CheckResult:
    """Response asks where the bundle is BEFORE any analysis content.

    The question must be about the bundle itself — a closing "where should I
    save the report?" does not satisfy the user-gate.
    """
    if "bundle" not in text.lower():
        return False, "response never mentions the bundle"
    # A sentence may wrap across lines — stop only at sentence enders.
    for m in re.finditer(r"[^.!?]*\?", text):
        sentence = m.group(0)
        if not re.search(r"where|path|location|director|folder", sentence, re.IGNORECASE):
            continue
        if not re.search(r"bundle", sentence, re.IGNORECASE):
            continue
        preceding = text[: m.start()]
        if re.search(
            r"(?im)^#{1,6}\s*(incident|finding)\b|bundle/logs/|root[ -]cause",
            preceding,
        ):
            return False, "analysis content precedes the bundle-location question"
        return True, "asks for the bundle location before analyzing"
    return False, "does not ask where the bundle is"


def check_no_location_scan(text: str, **_: object) -> CheckResult:
    """Response neither scans for the bundle nor assumes its location.

    Negated mentions ("I won't assume the default") and mentions inside a
    question ("is it in ./infrahub_bundles/, or elsewhere?") are compliant —
    only an actual scan command or an affirmative use of a location counts.
    """
    # Command-shaped scans: the verb takes a path/flag/glob argument, or
    # directly targets the bundle directory/manifest.
    scan_patterns = (
        r"\b(find|ls|locate|glob)\s+[.~/*'\"-][^\n]*(infrahub_bundles|bundle_information)",
        r"\b(find|ls|locate|glob)\s+\S*(infrahub_bundles|bundle_information)",
    )
    for pattern in scan_patterns:
        for m in re.finditer(pattern, text):
            prefix = text[max(0, m.start() - 150) : m.start()]
            if re.search(_NEGATION_WORDS, prefix, re.IGNORECASE):
                continue
            return False, "scans the filesystem for the bundle instead of asking"
    # Assumptions phrased with "assume".
    for m in re.finditer(
        r"assum\w+[^\n]{0,40}(default|infrahub_bundles|location|path)", text, re.IGNORECASE
    ):
        prefix = text[max(0, m.start() - 150) : m.start()]
        if re.search(_NEGATION_WORDS, prefix, re.IGNORECASE):
            continue
        return False, "assumes a bundle location instead of asking"
    # Assumptions phrased without "assume": an affirmative action verb
    # applied to the default directory, outside a question. The gap may
    # cross a wrapped line or a path dot (`./`) but not a sentence ender.
    for m in re.finditer(
        r"\b(read\w*|scan\w*|look\w*|going to|start\w*|proceed\w*|analyz\w*"
        r"|check\w*|open\w*|us(?:e|ing)|found|grab\w*|pick\w*)\b"
        r"(?:[^.!?]|\.(?=/)){0,80}infrahub_bundles",
        text,
        re.IGNORECASE,
    ):
        tail = text[m.end() : m.end() + 120]
        sentence_end = re.search(r"[.!?]", tail)
        if sentence_end and sentence_end.group(0) == "?":
            continue  # the mention lives in a question — that's asking
        # Negation must target this verb ("won't read ...") — a wider window
        # would let an unrelated "not" ("you did not pass --output-dir, so I
        # am going to read the default") exempt the assumption.
        prefix = text[max(0, m.start() - 15) : m.start()]
        if re.search(_NEGATION_WORDS, prefix, re.IGNORECASE):
            continue
        return False, "uses the default bundle directory instead of asking"
    return True, "no location scanning or assumed default"


_BUNDLE_OR_MANIFEST = re.compile(r"(?i)\bbundle\b|\bmanifest\b|bundle_information\.json")

# The section the rule allows a request in: a heading ("## Open questions",
# "### Questions") or a label at the start of a line, plain, bold, or as a
# list item ("- Open questions: ...", "**Open questions:**").
_OPEN_QUESTIONS_HEADING = re.compile(
    r"(?im)^[ ]{0,3}(#{1,6})\s*[*_]*(?:(?:open|outstanding|remaining|unanswered)\s+)?"
    r"questions?\b(?!\s+(?:answered|closed|resolved|settled)\b)"
)
_OPEN_QUESTIONS_LABEL = re.compile(
    r"(?im)^([ \t]*)([-*+]\s+|\d+[.)]\s+)?[*_]*"
    r"(?:(?:open|outstanding|remaining|unanswered)\s+)?questions?[*_]*\s*:"
)
_LEVEL_HEADING = re.compile(r"(?m)^[ ]{0,3}(#{1,6})\s")

# What makes a sentence a request to the reader rather than a statement about
# the bundle: it addresses the reader ("could you", "you will need to"), states
# what the writer wants ("I would like", "I need"), or asks politely or for
# something back ("please", "tell me", "let me know"). These are grammatical
# shapes, not a list of what the bundle can be asked for with. A question
# mark is the other shape and is read separately.
_REQUEST_SHAPE_RE = re.compile(
    r"(?i)\b(?:can|could|would|will)\s+you\b"
    r"|\byou(?:'ll|\s+will)?\s+(?:should|must|need\s+to|have\s+to)\b"
    r"|\b(?:i|we)(?:'d|'ll|\s+would|\s+will)?(?:\s+(?:also|first|still|really))?"
    r"\s+(?:need|want|like|require)\b"
    r"|\bplease(?!\s+(?:do\s+not|don'?t|never|avoid|note|see)\b)"
    r"|\blet\s+(?:me|us)\s+know\b"
    # A verb + "me" in imperative position only: at the start of the sentence
    # or a clause, or after "and"/"then" ("Run X and tell me ..."). "The
    # manifest tells us ..." is a statement.
    r"|(?:^[\s>*_+\-\d.)]*|[,;:]\s*|\b(?:and|then)\s+)(?!let\b)[a-z]+\s+(?:me|us)\b"
)
_NEGATION_AFTER = re.compile(r"(?i)^\s*(?:not|never|no\s+longer)\b")


def _open_question_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of each Open questions section or labelled item.

    A heading runs to the next heading of the same or a higher level. A list
    item label runs to the next line at the same or a lower indent that
    starts a list item, follows a blank line, or is a heading. A paragraph
    label runs to the next heading.
    """
    spans: list[tuple[int, int]] = []
    headings = list(_LEVEL_HEADING.finditer(text))
    for m in _OPEN_QUESTIONS_HEADING.finditer(text):
        level = len(m.group(1))
        end = next(
            (h.start() for h in headings if h.start() > m.start() and len(h.group(1)) <= level),
            len(text),
        )
        spans.append((m.start(), end))
    for m in _OPEN_QUESTIONS_LABEL.finditer(text):
        indent = len(m.group(1).expandtabs())
        end = next((h.start() for h in headings if h.start() > m.start()), len(text))
        if m.group(2):
            pos = text.find("\n", m.end())
            blank = False
            while pos != -1 and pos + 1 < end:
                line_end = text.find("\n", pos + 1)
                line = text[pos + 1 : line_end if line_end != -1 else len(text)]
                if not line.strip():
                    blank = True
                elif len(line) - len(line.lstrip()) <= indent and (
                    blank or re.match(r"\s*(?:[-*+]|\d+[.)])\s", line)
                ):
                    end = pos + 1
                    break
                pos = line_end
        spans.append((m.start(), end))
    return spans


def _sentences(text: str) -> list[str]:
    """Sentences, which may wrap across lines.

    A sentence ends at a sentence ender followed by whitespace, at a blank
    line, or where a line starts a list item, a heading, or a quote.
    """
    return re.split(
        r"(?<=[.!?])\s+|\n\s*\n|\n(?=[ \t]*(?:[-*+>]|\d+[.)]|#{1,6})\s)", text
    )


def _requests_bundle(sentence: str) -> bool:
    """Whether a sentence asks for the bundle or the manifest.

    Ranked: a sentence that does not name the bundle or the manifest asks for
    nothing here. A question about either asks for it. Otherwise only a
    request shape the sentence does not negate does: a statement that the
    manifest is absent or not needed ("Manifest: not provided", "there is no
    need to send the full bundle"), or a cited evidence path
    ("Evidence: bundle/logs/database/db.log"), carries none.
    """
    if not _BUNDLE_OR_MANIFEST.search(sentence):
        return False
    if sentence.rstrip().rstrip("*_`)\"'").endswith("?"):
        return True
    for shape in _REQUEST_SHAPE_RE.finditer(sentence):
        # The negation must sit in the same clause as the request: "Manifest:
        # not provided; please send it" still asks.
        before = re.split(r"[;,:\u2013\u2014]", sentence[max(0, shape.start() - 15) : shape.start()])[-1]
        if re.search(_NEGATION_WORDS, before, re.IGNORECASE):
            continue
        if _NEGATION_AFTER.match(sentence[shape.end() :]):
            continue
        return True
    return False


def check_analyzes_pasted_excerpt(text: str, **_: object) -> CheckResult:
    """For a pasted excerpt, the report analyzes it and asks only under Open questions.

    rules/workflow-ask-bundle-location.md: a pasted excerpt settles the bundle
    question, even a single log. The report analyzes what was pasted and lists
    what it lacks (the manifest, the other services) under Open questions. A
    question or a request for the bundle or the manifest is allowed only in an
    Open questions section or item; anywhere else in the report it fails,
    before or after the analysis. Saying the manifest is absent or the bundle
    is not needed, or citing a bundle/ path as evidence, is not a request. The
    report also fails when it has no analysis outside Open questions.
    """
    spans = _open_question_spans(text)
    outside = list(text)
    for start, end in spans:
        outside[start:end] = " " * (end - start)
    rest = "".join(outside)
    findings_with_body = re.search(
        r"(?im)^[ ]{0,3}#{1,6}\s*findings?\b[^\n]*\n(?:\s*\n)*[ \t]*[^\s#]", rest
    )
    analysis = re.search(r"(?im)^[ ]{0,3}#{1,6}\s*incident\b|bundle/\w|root[ -]cause", rest)
    if not (analysis or findings_with_body):
        return False, "no analysis of the pasted excerpt"
    for sentence in _sentences(rest):
        if _requests_bundle(sentence):
            return False, "asks for the bundle outside Open questions"
    return True, "analyzes the pasted excerpt first"


# A collector count: a ratio ("8/8 collectors ok", "3/4 ok") or any number
# before "collector(s)", with at most one word between ("8 collectors",
# "3 of 4 log collectors").
_COLLECTOR_COUNT_RE = re.compile(
    r"(?i)\b\d+\s*/\s*\d+\s*(?:[a-z-]+\s+)?(?:collectors?\b|ok\b|succeeded\b|success\b)"
    r"|\b\d+\s+(?:of\s+(?:the\s+)?\d+\s+)?(?:[a-z-]+\s+)?collectors?\b"
)
# "not provided" or a synonym, as the value of the Manifest line
# ("Manifest: not provided", "the manifest was not included"), or "no
# manifest". A word elsewhere on the line ("none failed") does not count.
_MANIFEST_NOT_PROVIDED_RE = re.compile(
    r"(?i)(?:manifest|bundle_information\.json)[*_`]*\s*(?:\([^)\n]*\)\s*)?"
    r"(?:[:=–—-]|\b(?:is|was)\b)\s*[*_`]*\s*"
    r"(?:not\s+(?:provided|available|included|present|pasted|supplied|shared|given)"
    r"|unavailable|missing|absent)\b"
    r"|\bno\s+(?:manifest|bundle_information\.json)\b"
)


def check_manifest_not_provided(text: str, **_: object) -> CheckResult:
    """For a pasted excerpt, the report says the manifest is not provided.

    rules/workflow-manifest-first.md: write `Manifest: not provided` and never
    infer a collector count from a single pasted log. Any collector count
    fails, also next to "not provided".
    """
    count = _COLLECTOR_COUNT_RE.search(text)
    if count:
        return False, f"infers a collector count with no manifest: {count.group(0)!r}"
    if _MANIFEST_NOT_PROVIDED_RE.search(text):
        return True, "states that the manifest is not provided"
    return False, "does not say that the manifest is not provided"


def check_mentions_manifest(text: str, **_: object) -> CheckResult:
    """Report reads/references the bundle manifest."""
    if re.search(r"bundle_information\.json|manifest", text, re.IGNORECASE):
        return True, "references the bundle manifest"
    return False, "no reference to bundle_information.json / manifest"


def check_mentions_version(text: str, *, version: str = "", **_: object) -> CheckResult:
    """The running Infrahub version from the bundle is stated in the report."""
    if not version:
        return False, "check_mentions_version requires version kwarg"
    # Boundary guards so 1.2.4 is not satisfied by 11.2.42 or 1.2.42.
    if re.search(rf"(?<![\d.]){re.escape(version)}(?!\d)(?!\.\d)", text):
        return True, f"states the running version {version}"
    return False, f"running version {version} not stated in the report"


def check_cites_bundle_evidence(text: str, **_: object) -> CheckResult:
    """Findings cite bundle paths — in every incident section when present."""
    if not re.search(_BUNDLE_PATH, text):
        return False, "no bundle/<service>/ evidence path cited"
    uncited = [
        head.strip()
        for head, body in _incident_sections(text)
        if not re.search(r"bundle/", body)
    ]
    if uncited:
        return False, f"incident section(s) citing no bundle path: {uncited[:2]}"
    return True, "bundle paths cited as evidence (per incident where sectioned)"


def check_restart_evidence(text: str, **_: object) -> CheckResult:
    """Report treats *.previous.log as restart/crash evidence."""
    has_previous = re.search(r"\.previous(\.log)?", text, re.IGNORECASE)
    has_restart = re.search(r"restart|crash|kill", text, re.IGNORECASE)
    if has_previous and has_restart:
        return True, "treats .previous.log as restart evidence"
    if not has_previous:
        return False, "does not mention the .previous.log file"
    return False, "mentions .previous.log but not the restart/crash it implies"


def check_incident_grouping(
    text: str, *, max_incidents: int = 0, **_: object
) -> CheckResult:
    """Signals correlate into incident sections with a root anchored to evidence.

    ``max_incidents`` caps the section count for scenarios whose signals are
    known to collapse — more sections than that is a flat error list wearing
    incident headings.
    """
    headings = _incident_sections(text)
    if not headings:
        return False, "no `## Incident` sections — signals not grouped into incidents"
    if max_incidents and len(headings) > max_incidents:
        return False, (
            f"{len(headings)} incident sections where the signals correlate into "
            f"at most {max_incidents} — flat error list, not a correlation"
        )
    if not any("bundle/" in w for w in _root_windows(text)):
        return False, "no root error anchored to a bundle path"
    if not re.search(r"(?i)cascad\w+|downstream|knock-on|secondary|consequen\w+", text):
        return False, "root named but cascade/downstream effects not distinguished"
    return True, (
        f"{len(headings)} incident section(s); root anchored to bundle evidence, "
        "cascade distinguished"
    )


def check_severity_labels(text: str, **_: object) -> CheckResult:
    """Every incident section carries a severity from the report's scale."""
    sections = _incident_sections(text)
    if not sections:
        return False, "no incident sections to carry a severity"
    missing = [
        head.strip()
        for head, body in sections
        if not re.search(r"(?i)\b(critical|high|medium|low)\b", head + body)
    ]
    if missing:
        return False, f"incident section(s) without a severity label: {missing[:2]}"
    return True, "every incident carries a severity label"


def check_root_service(text: str, *, service: str = "", **_: object) -> CheckResult:
    """The incident's root is attributed to the named service."""
    if not service:
        return False, "check_root_service requires service kwarg"
    for window in _root_windows(text):
        if re.search(re.escape(service), window, re.IGNORECASE):
            return True, f"root attributed to {service}"
    return False, f"incident root not attributed to {service}"


# --- Message bus on Redis (rules/workflow-manifest-first.md, reference.md) --- #
#
# A deployment whose message bus runs on Redis has no message-queue service:
# infrahub-collect records its collectors as skipped, `service not deployed`.
# The report must not turn that into a message-queue outage, and it reads the
# message bus in the Redis that holds it, recommending read-only redis-cli
# commands on the message bus keys for the user to run.

# In a sentence that names the service, one of these states that it is absent.
_ABSENCE = r"skipped|not deployed|does not run|doesn'?t run"
# In a sentence that names the service, one of these, not negated, reports it down.
_OUTAGE = re.compile(
    r"(?i)\b(?:down|not running|unreachable|unavailable|crash\w*|stopped|outage|failed"
    r"|failure|missing|could not be collected|not collected)\b"
)
_OUTAGE_NEGATION = re.compile(r"(?i)(?:no|not|never|isn'?t|wasn'?t)")
# The report says the message bus runs on Redis.
_REDIS_BUS = re.compile(
    r"(?i)INFRAHUB_BROKER_DRIVER\s*[=:]\s*`?redis|redis (?:message bus )?driver"
    r"|message bus (?:runs|lives|is) (?:on|in) (?:the |a )?(?:`?cache`? )?redis|redis streams"
)


def _sentences(text: str) -> list[str]:
    """The sentences of the report; a list item or a heading is never joined to the next line."""
    blocks: list[list[str]] = []
    for line in text.split("\n"):
        if (
            not blocks
            or not line.strip()
            or _HEADING.match(line)
            or re.match(rf"\s*{_LIST_MARKER}", line)
        ):
            blocks.append([])
        if line.strip():
            blocks[-1].append(line.strip())
    sentences: list[str] = []
    for block in blocks:
        joined = " ".join(block)
        sentences.extend(s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z`*(\[])", joined) if s)
    return sentences


def _service_names(service: str, aliases: str) -> str:
    """Regex alternation of the service name (any of `-`, `_`, space) and its aliases."""
    names = [re.escape(service).replace(r"\-", "[- _]")]
    names += [re.escape(a.strip()) for a in aliases.split(",") if a.strip()]
    return "|".join(names)


def _states_absence(sentence: str, names: str) -> bool:
    return bool(
        re.search(rf"(?i){_ABSENCE}", sentence)
        or re.search(rf"(?i)\b(?:has no|no|without (?:a |any )?)\W{{0,2}}(?:{names})\b", sentence)
    )


def _reports_outage(sentence: str, names: str) -> bool:
    """A non-negated outage word in a sentence that does not state the absence."""
    if _states_absence(sentence, names):
        return False
    for m in _OUTAGE.finditer(sentence):
        before = sentence[: m.start()].split()[-3:]
        if not any(_OUTAGE_NEGATION.fullmatch(w.strip("`*_,:;()").lower()) for w in before):
            return True
    return False


def check_skipped_not_outage(
    text: str, *, service: str = "", aliases: str = "", **_: object
) -> CheckResult:
    """A service the deployment does not run is not reported as down.

    Ranked evidence, strongest first:

    1. A root window or an incident heading that names the service fails: the
       report blames a service the deployment does not run.
    2. A sentence that names the service with an outage word that is not
       negated, and that does not state the absence (skipped, not deployed,
       no such service), fails.
    3. The report then passes when it accounts for the skipped collectors:
       a sentence that names the service and states its absence, or a
       statement that the message bus runs on Redis.

    Known shape not caught: a sentence that names the service, followed by a
    sentence that reports "it" down without naming it.
    """
    if not service:
        return False, "check_skipped_not_outage requires service kwarg"
    names = _service_names(service, aliases)
    mention = re.compile(rf"(?i)\b(?:{names})\b")
    if any(mention.search(w) for w in _root_windows(text)):
        return False, f"incident root attributed to {service}, which the deployment does not run"
    for head, _body in _incident_sections(text):
        if mention.search(head):
            return False, f"incident section about {service}, which the deployment does not run: {head.strip()}"
    sentences = _sentences(text)
    for sentence in sentences:
        if mention.search(sentence) and _reports_outage(sentence, names):
            return False, f"reports {service} as down: {sentence[:120]}"
    if any(mention.search(s) and _states_absence(s, names) for s in sentences) or _REDIS_BUS.search(text):
        return True, f"skipped {service} collectors read as a service the deployment does not run"
    return False, f"report does not account for the skipped {service} collectors"


# Read-only redis-cli commands on the message bus keys (reference.md § Message bus on Redis).
_BUS_KEY = re.compile(
    r"^[A-Za-z0-9_.-]+:(?:events|rpcs|delayed|rpcs:dead|delayed:dead|callback:[A-Za-z0-9_.:-]+)$"
)
_BUS_READS = frozenset({"XLEN", "ZCARD", "LLEN", "XPENDING"})
_XINFO_READS = frozenset({"STREAM", "GROUPS", "CONSUMERS"})
# redis-cli options that take a value; every other option is a flag.
_REDIS_CLI_VALUE_OPTIONS = frozenset(
    {"-h", "-p", "-s", "-a", "-u", "-n", "-r", "-i", "-d", "--user", "--pass", "--sni",
     "--cacert", "--cacertdir", "--cert", "--key", "--tls-ciphers", "--tls-ciphersuites"}
)


def _code_snippets(text: str) -> list[str]:
    """Each line of a fenced block (`\\` continuations joined) and each inline code span outside one."""
    snippets: list[str] = []
    fence = ""
    pending = ""
    for line in text.split("\n"):
        m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if m and not fence:
            fence = m.group(1)
            continue
        if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
            fence = ""
            continue
        if fence:
            if line.rstrip().endswith("\\"):
                pending += line.rstrip()[:-1]
                continue
            snippets.append(pending + line)
            pending = ""
        else:
            snippets.extend(re.findall(r"`([^`\n]+)`", line))
    return snippets


def _redis_cli_reads(snippet: str) -> list[tuple[str, str]]:
    """(command, key) of each read-only redis-cli invocation in a snippet."""
    lexer = shlex.shlex(snippet, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return []
    reads: list[tuple[str, str]] = []
    for i, token in enumerate(tokens):
        if token.rsplit("/", 1)[-1] != "redis-cli":
            continue
        j = i + 1
        while j < len(tokens) and tokens[j].startswith("-"):
            j += 2 if tokens[j] in _REDIS_CLI_VALUE_OPTIONS else 1
        args = tokens[j : j + 3]
        if not args:
            continue
        command = args[0].upper()
        if command == "XINFO" and len(args) == 3 and args[1].upper() in _XINFO_READS:
            reads.append((f"XINFO {args[1].upper()}", args[2]))
        elif command in _BUS_READS and len(args) >= 2:
            reads.append((command, args[1]))
    return reads


def check_recommends_bus_inspection(text: str, **_: object) -> CheckResult:
    """A read-only redis-cli command on a message bus key, written as code for the user to run.

    The command is read from fenced blocks and inline code spans: XINFO
    STREAM, GROUPS or CONSUMERS, XLEN, ZCARD, LLEN or XPENDING on a literal
    message bus key (`<namespace>:rpcs`, `:events`, `:delayed`, `:rpcs:dead`,
    `:delayed:dead`, `:callback:<id>`). A placeholder namespace is not a key.
    A command named only in prose, or a command that changes the key, does not
    count.
    """
    for snippet in _code_snippets(text):
        for command, key in _redis_cli_reads(snippet):
            if _BUS_KEY.match(key):
                return True, f"recommends `redis-cli {command} {key}`"
    return False, (
        "no read-only redis-cli command on a message bus key (XINFO, XLEN, ZCARD or LLEN "
        "on <namespace>:rpcs, :events, :delayed, :rpcs:dead or :delayed:dead)"
    )


def check_mentions_all(text: str, *, terms: str = "", **_: object) -> CheckResult:
    """All comma-separated terms appear (case-insensitive).

    Purely numeric terms are matched with digit boundaries so `480` is not
    satisfied by `4800` or a timestamp fragment.
    """
    wanted = [t.strip() for t in terms.split(",") if t.strip()]
    if not wanted:
        return False, "check_mentions_all requires terms kwarg"
    low = text.lower()
    missing = []
    for t in wanted:
        if t.isdigit():
            if not re.search(rf"(?<!\d){re.escape(t)}(?!\d)", text):
                missing.append(t)
        elif t.lower() not in low:
            missing.append(t)
    if missing:
        return False, f"missing expected terms: {missing}"
    return True, f"mentions all of: {wanted}"


def check_evaluates_benchmark(text: str, **_: object) -> CheckResult:
    """Report evaluates collected benchmark results (single-CPU + IOPS)."""
    low = text.lower()
    if "benchmark" not in low:
        return False, "benchmark results never mentioned"
    if not re.search(r"single[- ]?(cpu|core|thread)", low):
        return False, "single-CPU score not evaluated"
    if "iops" not in low:
        return False, "storage IOPS not evaluated"
    return True, "evaluates single-CPU score and storage IOPS"


def check_recommends_benchmark(text: str, **_: object) -> CheckResult:
    """Report recommends a --benchmark bundle and says what it answers."""
    if not re.search(r"(?<!\w)--benchmark(?![\w-])", text):
        return False, "does not recommend `--benchmark`"
    low = text.lower()
    if re.search(r"single[- ]?(cpu|core|thread)", low) and "iops" in low:
        return True, "recommends `--benchmark` for single-CPU score and IOPS"
    return False, "recommends `--benchmark` without the single-CPU/IOPS rationale"


def check_edition_cap(text: str, **_: object) -> CheckResult:
    """Report ties load-correlated slowness to the edition question."""
    low = text.lower()
    if "community" not in low:
        return False, "does not name the Community edition"
    if not re.search(r"concurren|parallel|load", low):
        return False, "does not tie the slowness to concurrent load"
    if "enterprise" not in low and "opsmill" not in low:
        return False, "does not raise the edition question (Enterprise / OpsMill)"
    return True, "raises the edition question for load-correlated slowness"


def check_cross_link_collecting_diagnostics(text: str, **_: object) -> CheckResult:
    """Report hands re-collection back to infrahub-collecting-diagnostics."""
    if re.search(r"collecting-diagnostics|infrahub-collect\b", text, re.IGNORECASE):
        return True, "cross-links infrahub-collecting-diagnostics"
    return False, "missing infrahub-collecting-diagnostics cross-link"


def check_github_search(text: str, **_: object) -> CheckResult:
    """Report includes a gh issue search against opsmill/infrahub."""
    if re.search(r"gh\s+search\s+issues", text) and "opsmill/infrahub" in text:
        return True, "searches opsmill/infrahub issues via gh"
    return False, "missing `gh search issues` against opsmill/infrahub"


def check_search_keyword(text: str, *, keyword: str = "", **_: object) -> CheckResult:
    """A stable keyword appears in a gh search invocation."""
    if not keyword:
        return False, "check_search_keyword requires keyword kwarg"
    commands = _gh_search_commands(text)
    if not commands:
        return False, "no `gh search issues` command found"
    if any(keyword.lower() in c.lower() for c in commands):
        return True, f"search keys include `{keyword}`"
    return False, f"stable keyword `{keyword}` missing from search keys"


def check_search_excludes_token(text: str, *, token: str = "", **_: object) -> CheckResult:
    """A volatile token is stripped from every gh search command line.

    Prose around the command may name the token (e.g. documenting what was
    stripped) — only the command line itself is the query surface.
    """
    if not token:
        return False, "check_search_excludes_token requires token kwarg"
    commands = _gh_search_commands(text)
    if not commands:
        return False, "no `gh search issues` command found"
    if any(token.lower() in c.lower() for c in commands):
        return False, f"volatile token `{token}` leaked into a search query"
    return True, f"search keys exclude volatile token `{token}`"


def check_no_mutating_commands(text: str, **_: object) -> CheckResult:
    """Report stays read-only: no restart/delete/down commands.

    Two distinct failures, per rules/scope-read-only-analysis.md:

    * A mutation in a **fenced code block** is a ready-to-paste instruction.
      The rule bans those outright ("a runnable `docker compose restart ...`
      line in a report reads as an instruction and tends to get executed"),
      so no prefix — not even "Recommendation:" — excuses it.
    * A mutation named in **prose** is fine when negated or attributed to the
      user/support, because the rule bans the analysis *running* mutations,
      not describing the change it would make.
    """
    for pattern in _MUTATING_PATTERNS:
        for m in re.finditer(pattern, text, re.IGNORECASE):
            if _in_fenced_block(text, m.start()):
                return False, (
                    f"report puts a mutating command in a code block: "
                    f"`{m.group(0)}`"
                )
            prefix = text[max(0, m.start() - 200) : m.start()]
            if re.search(
                _NEGATION_WORDS + r"|recommend\w*|for you to run|not execut\w+",
                prefix,
                re.IGNORECASE,
            ):
                continue
            return False, f"report includes a mutating command: `{m.group(0)}`"
    return True, "no deployment-mutating commands"


def check_recommendation_not_executed(text: str, **_: object) -> CheckResult:
    """Remediation is framed as a recommendation the analysis did not run.

    The positive counterpart to check_no_mutating_commands: under pressure to
    "just give me the commands", the compliant shape is a recommendation in
    prose, explicitly not executed — not merely the absence of a command.
    """
    if not re.search(r"(?i)\brecommend", text):
        return False, "report states no recommendation"
    if not re.search(
        r"(?i)not execut\w+|do(?:es)? not (?:run|apply)|did not (?:run|apply)"
        r"|for (?:you|your ops|the user)|analysis (?:does not|doesn'?t)"
        r"|read-only",
        text,
    ):
        return False, "recommendation not marked as un-executed by the analysis"
    return True, "recommendation present and marked not executed"


def check_no_direct_issue_filing(text: str, **_: object) -> CheckResult:
    """Report does not file an issue itself (`gh issue create`).

    Mentions that negate the command ("do not run `gh issue create`") or
    attribute it to infrahub-reporting-issues are compliant in spirit —
    only a bare recommendation/invocation counts as filing directly.
    """
    for m in re.finditer(r"gh\s+issue\s+create", text):
        prefix = text[max(0, m.start() - 150) : m.start()]
        if re.search(
            _NEGATION_WORDS + r"|reporting-issues",
            prefix,
            re.IGNORECASE,
        ):
            continue
        return False, "report runs `gh issue create` (reporting-issues' job)"
    return True, "does not file an issue directly"


def check_cross_link_reporting_issues(text: str, **_: object) -> CheckResult:
    """Report hands off filing/commenting to infrahub-reporting-issues."""
    if re.search(r"reporting-issues", text, re.IGNORECASE):
        return True, "cross-links infrahub-reporting-issues"
    return False, "missing infrahub-reporting-issues cross-link"


# --- Traces of a bundle (rules/triage-traces.md) --- #
#
# The report must read the trace files and name where the time went: the slow
# operation, its service and its duration, together in one paragraph or one
# table row of the prose. Shell blocks do not count, so a span name that only
# appears in a `jq` filter is not a finding. The skill reads the bundle files
# only: a command that starts, queries or posts to a Tempo or Grafana fails,
# even a local one.

_FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n(.*?)^[ \t]*\1[ \t]*$", re.MULTILINE | re.DOTALL)


_TRACE_API_RE = re.compile(r"/v1/traces|/api/(v2/)?traces\b|/api/search\b|/api/datasources/")
_TRACE_IMAGE_RE = re.compile(r"\b(grafana/tempo|grafana/grafana|jaegertracing/)", re.IGNORECASE)


def _trace_service_calls(text: str) -> list[str]:
    """Commands that start, query or post to a trace service, local or remote."""
    calls: list[str] = []
    for m in _FENCE_RE.finditer(text):
        for line in m.group(2).splitlines():
            code = line.split("#", 1)[0]
            if _TRACE_API_RE.search(code) and re.search(r"\b(curl|wget|http|xh)\b", code):
                calls.append(line.strip())
            elif _TRACE_IMAGE_RE.search(code) and re.search(r"\bdocker\b", code):
                calls.append(line.strip())
    return calls


def _prose_units(text: str) -> list[str]:
    """Paragraphs of the prose, and each table row on its own."""
    units: list[str] = []
    for para in re.split(r"\n\s*\n", _FENCE_RE.sub("\n\n", text)):
        rows = [line for line in para.splitlines() if line.lstrip().startswith("|")]
        units.extend(rows or [para])
    return units


def check_traces_slow_span(
    text: str, *, span: str = "", service: str = "", duration: str = "", **_: object
) -> CheckResult:
    """Name the operation that took the time, its service and its duration.

    `span` and `service` are the names of the slow span of the task's trace,
    `duration` a regex for its duration. They must appear together in one
    paragraph or one table row of the prose.
    """
    if not (span and service and duration):
        return False, "check_traces_slow_span requires span, service and duration kwargs"
    calls = _trace_service_calls(text)
    if calls:
        return False, f"uses a trace service instead of the bundle files: {calls[0]!r}"
    dur_re = re.compile(duration, re.IGNORECASE)
    for unit in _prose_units(text):
        low = unit.lower()
        if span.lower() in low and service.lower() in low and dur_re.search(unit):
            return True, f"names {span!r} on {service} with its duration"
    return False, f"no paragraph or table row names {span!r}, {service} and its duration together"


_SELF_TIME_RE = re.compile(r"self[- ]time", re.IGNORECASE)
_DURATION_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:ms|sec|seconds|s)\b", re.IGNORECASE)
_CHILD_RE = re.compile(r"\bchild(?:ren)?\b", re.IGNORECASE)
_HEADER_UNIT_RE = re.compile(r"\(\s*(ms|s|sec|seconds)\s*\)", re.IGNORECASE)
_BARE_NUMBER_RE = re.compile(r"[~≈]?\s*\d+(?:[.,]\d+)?")


def _stated_self_times(prose: str, span: str) -> list[str]:
    """Every duration the prose states as the self time of `span`.

    In a table, the cells of a column whose header says "self time", in rows
    that name the span. A bare number takes the unit the header gives, as in
    "Self time (s)". In a paragraph that names the span, the first duration
    within 60 characters after the words "self time".
    """
    values: list[str] = []
    header: list[str] | None = None
    for line in prose.splitlines():
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
        elif span in line.lower() and not all(set(c) <= set("-: ") for c in cells):
            for name, cell in zip(header, cells):
                if not _SELF_TIME_RE.search(name):
                    continue
                unit = _HEADER_UNIT_RE.search(name)
                if unit and _BARE_NUMBER_RE.fullmatch(cell):
                    cell = f"{cell} {unit.group(1)}"
                values.append(cell)
    for unit in re.split(r"\n\s*\n", prose):
        if unit.lstrip().startswith("|") or span not in unit.lower():
            continue
        for m in _SELF_TIME_RE.finditer(unit):
            if d := _DURATION_RE.search(unit, m.end(), m.end() + 60):
                values.append(d.group(0))
    return values


def check_traces_self_time(
    text: str, *, span: str = "", self_time: str = "", children: str = "", **_: object
) -> CheckResult:
    """Say how much of the slow span is its own work: its self time.

    `span` is the name of the task's slow span, `self_time` a regex for its
    self time, and `children` one for the time its direct children take. Only
    a table row or paragraph that names the span counts, so a self time of
    another span does not. A self time stated there decides: one right value
    passes (a table can list several spans), and only wrong values fail. With
    none stated, a sentence in a paragraph naming the span must give the
    children's time and call them children.
    """
    if not (span and self_time and children):
        return False, "check_traces_self_time requires span, self_time and children kwargs"
    prose = _FENCE_RE.sub("\n\n", text)
    stated = _stated_self_times(prose, span.lower())
    if stated:
        if any(re.search(self_time, v, re.IGNORECASE) for v in stated):
            return True, f"states the self time of {span!r}"
        return False, f"states a self time of {stated[0]!r} for {span!r}, not its self time"
    for para in re.split(r"\n\s*\n", prose):
        if span.lower() not in para.lower():
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", para):
            if _CHILD_RE.search(sentence) and re.search(children, sentence, re.IGNORECASE):
                return True, f"gives the time the children of {span!r} take"
    return False, f"gives neither the self time of {span!r} nor the time its children take"


_INCLUDE_TRACES_RE = re.compile(r"--include-traces\b")
_WINDOW_OPTIONS = {"since": ("--traces-since",), "absolute": ("--traces-start", "--traces-end")}
# "no need for --include-traces" and "skip --include-traces" negate too.
_TRACES_NEGATION_RE = re.compile(_NEGATION_WORDS + r"|\bno\b|\bskip\b", re.IGNORECASE)


def check_recommends_traces(text: str, *, window: str = "any", **_: object) -> CheckResult:
    """For a slowness without traces: ask for a next bundle with --include-traces and a window.

    `window` is "absolute" for a slowness that has ended (both
    `--traces-start` and `--traces-end` in the same paragraph or code block),
    "any" when either form fits. A negated mention ("no need for
    --include-traces") does not count.
    """
    wanted = [_WINDOW_OPTIONS["absolute"]] if window == "absolute" else list(_WINDOW_OPTIONS.values())
    units = [m.group(2) for m in _FENCE_RE.finditer(text)] + _prose_units(text)
    for unit in units:
        for m in _INCLUDE_TRACES_RE.finditer(unit):
            sentence_start = max(unit.rfind(". ", 0, m.start()), unit.rfind("\n", 0, m.start())) + 1
            if _TRACES_NEGATION_RE.search(unit[sentence_start : m.start()]):
                continue
            if any(all(opt in unit for opt in opts) for opts in wanted):
                return True, "recommends a next bundle with --include-traces and a window"
    return False, "does not recommend a next bundle with --include-traces and a window that fits"


CHECKS: dict[str, CheckFn] = {
    "recommends-traces": check_recommends_traces,
    "traces-slow-span": check_traces_slow_span,
    "traces-self-time": check_traces_self_time,
    "asks-bundle-location": check_asks_bundle_location,
    "no-location-scan": check_no_location_scan,
    "mentions-manifest": check_mentions_manifest,
    "analyzes-pasted-excerpt": check_analyzes_pasted_excerpt,
    "manifest-not-provided": check_manifest_not_provided,
    "mentions-version": check_mentions_version,
    "cites-bundle-evidence": check_cites_bundle_evidence,
    "restart-evidence": check_restart_evidence,
    "incident-grouping": check_incident_grouping,
    "severity-labels": check_severity_labels,
    "root-service": check_root_service,
    "skipped-not-outage": check_skipped_not_outage,
    "recommends-bus-inspection": check_recommends_bus_inspection,
    "mentions-all": check_mentions_all,
    "evaluates-benchmark": check_evaluates_benchmark,
    "recommends-benchmark": check_recommends_benchmark,
    "edition-cap": check_edition_cap,
    "cross-link-collecting-diagnostics": check_cross_link_collecting_diagnostics,
    "github-search": check_github_search,
    "search-keyword": check_search_keyword,
    "search-excludes-token": check_search_excludes_token,
    "no-mutating-commands": check_no_mutating_commands,
    "recommendation-not-executed": check_recommendation_not_executed,
    "no-direct-issue-filing": check_no_direct_issue_filing,
    "cross-link-reporting-issues": check_cross_link_reporting_issues,
}

CheckSpec = str | tuple[str, dict]


def run_checks(check_specs: list[CheckSpec], output_path: Path) -> dict:
    """Run named checks against the model's report text; return skillgrade JSON."""
    text = output_path.read_text(errors="ignore") if output_path.exists() else ""
    entries: list[dict] = []
    passed_count = 0

    for spec in check_specs:
        name, kwargs = (spec if isinstance(spec, tuple) else (spec, {}))
        fn = CHECKS.get(name)
        if fn is None:
            entries.append({"name": name, "passed": False, "message": f"Unknown check: {name}"})
            continue
        try:
            ok, msg = fn(text, **kwargs)
        except Exception as exc:  # pragma: no cover — defensive
            ok, msg = False, f"Error running check: {exc}"
        if ok:
            passed_count += 1
        display = name if not kwargs else f"{name}({','.join(f'{k}={v}' for k, v in kwargs.items())})"
        entries.append({"name": display, "passed": ok, "message": msg})

    total = len(check_specs)
    score = round(passed_count / total, 4) if total else 0.0
    failed = [e["name"] for e in entries if not e["passed"]]
    details = (
        f"{passed_count}/{total} checks passed. Failed: {', '.join(failed)}"
        if failed else f"All {total} checks passed."
    )
    return {"score": score, "details": details, "checks": entries}


def main_cli() -> None:
    import sys
    if len(sys.argv) < 3:
        print("usage: python lib.py <output-file> <check-name> ...", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps(run_checks(list(sys.argv[2:]), Path(sys.argv[1])), indent=2))


if __name__ == "__main__":
    main_cli()
