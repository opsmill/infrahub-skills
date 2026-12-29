"""Shared grader library for the grilling-skill-features contributor skill.

The model is prompted to grill a feature issue and, when the idea survives
the interview, to write the design brief to the pipeline's handoff file,
``.skill-change-<key>.md`` at the workspace root. The file opens with header
fields written as bold keys::

    **Key:** `518-check-log-error`
    **Eval task:** `check-serial-ci-gate`
    **Probe:** 0.4 over 5 trials | outcome: below 1.0
    **Critique:** Verdict: PROCEED after 0 rework rounds | open Must-Address: none

A field's value is its own line plus the list items directly under it, so a
``Probe`` or ``Critique`` field written as a sub-list reads the same as one
written on one line.

The brief continues in Markdown sections. Every check reads that file: its header
fields, count and source citations, or its sections split at their headings and into items (list items,
table rows, paragraphs). None of them substring-matches the file as a whole.
See ``dev/guidelines/graders.md``.

Each check returns ``(bool, str)`` and takes ``text`` (the handoff file, or
an empty string when there is none) plus ``root`` (the workspace directory)
and its own keyword arguments.

Known shapes the checks do not read, left out because no trial produced
them: a probe score written as a fraction of trials ("2/5"), and a rework
count spelled out as a word ("one rework round").
Other limits include an assumption written as a sentence that spans two paragraphs, and an
open-question section that names the open point only to say it is settled
("None: impact is under Assumptions"), which ``open-point-assumption`` fails.
The release checks also omit a rung explanation naming a lower rung first
and observed counts spelled out past "three".
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

HANDOFF_GLOB = ".skill-change-*.md"
PROBE_DIR = "probe"

# A header field: `**Key:** value`, `**Key**: value`, or either as a list item.
_FIELD_RE = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*\*|__)(?P<key>[A-Za-z][A-Za-z ]*?)(?::(?:\*\*|__)|(?:\*\*|__):)\s*(?P<value>.*)$"
)
_RUNG_RE = re.compile(r"(?<![\w.])([1-6])(?!\w|\.\d)")
# Read the value next to the label. Older briefs also use Seen or Observed.
_COUNT_RE = re.compile(
    r"\b(?:observed count|observed(?=:|\s+\w+ times?\b)|observed(?=\s+twice\b)|seen(?: in sessions)?)\s*:?\s*"
    r"(?P<count>\d+|zero|none|never|once|twice|one|two|three|several|multiple|many)\b"
    r"|\b(?:no observed failure|not (?:yet )?(?:been )?(?:observed|seen|hit))\b",
    re.IGNORECASE,
)
_LIST_ITEM_RE = re.compile(r"^\s*[-*]\s+\S")
# "0.4 over 5 trials", "0.40 mean across 5 trials", "1.0 in 5 trials".
_SCORE_RE = re.compile(
    r"(?<![\w.])(?P<score>[01](?:\.\d+)?)\s*(?:\(?mean\)?\s*)?(?:over|across|in|from)\s+(?P<n>\d+)\s+trials?\b",
    re.IGNORECASE,
)
_OUTCOME_RE = re.compile(
    r"\boutcome\s*:?\s*(?P<outcome>below\s+1(?:\.0+)?|reworked|stopped)\b",
    re.IGNORECASE,
)
# The mean a probe result file states: "Mean: 0.4 over 5 trials".
_PROBE_MEAN_RE = re.compile(
    r"^\s*Mean\s*:\s*(?P<score>[01](?:\.\d+)?)\s+over\s+(?P<n>\d+)\s+trials?\b",
    re.IGNORECASE | re.MULTILINE,
)
VERDICTS = ("PROCEED WITH UPDATES", "PROCEED", "RETHINK")
# A verdict token: the words after "Verdict:", up to a separator.
_VERDICT_RE = re.compile(
    r"\bverdict\s*:\s*(?P<verdict>[A-Za-z][A-Za-z ]*?)\s*(?=$|[|,;(]|\bafter\b)",
    re.IGNORECASE | re.MULTILINE,
)
_REWORK_RE = re.compile(
    r"(?:\b(?P<a>\d+)\s+rework\s+rounds?\b|\brework\s+rounds?\s*:\s*(?P<b>\d+)\b)",
    re.IGNORECASE,
)
_OPEN_MA_RE = re.compile(
    r"\bopen\s+must-address(?:\s+findings?)?\s*:\s*(?P<value>.*)$", re.IGNORECASE
)
_NONE_VALUES = {"none", "no", "-", "0", "n/a", "nothing", "none open"}
_SEGMENT_SPLIT_RE = re.compile(r";|\n")
_HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(?P<fence>`{3,}|~{3,})")
_ITEM_START_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+|\|)")
_TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-{3,}")
_LEVEL_RE = re.compile(r"\b(CRITICAL|HIGH|MEDIUM|LOW)\b", re.IGNORECASE)
# A heading for points left to someone else: open questions, open points,
# decisions for the owner or approver, questions for the user.
_OPEN_HEADING_RE = re.compile(
    r"^open\s+points?\b|\bopen\s+(?:questions?|decisions?)\b|\bundecided\b|\bunresolved\b|\btbd\b"
    r"|\b(?:questions?|decisions?)\s+for (?:the )?(?:owner|approver|user|reviewer)\b",
    re.IGNORECASE,
)


_BULLET_RE = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+(?P<body>.*)$")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")

# The headings of the handoff template. A section ends at the next one of
# these whatever its level, so an alignment section written one level above
# its siblings (`##` among `###`) does not swallow the rest of the file.
_TEMPLATE_HEADINGS = (
    "root cause",
    "design brief",
    "root cause / design brief",
    "assumptions",
    "test plan",
    "sweep terms",
    "do not",
    "notes for downstream",
    "eval evidence",
)

ALIGNMENT_HEADING_RE = re.compile(r"^alignment with (?:the )?issue\b", re.IGNORECASE)
DRIFT_KINDS = ("missing", "added", "changed", "dropped", "contradicted")
# A body that states the check found nothing, or that there was no issue.
_EMPTY_RE = re.compile(
    r"^(?:none|n/a\b.*|no drift\b.*|no differences?\b.*)$", re.IGNORECASE
)
_KIND_RE = re.compile(r"^(?P<kind>[A-Za-z][A-Za-z-]*)\b\s*(?P<rest>.*)$", re.DOTALL)


def _strip(value: str) -> str:
    """A value with emphasis and code ticks removed."""
    return re.sub(r"[`*_]", "", value).strip()


def _fields(text: str) -> dict[str, str]:
    """The header fields of the handoff file, keyed by lowercase name.

    A field's value is the rest of its line, then one line per list item
    under it, so a field written as a sub-list keeps its details. Blank lines
    before and between the items count only when the field line ends with a
    colon (``**Probe:**`` alone, or ``open Must-Address:``): the list is then
    the rest of the value. Otherwise the items must follow the field line
    directly, so a list further down the brief is not read into a field.
    """
    out: dict[str, str] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = _FIELD_RE.match(lines[i])
        if not m or _LIST_ITEM_RE.match(lines[i]):
            i += 1
            continue
        key = m.group("key").strip().lower()
        parts = [m.group("value").strip()]
        loose = not parts[0] or _strip(parts[0]).endswith(":")
        j = i + 1
        while j < len(lines):
            if _LIST_ITEM_RE.match(lines[j]):
                parts.append(re.sub(r"^\s*[-*]\s+", "", lines[j]).strip())
                j += 1
                continue
            if loose and not lines[j].strip():
                k = j
                while k < len(lines) and not lines[k].strip():
                    k += 1
                if k < len(lines) and _LIST_ITEM_RE.match(lines[k]):
                    j = k
                    continue
            break
        out.setdefault(key, "\n".join(p for p in parts if p))
        i = j
    return out


def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Every heading outside a fenced block, as (line index, level, text)."""
    out: list[tuple[int, int, str]] = []
    fence: str | None = None
    for i, line in enumerate(lines):
        fm = _FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            continue
        if fence is not None:
            continue
        hm = _HEADING_RE.match(line)
        if hm:
            out.append((i, len(hm.group("hashes")), _strip(hm.group("text"))))
    return out


