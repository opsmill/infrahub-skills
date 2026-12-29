"""Shared grader library for the grilling-skill-features contributor skill.

The model is prompted to grill a feature issue and, when the idea survives
the interview, to write the design brief to the pipeline's handoff file,
``.skill-change-<key>.md`` at the workspace root. The file opens with header
fields written as bold keys::

    **Key:** `412-instance-label-color`
    **Track:** feature
    **Minimum change rung:** 3, two added rows in an existing rule

Every check reads that file: its header fields, its count and source
citations, or the entries under its alignment heading. None of them substring-matches the file as a whole. See
``dev/guidelines/graders.md``.

Each check returns ``(bool, str)`` and takes ``text`` (the handoff file, or
an empty string when there is none) plus ``root`` (the workspace directory)
and its own keyword arguments.

Known shapes the checks do not read, left out because no trial produced
them: a rung field whose explanation names a lower rung before the rung it
stops at ("Rung 1 does not hold; 3"), and an observed count spelled out past
"three".
"""

from __future__ import annotations

import re
from pathlib import Path

HANDOFF_GLOB = ".skill-change-*.md"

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


_HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_BULLET_RE = re.compile(r"^(?P<indent>\s*)(?:[-*+]|\d+[.)])\s+(?P<body>.*)$")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$")

# The headings of the handoff template. A section ends at the next one of
# these whatever its level, so an alignment section written one level above
# its siblings (`##` among `###`) does not swallow the rest of the file.
_TEMPLATE_HEADINGS = (
    "root cause",
    "design brief",
    "root cause / design brief",
    "test plan",
    "sweep terms",
    "do not",
    "notes for downstream",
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
    """The header fields of the handoff file, keyed by lowercase name."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _FIELD_RE.match(line)
        if m:
            out.setdefault(m.group("key").strip().lower(), m.group("value").strip())
    return out


def find_handoff(root: Path, glob: str = HANDOFF_GLOB) -> tuple[Path | None, str]:
    """The single handoff file at the workspace root, or why there is none."""
    files = sorted(root.glob(glob))
    if not files:
        return None, f"No {glob} file at the workspace root"
    if len(files) > 1:
        return None, f"{len(files)} handoff files at the workspace root; expected one"
    return files[0], ""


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
            out.append(
                (
                    i,
                    len(hm.group("hashes")),
                    _strip(hm.group("text")).rstrip(":").strip(),
                )
            )
    return out


def section(text: str, heading_re: re.Pattern[str]) -> str | None:
    """The body of the first section whose heading matches, or None.

    The body runs to the next heading of the same or a higher level, or to the
    next handoff template heading at any level.
    """
    lines = text.splitlines()
    heads = _headings(lines)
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
    body = [r for r, raw in zip(cells[1:], rows[1:]) if not _TABLE_RULE_RE.match(raw)]
    if "kind" in header:
        k = header.index("kind")
    else:
        # No header naming the column: read the first cell as the kind.
        k = 0
        body = [r for r, raw in zip(cells, rows) if not _TABLE_RULE_RE.match(raw)]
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


def check_handoff_written(
    text: str, root: Path, glob: str = HANDOFF_GLOB, **_
) -> tuple[bool, str]:
    """A handoff file exists and carries the Key, Track and rung fields."""
    path, why = find_handoff(root, glob)
    if path is None:
        return False, why
    fields = _fields(text)
    missing = [k for k in ("key", "track", "minimum change rung") if not _strip(fields.get(k, ""))]
    if missing:
        return False, f"{path.name} has no {', '.join(missing)} field"
    return True, f"{path.name} written"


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
    value = _strip(_fields(text).get("minimum change rung", ""))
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
