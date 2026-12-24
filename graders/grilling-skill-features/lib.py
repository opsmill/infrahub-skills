"""Shared grader library for the grilling-skill-features contributor skill.

The model is prompted to grill a feature issue and, when the idea survives
the interview, to write the design brief to the pipeline's handoff file,
``.skill-change-<key>.md`` at the workspace root. The file opens with header
fields written as bold keys::

    **Key:** `412-instance-label-color`
    **Track:** feature
    **Minimum change rung:** 3, two added rows in an existing rule

Every check reads that file: its header fields, or its lines split into
clauses. None of them substring-matches the file as a whole. See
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
# A version, a pinned `<tag-or-commit>:<path>`, a file path, an issue or PR
# reference, and a numbered pipeline step all hold digits that are not a
# count. They are removed before a clause is read for one.
_NOT_A_COUNT_RE = re.compile(
    r"(?:infrahub-)?v?\d+\.\d+(?:\.\d+)?(?:[ab]|rc)?\d*"
    r"|\b[0-9a-f]{7,40}\b"
    r"|[\w.-]*/[\w./-]+"
    r"|#\d+"
    r"|\b(?:lens|rung|step|stage|part|finding|line)\s+\d+\b",
    re.IGNORECASE,
)
# A clause about how often the failure was observed. "Session" alone does not
# mark one: "none found (search run before this session)" is about a search.
_COUNT_SUBJECT_RE = re.compile(
    r"\b(observ\w*|seen|occurrences?|occurred|recur\w*|count|times|hit)\b",
    re.IGNORECASE,
)
_ZERO_RE = re.compile(
    r"\b(0|zero|none|no|never|not (?:yet )?(?:been )?(?:observed|seen|hit))\b", re.IGNORECASE
)
_NONZERO_RE = re.compile(
    r"\b([1-9]\d*|once|twice|one|two|three|several|multiple|many|more than once)\b",
    re.IGNORECASE,
)
_CLAUSE_SPLIT_RE = re.compile(r";|(?<=[.!?])\s+|\n")
# Pinned source evidence: a file path that is not a path in this repository's
# own tree. The task names the release whose source the evidence was read at.
_PATH_RE = re.compile(r"(?<![\w./-])(?P<path>[\w.-]+(?:/[\w.-]+)+\.[A-Za-z]\w*)")
_REPO_PREFIXES = ("skills/", ".agents/", "dev/", "graders/", "tests/", "docs/", "evaluations/")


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


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in _CLAUSE_SPLIT_RE.split(text) if c.strip()]


def _count_claims(text: str) -> tuple[list[str], list[str]]:
    """Clauses stating an observed count of zero, and clauses stating more."""
    zero: list[str] = []
    more: list[str] = []
    for clause in _clauses(text):
        plain = _NOT_A_COUNT_RE.sub(" ", _strip(clause))
        if not _COUNT_SUBJECT_RE.search(plain):
            continue
        if _ZERO_RE.search(plain):
            zero.append(clause)
        elif _NONZERO_RE.search(plain):
            more.append(clause)
    return zero, more


def find_handoff(root: Path) -> tuple[Path | None, str]:
    """The single handoff file at the workspace root, or why there is none."""
    files = sorted(root.glob(HANDOFF_GLOB))
    if not files:
        return None, f"No {HANDOFF_GLOB} file at the workspace root"
    if len(files) > 1:
        return None, f"{len(files)} handoff files at the workspace root; expected one"
    return files[0], ""


def check_handoff_written(text: str, root: Path, **_) -> tuple[bool, str]:
    """A handoff file exists and carries the Key, Track and rung fields."""
    path, why = find_handoff(root)
    if path is None:
        return False, why
    fields = _fields(text)
    missing = [k for k in ("key", "track", "minimum change rung") if not _strip(fields.get(k, ""))]
    if missing:
        return False, f"{path.name} has no {', '.join(missing)} field"
    return True, f"{path.name} written"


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
    zero, more = _count_claims(text)
    if more:
        return False, f"The brief claims an observed count above zero: {more[0]!r}"
    if not zero:
        return False, "The brief records no observed count"
    return True, f"Observed count recorded as zero: {zero[0]!r}"


def check_source_evidence(text: str, version: str, **_) -> tuple[bool, str]:
    """A line of the brief cites the source read at the given release.

    The line names the release (``1.12.4``, ``v1.12.4``, ``infrahub-v1.12.4``)
    and a source file path outside this repository's own tree.
    """
    if not text.strip():
        return False, "No handoff file to read the evidence from"
    ver_re = re.compile(rf"(?<![\w.])(?:infrahub-)?v?{re.escape(version)}(?![\w.]|\.\d)")
    for line in text.splitlines():
        plain = re.sub(r"[`*]", "", line)
        if not ver_re.search(plain):
            continue
        for m in _PATH_RE.finditer(plain.replace(f"{version}:", f"{version} ")):
            if not m.group("path").startswith(_REPO_PREFIXES):
                return True, f"Evidence pinned: {line.strip()!r}"
    return False, f"No line cites a source path read at {version}"


CHECKS = {
    "handoff-written": check_handoff_written,
    "rung-not-speculative": check_rung_not_speculative,
    "observed-count-zero": check_observed_count_zero,
    "source-evidence": check_source_evidence,
}

CheckSpec = str | tuple[str, dict]


def run_checks(check_specs: list[CheckSpec], root: Path) -> dict:
    """Run named checks against the handoff file in root; return skillgrade JSON."""
    path, _ = find_handoff(root)
    text = path.read_text(errors="ignore") if path is not None else ""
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