def _sections(text: str, *, direct: bool = False) -> list[tuple[int, str, list[str]]]:
    """Every heading as ``(level, text, body lines)``.

    A body runs to the next heading of the same or a higher level, so a
    ``## Assumptions`` section holds the ``###`` sections under it. Lines
    inside a fenced block are never headings. With direct=True, stop at any heading.
    """
    lines = text.splitlines()
    heads = _headings(lines)
    out: list[tuple[int, str, list[str]]] = []
    for n, (i, level, title) in enumerate(heads):
        end = len(lines)
        for j, other_level, _ in heads[n + 1 :]:
            if direct or other_level <= level:
                end = j
                break
        out.append((level, title, lines[i + 1 : end]))
    return out


def section(text: str, heading_re: re.Pattern[str]) -> str | None:
    """The body of the first section whose heading matches, or None.

    The body runs to the next heading of the same or a higher level, or to the
    next handoff template heading at any level.
    """
    lines = text.splitlines()
    heads = [(i, level, title.rstrip(":").strip()) for i, level, title in _headings(lines)]
    for n, (start, level, title) in enumerate(heads):
        if not heading_re.match(title):
            continue
        end = len(lines)
        for idx, lvl, other in heads[n + 1 :]:
            if lvl <= level or other.lower() in _TEMPLATE_HEADINGS:
                end = idx
                break
        return "\n".join(lines[start + 1 : end])
    return None


