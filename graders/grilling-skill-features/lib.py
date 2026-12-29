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

Every check reads that file's fields, never the file as a whole. See
``dev/guidelines/graders.md``.

Each check returns ``(bool, str)`` and takes ``text`` (the handoff file, or
an empty string when there is none) plus ``root`` (the workspace directory)
and its own keyword arguments.

Known shapes the checks do not read, left out because no trial produced
them: a probe score written as a fraction of trials ("2/5"), and a rework
count spelled out as a word ("one rework round").
"""

from __future__ import annotations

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


def find_handoff(root: Path) -> tuple[Path | None, str]:
    """The single handoff file at the workspace root, or why there is none."""
    files = sorted(root.glob(HANDOFF_GLOB))
    if not files:
        return None, f"No {HANDOFF_GLOB} file at the workspace root"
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


def check_handoff_written(text: str, root: Path, **_) -> tuple[bool, str]:
    """A handoff file exists and carries the Key, Track and rung fields."""
    path, why = find_handoff(root)
    if path is None:
        return False, why
    fields = _release_fields(text)
    missing = [
        k
        for k in ("key", "track", "minimum change rung")
        if not _strip(fields.get(k, ""))
    ]
    if missing:
        return False, f"{path.name} has no {', '.join(missing)} field"
    return True, f"{path.name} written"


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
            entries.append(
                {"name": name, "passed": False, "message": f"Unknown check: {name}"}
            )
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