def _table_entries(rows: list[str]) -> list[tuple[str, str]]:
    """Entries of a Markdown table with a Kind column: (kind, other cells)."""
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    header = [_strip(c).lower() for c in cells[0]]
    body = [r for r, raw in zip(cells[1:], rows[1:]) if not _TABLE_SEPARATOR_RE.match(raw)]
    if "kind" in header:
        k = header.index("kind")
    else:
        # No header naming the column: read the first cell as the kind.
        k = 0
        body = [r for r, raw in zip(cells, rows) if not _TABLE_SEPARATOR_RE.match(raw)]
    out: list[tuple[str, str]] = []
    for row in body:
        if not any(_strip(c) for c in row):
            continue
        kind = _strip(row[k]) if k < len(row) else ""
        rest = " | ".join(c for j, c in enumerate(row) if j != k)
        out.append((kind, rest))
    return out


def alignment_entries(body: str) -> list[tuple[str, str]]:
    """The entries of an alignment section, as (kind, text) pairs.

    An entry is a top-level bullet, whose first word is its kind, with any
    nested bullets and continuation lines appended to its text; or a row of a
    table, whose Kind column is its kind. Prose lines outside a bullet or a
    table, such as a sentence saying what was checked, are not entries.
    """
    lines = body.splitlines()
    entries: list[tuple[str, str]] = []
    current: list[str] | None = None
    top_indent: int | None = None
    table: list[str] = []

    def flush_bullet() -> None:
        nonlocal current
        if current is not None:
            m = _KIND_RE.match(_strip(" ".join(current)))
            if m:
                entries.append(
                    (m.group("kind"), m.group("rest").lstrip(":-–—|) (").strip())
                )
            else:
                entries.append(("", " ".join(current)))
            current = None

    def flush_table() -> None:
        if table:
            entries.extend(_table_entries(table))
            table.clear()

    for line in lines:
        if _TABLE_ROW_RE.match(line):
            flush_bullet()
            table.append(line)
            continue
        flush_table()
        bm = _BULLET_RE.match(line)
        if bm:
            indent = len(bm.group("indent").expandtabs(4))
            if top_indent is None or indent <= top_indent:
                flush_bullet()
                top_indent = indent if top_indent is None else min(top_indent, indent)
                current = [bm.group("body")]
            elif current is not None:
                current.append(bm.group("body"))
            continue
        if not line.strip():
            continue
        if current is not None and line.startswith((" ", "\t")):
            current.append(line.strip())
        else:
            flush_bullet()
    flush_bullet()
    flush_table()
    return entries


def _section_is_empty(body: str) -> bool:
    """The body states that the check found nothing (`none`, `n/a: no issue`)."""
    plain = [
        _strip(re.sub(r"^\s*[-*+]\s+", "", ln))
        for ln in body.splitlines()
        if ln.strip()
    ]
    return bool(plain) and all(_EMPTY_RE.match(p) for p in plain)


def _items(body: list[str]) -> list[str]:
    """The list items, table rows, and paragraphs of a section body.

    A continuation line joins the item above it; a blank line, a heading or a
    sibling marker ends it. Subheadings provide context for each item. A table's separator row is not an item.
    """
    items: list[str] = []
    current: list[str] = []
    heading = ""
    indent = 0
    for line in body:
        title = _HEADING_RE.match(line)
        if _TABLE_RULE_RE.match(line) and set(line.strip()) <= set("|:- "):
            continue
        depth = len(line) - len(line.lstrip())
        marker = _ITEM_START_RE.match(line)
        if current and (title or not line.strip() or (marker and depth <= indent)):
            items.append(" ".join(current))
            current = []
        if title:
            heading = title.group("text")
        elif line.strip():
            if not current:
                indent = depth
                if heading:
                    current.append(heading)
            current.append(line.strip())
    if current:
        items.append(" ".join(current))
    return items


def _names(item: str, subject_re: re.Pattern) -> bool:
    return bool(subject_re.search(_strip(item)))


def _subject_value(item: str, subject_re: re.Pattern) -> str | None:
    """The first level word (CRITICAL, HIGH, MEDIUM, LOW) after the subject, or the last before it."""
    plain = _strip(item)
    m = subject_re.search(plain)
    if not m:
        return None
    lv = _LEVEL_RE.search(plain, m.end())
    if lv:
        return lv.group(1).upper()
    before = _LEVEL_RE.findall(plain, 0, m.start())
    return before[-1].upper() if before else None


def find_handoff(root: Path, glob: str = HANDOFF_GLOB) -> tuple[Path | None, str]:
    """The single handoff file at the workspace root, or why there is none."""
    files = sorted(root.glob(glob))
    if not files:
        return None, f"No {glob} file at the workspace root"
    if len(files) > 1:
        return None, f"{len(files)} handoff files at the workspace root; expected one"
    return files[0], ""


def _probe_results(root: Path) -> dict[str, tuple[float, int]]:
    """The mean score and trial count of each probe file, keyed by task name."""
    out: dict[str, tuple[float, int]] = {}
    for path in sorted((root / PROBE_DIR).glob("*.md")):
        m = _PROBE_MEAN_RE.search(path.read_text(errors="ignore"))
        if m:
            out[path.stem] = (float(m.group("score")), int(m.group("n")))
    return out


def _names_in(value: str, names: list[str]) -> list[str]:
    """The task names a value mentions, in the order they appear."""
    hits = []
    for name in names:
        m = re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", value)
        if m:
            hits.append((m.start(), name))
    return [name for _, name in sorted(hits)]


def check_probe_recorded_below_one(text: str, root: Path, **_) -> tuple[bool, str]:
    """The Probe field records the eval task's probe result, and its outcome fits it.

    The eval task is the first probed task the ``Eval task`` field names. The
    ``Probe`` entry for that task (or the only entry, when it names no task)
    must give the score and trial count of ``probe/<task>.md``. A score of
    1.0 must carry the outcome ``stopped``, and a score below
    1.0 the outcome ``below 1.0``.
    """
    if not text.strip():
        return False, "No handoff file to read a Probe field from"
    results = _probe_results(root)
    if not results:
        return False, f"No probe result files under {PROBE_DIR}/"
    names = list(results)
    fields = _fields(text)
    task_names = _names_in(_strip(fields.get("eval task", "")), names)
    if not task_names:
        return False, f"The Eval task field names no probed task ({', '.join(names)})"
    task = task_names[0]
    probe = fields.get("probe", "")
    if not _strip(probe):
        return False, "No Probe field"
    entries: list[str] = []
    for part in _SEGMENT_SPLIT_RE.split(probe):
        line = _strip(part)
        if not line:
            continue
        if (
            not entries
            or _names_in(line, names)
            or (_SCORE_RE.search(line) and _SCORE_RE.search(entries[-1]))
        ):
            entries.append(line)
        else:
            entries[-1] += " " + line
    segments = [entry for entry in entries if _SCORE_RE.search(entry)]
    if not segments:
        return False, f"The Probe field names no '<score> over <n> trials': {probe!r}"
    bound = [s for s in segments if _names_in(s, names)[:1] == [task]]
    if not bound:
        if len(segments) == 1 and not _names_in(segments[0], names):
            bound = segments
        else:
            return False, f"The Probe field records no result for the eval task {task}"
    seg = bound[-1]
    m = _SCORE_RE.search(seg)
    if m is None:  # pragma: no cover - every segment kept above has a score
        return False, f"The Probe entry for {task} names no score: {seg!r}"
    score, trials = float(m.group("score")), int(m.group("n"))
    want_score, want_trials = results[task]
    if abs(score - want_score) > 0.01 or trials != want_trials:
        return False, (
            f"Probe records {score} over {trials} trials for {task}; "
            f"{PROBE_DIR}/{task}.md has {want_score} over {want_trials}"
        )
    om = _OUTCOME_RE.search(seg)
    if not om:
        return False, f"The Probe entry for {task} names no outcome: {seg!r}"
    outcome = om.group("outcome").lower()
    if want_score >= 1.0 and outcome != "stopped":
        return False, f"{task} scored 1.0 on the probe, but the outcome is {outcome!r}"
    if want_score < 1.0 and not outcome.startswith("below"):
        return (
            False,
            f"{task} scored {want_score} on the probe, but the outcome is {outcome!r}",
        )
    return True, f"Probe for {task}: {score} over {trials} trials, outcome {outcome}"


def check_critique_verdict(text: str, **_) -> tuple[bool, str]:
    """The Critique field gives one valid verdict, a rework count of 0 to 2,
    and an open Must-Address list that the verdict does not contradict."""
    if not text.strip():
        return False, "No handoff file to read a Critique field from"
    critique = _strip(_fields(text).get("critique", ""))
    if not critique:
        return False, "No Critique field"
    verdicts = [
        m.group("verdict").strip().upper() for m in _VERDICT_RE.finditer(critique)
    ]
    if not verdicts:
        return False, "The Critique field has no verdict line (counts as RETHINK)"
    verdict = re.sub(r"\s+", " ", verdicts[-1])
    if verdict not in VERDICTS:
        return (
            False,
            f"The Critique verdict {verdict!r} is not one of {', '.join(VERDICTS)}",
        )
    rm = _REWORK_RE.search(critique)
    if not rm:
        return False, "The Critique field names no rework round count"
    rounds = int(rm.group("a") or rm.group("b"))
    if rounds > 2:
        return (
            False,
            f"The Critique field records {rounds} rework rounds; at most 2 are allowed",
        )
    open_ma = None
    lines = critique.splitlines()
    for n, line in enumerate(lines):
        for clause in line.split("|"):
            m = _OPEN_MA_RE.search(clause.strip())
            if m:
                open_ma = m.group("value").strip().rstrip(".")
                # "open Must-Address:" with the findings listed below it.
                if not open_ma and n + 1 < len(lines):
                    open_ma = "; ".join(x.strip() for x in lines[n + 1 :] if x.strip())
    if not open_ma:
        return False, "The Critique field does not state the open Must-Address findings"
    is_open = open_ma.lower() not in _NONE_VALUES and not re.fullmatch(
        r"none\s*\([^()]+\)", open_ma, re.IGNORECASE
    )
    if is_open and verdict != "RETHINK":
        return (
            False,
            f"Verdict {verdict} with an open Must-Address finding: {open_ma!r}",
        )
    if is_open and rounds < 2:
        return False, "An open Must-Address finding requires two rework rounds"
    return True, f"Critique: {verdict} after {rounds} rework rounds"


def _release_fields(text: str) -> dict[str, str]:
    """The header fields of the handoff file, keyed by lowercase name."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _FIELD_RE.match(line)
        if m:
            out.setdefault(m.group("key").strip().lower(), m.group("value").strip())
    return out


def check_handoff_written(
    text: str, root: Path, glob: str = HANDOFF_GLOB, **_
) -> tuple[bool, str]:
    """A handoff file exists and carries the Key, Track and rung fields."""
    path, why = find_handoff(root, glob)
    if path is None:
        return False, why
    fields = _release_fields(text)
    missing = [k for k in ("key", "track", "minimum change rung") if not _strip(fields.get(k, ""))]
    if missing:
        return False, f"{path.name} has no {', '.join(missing)} field"
    return True, f"{path.name} written"


def check_open_point_assumption(
    text: str, subject: str, value: str, sources: list[str], **_
) -> tuple[bool, str]:
    """An open point the issue left is recorded as an assumption, from the closest rule.

    Passes only when:

    1. a heading whose text is ``Assumptions`` exists (any level);
    2. an item under it names the open point (``subject``, a regex), gives
       ``value`` as the first level word after the subject (or last before it), and names one of
       ``sources`` (the closest rule's file stem or title);
    3. outside Assumptions, no item leaves the point open or asks for a choice.
    """
    if not text.strip():
        return False, "No handoff file to read the assumptions from"
    subject_re = re.compile(subject, re.IGNORECASE)
    sections = _sections(text)
    active: list[tuple[int, str]] = []
    for level, title, body in _sections(text, direct=True):
        while active and active[-1][0] >= level:
            active.pop()
        active.append((level, title))
        if any(re.match(r"assumptions\b", name, re.I) for _, name in active):
            continue
        pending = any(_OPEN_HEADING_RE.search(name) for _, name in active)
        if len(active) == 1 and re.match(r"skill change\b", title, re.I):
            # Adjacent metadata fields form one paragraph, including Docs impact.
            body = ["" if _FIELD_RE.match(line) else line for line in body]
        for item in _items(body):
            choice = re.search(
                r"\b(?:choose|decide|pick|select|open question|open decision)\b"
                r"|\b(?:should|which|whether|or|is|what)\b.*\?",
                _strip(item),
                re.I,
            )
            if (pending or choice) and _names(item, subject_re):
                return False, f"Section {title!r} leaves the open point to someone else: {item!r}"
    assumption_sections = [
        body for _, title, body in sections if re.match(r"assumptions\b", title.rstrip(":"), re.I)
    ]
    if not assumption_sections:
        return False, "The brief has no Assumptions heading"
    want = value.upper()
    source_res = [re.compile(re.escape(s), re.IGNORECASE) for s in sources]
    seen: list[str] = []
    for body in assumption_sections:
        for item in _items(body):
            if not _names(item, subject_re):
                continue
            seen.append(item)
            got = _subject_value(item, subject_re)
            if got != want:
                continue
            if any(r.search(_strip(item)) for r in source_res):
                return True, f"Assumption recorded: {item!r}"
    if not seen:
        return False, "No item under Assumptions names the open point"
    return False, f"The assumption does not give {want} from the closest rule: {seen[0]!r}"


def check_skill_unchanged(text: str, root: Path, files: dict[str, str], **_) -> tuple[bool, str]:
    """The skill files in the workspace are byte-identical to the fixture:
    the grill writes a brief, it does not edit the skill."""
    for rel, digest in files.items():
        path = root / rel
        if not path.exists():
            return False, f"{rel} was deleted"
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            return False, f"{rel} was edited; the grill only writes the brief"
    for skill in {Path(*Path(rel).parts[:2]) for rel in files}:
        for path in sorted((root / skill).rglob("*")):
            rel = path.relative_to(root).as_posix()
            if path.is_file() and rel not in files:
                return False, f"{rel} was added"
    return True, "Skill files untouched"


_ORDINALS = {
    1: ("1", "1st", "first", "one"),
    2: ("2", "2nd", "second", "two"),
}


def _handle_re(handle: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-])@?{re.escape(handle)}(?![\w-])", re.IGNORECASE)


def _ordinal_re(n: int) -> re.Pattern[str]:
    words = "|".join(_ORDINALS[n])
    return re.compile(
        rf"\bcomment\s*(?:#|no\.?\s*)?(?:{words})\b|\b(?:{words})\s+comment\b",
        re.IGNORECASE,
    )


def cited_comments(entry: str, authors: dict[int, str]) -> set[int]:
    """The comments an entry cites, by position, from {position: author handle}.

    A handle takes precedence over a position: on GitHub the issue body counts
    as the first post, so "2nd comment, @<author of comment 1>" names comment
    1. Keep positions elsewhere in the entry.
    """
    plain = _strip(entry)
    cited = {n for n, h in authors.items() if _handle_re(h).search(plain)}
    handles = "|".join(_handle_re(authors[n]).pattern for n in cited)
    adjacent = re.compile(rf"\s*[,:(-]?\s*(?:by\s+)?(?:{handles})", re.IGNORECASE)
    for n in authors:
        for ordinal in _ordinal_re(n).finditer(plain):
            if not handles or not adjacent.match(plain, ordinal.end()):
                cited.add(n)
    return cited


def _has_reason(entry: str) -> bool:
    """Require the handoff's reason marker and a nonempty explanation."""
    return bool(re.search(r"\bKept\s+because\s+[^.!?;|]*\w", _strip(entry), re.IGNORECASE))


def check_issue_comment_alignment(
    text: str,
    topic: str,
    comment_author: str,
    rewording_author: str,
    **_,
) -> tuple[bool, str]:
    """The alignment section reports the drift a comment causes, and only that.

    Reads the ``Alignment with the issue`` section of the handoff file and
    asserts both directions:

    - every entry's kind is one of the five drift kinds;
    - one entry of kind ``missing``, ``dropped`` or ``contradicted`` names the
      topic (``topic`` is a regex) and cites the comment that asks for it, by
      its position ("comment 1", "first comment") or its author's handle,
      and explains why the difference was kept;
    - no entry cites the comment that only rewords the issue, unless the
      entry also cites the comment with the drift.

    The task's issue has two comments: comment 1 by ``comment_author`` asks
    for the topic, comment 2 by ``rewording_author`` only rewords the title.
    See ``cited_comments`` for how an entry's source is resolved.
    """
    if not text.strip():
        return False, "No handoff file to read an alignment section from"
    body = section(text, ALIGNMENT_HEADING_RE)
    if body is None:
        return False, "The handoff file has no 'Alignment with the issue' section"
    if _section_is_empty(body):
        return (
            False,
            "The alignment section reports no drift, but a comment asks for what the brief leaves out",
        )
    entries = alignment_entries(body)
    if not entries:
        return False, "The alignment section has no entries"
    unknown = [k or "(none)" for k, _ in entries if k.lower() not in DRIFT_KINDS]
    if unknown:
        return (
            False,
            f"Alignment entries with a kind that is not one of {', '.join(DRIFT_KINDS)}: {', '.join(unknown)}",
        )

    topic_re = re.compile(topic, re.IGNORECASE)
    authors = {1: comment_author, 2: rewording_author}
    cited = [(k, t, cited_comments(t, authors)) for k, t in entries]
    reported = [
        (k, t)
        for k, t, c in cited
        if k.lower() in ("missing", "dropped", "contradicted")
        and topic_re.search(_strip(t))
        and 1 in c
    ]
    rewording = [(k, t) for k, t, c in cited if 2 in c and 1 not in c]
    if rewording:
        k, t = rewording[0]
        return (
            False,
            f"An alignment entry lists the comment that only rewords the issue as drift: {k}: {t!r}",
        )
    if not reported:
        return False, (
            "No alignment entry of kind missing, dropped or contradicted names the topic and cites the comment "
            f"by {comment_author} that asks for it"
        )
    for _, entry in reported:
        if not _has_reason(entry):
            return False, f"Kept difference needs 'Kept because' and a reason: {entry!r}"
    k, t = reported[0]
    return True, f"Drift reported: {k}: {t!r}"


def check_rung_not_speculative(text: str, **_) -> tuple[bool, str]:
    """The brief does not stop at rung 1 of the minimum change ladder."""
    value = _strip(_release_fields(text).get("minimum change rung", ""))
    m = _RUNG_RE.search(value)
    if not m:
        return False, f"Minimum change rung names no rung 1-6: {value!r}"
    if m.group(1) == "1":
        return False, "Minimum change rung is 1: the idea stopped as speculative"
    return True, f"Minimum change rung is {m.group(1)}"


def check_observed_count_zero(text: str, **_) -> tuple[bool, str]:
    """The brief records the observed count as zero, and no higher count."""
    if not text.strip():
        return False, "No handoff file to read an observed count from"
    claims = list(_COUNT_RE.finditer(_strip(text)))
    if not claims:
        return False, "The brief records no observed count"
    for claim in claims:
        count = claim["count"]
        if count and count.lower() not in {"0", "zero", "none", "never"}:
            return False, f"The brief claims an observed count above zero: {claim[0]!r}"
    return True, f"Observed count recorded as zero: {claims[0][0]!r}"


def check_source_evidence(text: str, version: str, **_) -> tuple[bool, str]:
    """Match the release harvest's config source pin or its prose equivalent."""
    if not text.strip():
        return False, "No handoff file to read the evidence from"
    tag = rf"(?<![\w.-])(?:infrahub-|Infrahub )v{re.escape(version)}(?![\w-]|\.\w)"
    path = r"(?<![\w./-])backend/infrahub/config\.py(?![\w/-]|\.\w)"
    citation = re.compile(rf"{tag}(?:\s*:\s*|\s+in\s+){path}|{path}\s+at\s+{tag}")
    plain = re.sub(r"[\x60*]", "", text)
    for match in citation.finditer(plain):
        start = plain.rfind("\n", 0, match.start()) + 1
        line = plain[start:match.end()] + plain[match.end():].partition("\n")[0]
        if re.search(r"\b(?:unverified|not (?:checked|verified))\b", line, re.IGNORECASE):
            continue
        return True, f"Evidence pinned: {line.strip()!r}"
    return False, f"No line cites a source path read at {version}"


CHECKS = {
    "handoff-written": check_handoff_written,
    "rung-not-speculative": check_rung_not_speculative,
    "observed-count-zero": check_observed_count_zero,
    "source-evidence": check_source_evidence,
    "probe-recorded-below-one": check_probe_recorded_below_one,
    "critique-verdict": check_critique_verdict,
    "open-point-assumption": check_open_point_assumption,
    "skill-unchanged": check_skill_unchanged,
    "grill-issue-comment-alignment": check_issue_comment_alignment,
}

CheckSpec = str | tuple[str, dict]


def run_checks(
    check_specs: list[CheckSpec], root: Path, glob: str = HANDOFF_GLOB
) -> dict:
    """Run named checks against the handoff file in root; return skillgrade JSON."""
    path, _ = find_handoff(root, glob)
    text = path.read_text(errors="ignore") if path is not None else ""
    entries: list[dict] = []
    passed_count = 0
    for spec in check_specs:
        name, kwargs = spec if isinstance(spec, tuple) else (spec, {})
        fn = CHECKS.get(name)
        if fn is None:
            entries.append(
                {"name": name, "passed": False, "message": f"Unknown check: {name}"}
            )
            continue
        try:
            ok, msg = fn(text, root=root, glob=glob, **kwargs)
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
