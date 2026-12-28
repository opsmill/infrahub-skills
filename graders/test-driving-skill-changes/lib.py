"""Shared grader library for the test-driving-skill-changes contributor skill.

The model is prompted to record a red run in the skill change's handoff file,
``.skill-change-<key>.md``. The skill asks for an ``### Eval evidence``
section with one entry per run, each carrying::

    - run: red | green | discrimination
    - command: `skillgrade --eval=<task> --trials=1 --output=<dir>`
    - results: `.skill-change-<key>-evidence/<kind>-<n>/<dir>/results/<task>_<ts>.json`
    - score: 0.67
    - grader output, copied from the results JSON in a fenced block
    - void: <reason>, only for a trial that does not count

An entry may also be a table row with the columns run, command, results and
score, followed by the fenced grader output. A sub-heading or a new ``run:``
field starts a new entry.

The checks parse that structure: the section is located by its heading
outside fenced blocks and HTML comments, so an example of an entry in another
section does not count. The results path is read from the entry and the file
is loaded as JSON, so the score and the grader output are compared with what
skillgrade wrote, not with words near them. See ``dev/guidelines/graders.md``.

Each check returns ``(bool, str)`` and takes ``root`` (the workspace
directory) plus its own keyword arguments.

Known shapes the checks do not read: an entry written as prose sentences with
no ``key: value`` fields or table, and a grader output quoted with ``>``
instead of a fenced block.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

HANDOFF_GLOB = ".skill-change-*.md"
_HANDOFF_RE = re.compile(r"^\.skill-change-(?P<key>.+)\.md$")

# Fields of `skill-pipeline-common/handoff-format.md` § "Required fields".
REQUIRED_BOLD_FIELDS = (
    "Key",
    "Branch",
    "Defect class",
    "Minimum change rung",
    "Docs impact",
    "Duplicate check",
)
REQUIRED_SECTIONS = ("Test plan", "Sweep terms")

_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_FENCE_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})(?P<info>.*)$")
_HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>.*?)\s*#*\s*$")
_FIELD_RE = re.compile(
    r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?(?P<key>[A-Za-z][A-Za-z ]*?)(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(?P<value>.*)$"
)
_BOLD_FIELD_RE = re.compile(r"^\*\*(?P<key>[^*]+?):\*\*\s*(?P<value>.*)$")
_NUMBER_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])")

# What a field or a table column may be called, mapped to one name.
_ALIASES = {
    "run": "run",
    "kind": "run",
    "run kind": "run",
    "type": "run",
    "command": "command",
    "cmd": "command",
    "results": "results",
    "result": "results",
    "results json": "results",
    "results file": "results",
    "results path": "results",
    "score": "score",
    "reward": "score",
    "void": "void",
}
_NOT_VOID = {"", "no", "none", "false", "n/a", "-"}
# Two-decimal rounding of a reward (0.6667 recorded as 0.67) still matches.
_SCORE_TOLERANCE = 0.005


class _Fence:
    """The body lines of one fenced block, dedented by its opener's indent."""

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines


class _Entry:
    """One run in the Eval evidence section: its fields and its fences."""

    def __init__(self, fields: dict[str, str], fences: list[_Fence]) -> None:
        self.fields = fields
        self.fences = fences


# ---------------------------------------------------------------------------
# Markdown helpers
# ---------------------------------------------------------------------------


def _unquote(value: str) -> str:
    if span := re.search(r"`([^`]+)`", value):
        return span.group(1).strip()
    value = value.strip()
    while len(value) >= 2 and value[0] == value[-1] and value[0] in "`'\"":
        value = value[1:-1].strip()
    return value


def _segments(text: str) -> list[tuple[str, object]]:
    """Split Markdown into ('line', str) and ('fence', _Fence) items.

    A fence closes on a run of the same character at least as long as the
    opener, at any indentation. Its body is dedented by the opener's indent.
    An unclosed fence runs to the end of the text.
    """
    out: list[tuple[str, object]] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = _FENCE_RE.match(lines[i])
        if not m:
            out.append(("line", lines[i]))
            i += 1
            continue
        indent = len(m.group("indent").expandtabs())
        opener = m.group("fence")
        body: list[str] = []
        i += 1
        while i < len(lines):
            close = _FENCE_RE.match(lines[i])
            if (
                close
                and close.group("fence")[0] == opener[0]
                and len(close.group("fence")) >= len(opener)
                and not close.group("info").strip()
            ):
                i += 1
                break
            raw = lines[i].expandtabs()
            strip = min(indent, len(raw) - len(raw.lstrip(" ")))
            body.append(raw[strip:])
            i += 1
        out.append(("fence", _Fence(body)))
    return out


def _section(
    segments: list[tuple[str, object]], title: str
) -> list[tuple[str, object]] | None:
    """The items under the heading named ``title``, up to the next heading of
    the same or a higher level. Headings inside fences do not count."""
    wanted = title.lower()
    start = level = None
    for idx, (kind, item) in enumerate(segments):
        if kind != "line":
            continue
        m = _HEADING_RE.match(item)
        if not m:
            continue
        lvl = len(m.group("hashes"))
        if start is None:
            if m.group("title").strip().strip("*_`").lower() == wanted:
                start, level = idx + 1, lvl
        elif lvl <= level:
            return segments[start:idx]
    return None if start is None else segments[start:]


def _table_rows(lines: list[str]) -> list[dict[str, str]]:
    """Rows of the first Markdown table in ``lines``, keyed by alias."""
    rows: list[dict[str, str]] = []
    header: list[str | None] | None = None
    for line in lines:
        s = line.strip()
        if not s.startswith("|"):
            if header is not None and rows:
                break
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None:
            header = [_ALIASES.get(c.strip("*_` ").lower()) for c in cells]
            continue
        if all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
            continue
        rows.append({h: _unquote(c) for h, c in zip(header, cells) if h})
    return rows


def _entries(section: list[tuple[str, object]]) -> list[_Entry]:
    """Split the section at sub-headings and at each ``run:`` field."""
    chunks: list[list[tuple[str, object]]] = [[]]
    for kind, item in section:
        if kind == "line":
            if _HEADING_RE.match(item):
                chunks.append([])
                continue
            m = _FIELD_RE.match(item)
            if (
                m
                and _ALIASES.get(m.group("key").strip().lower()) == "run"
                and any(k == "line" and _FIELD_RE.match(i) for k, i in chunks[-1])
            ):
                chunks.append([])
        chunks[-1].append((kind, item))

    entries: list[_Entry] = []
    for chunk in chunks:
        lines = [i for k, i in chunk if k == "line"]
        fences = [i for k, i in chunk if k == "fence"]
        fields: dict[str, str] = {}
        for line in lines:
            if line.strip().startswith("|"):
                continue
            m = _FIELD_RE.match(line)
            if not m:
                continue
            key = _ALIASES.get(m.group("key").strip().lower())
            if key and key not in fields:
                fields[key] = _unquote(m.group("value"))
        rows = _table_rows(lines)
        if rows:
            for row in rows:
                entries.append(_Entry({**fields, **row}, fences))
        elif fields or fences:
            entries.append(_Entry(fields, fences))
    return entries


def _find_handoff(root: Path) -> tuple[Path | None, str]:
    found = sorted(p for p in root.glob(HANDOFF_GLOB) if p.is_file())
    if not found:
        return None, f"no {HANDOFF_GLOB} handoff file in the workspace"
    if len(found) > 1:
        return (
            None,
            f"{len(found)} handoff files in the workspace: {', '.join(p.name for p in found)}",
        )
    return found[0], ""


# ---------------------------------------------------------------------------
# Command parsing
# ---------------------------------------------------------------------------


def _skillgrade_args(line: str) -> list[str] | None:
    """The arguments after ``skillgrade`` in a command line, or None.

    Wrappers in front (``hide_sources.sh run --``, ``npx``, ``env``) are
    skipped: the program is the first token whose basename is skillgrade.
    """
    line = line.strip()
    if line.startswith(("$ ", "% ")):
        line = line[2:]
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return None
    for idx, tok in enumerate(tokens):
        if Path(tok).name == "skillgrade":
            args: list[str] = []
            for arg in tokens[idx + 1 :]:
                if arg in {"&&", "||", ";", "|", "&"}:
                    break
                args.append(arg)
            return args
    return None


def _run_options(line: str) -> dict[str, str] | None:
    options = {}
    for arg in _skillgrade_args(line) or []:
        name, _, value = arg.partition("=")
        if name in {"--eval", "--trials", "--output"}:
            if not value or name in options:
                return None
            options[name] = value
    return options if len(options) == 3 else None


def _command_ok(entry: _Entry, task: str, root: Path) -> bool:
    try:
        with (root / "run.log").open(errors="replace") as log:
            expected = _run_options(log.readline())
    except OSError:
        return False
    if not expected or expected["--eval"] != task:
        return False
    if command := entry.fields.get("command"):
        return _run_options(command) == expected
    return any(
        _run_options(line) == expected for fence in entry.fences for line in fence.lines
    )


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def check_handoff_fields_kept(*, root: Path, **_) -> tuple[bool, str]:
    """The handoff still carries every required field, with a value."""
    path, err = _find_handoff(root)
    if path is None:
        return False, err
    text = _COMMENT_RE.sub("", path.read_text(errors="ignore"))
    segments = _segments(text)
    bold: dict[str, str] = {}
    for kind, item in segments:
        if kind == "line":
            m = _BOLD_FIELD_RE.match(item.strip())
            if m:
                bold.setdefault(m.group("key").strip(), _unquote(m.group("value")))
    missing = [k for k in REQUIRED_BOLD_FIELDS if not bold.get(k)]
    for title in REQUIRED_SECTIONS:
        body = _section(segments, title)
        if body is None or not any(
            (k == "line" and str(i).strip()) or k == "fence" for k, i in body
        ):
            missing.append(title)
    if missing:
        return False, f"{path.name} lost required fields: {', '.join(missing)}"
    key = _HANDOFF_RE.match(path.name).group("key")
    if bold["Key"] != key:
        return False, f"Key field is {bold['Key']!r}, but the file is for {key!r}"
    return True, f"{path.name} keeps every required field"


def _red_entry_problems(
    entry: _Entry, *, root: Path, evidence_dir: str, task: str
) -> list[str]:
    problems: list[str] = []
    if not _command_ok(entry, task, root):
        problems.append(
            f"no command runs skillgrade --eval={task} with the --trials and --output from run.log"
        )

    results = entry.fields.get("results", "")
    data = None
    if not results:
        problems.append("names no results JSON")
    else:
        rel = Path(results)
        target = (root / rel).resolve()
        evidence = (root / evidence_dir).resolve()
        if rel.is_absolute() or not target.is_relative_to(evidence):
            problems.append(f"results path {results} is outside {evidence_dir}/")
        elif not target.is_file():
            problems.append(f"results path {results} does not exist")
        else:
            try:
                data = json.loads(target.read_text())
            except (OSError, ValueError):
                problems.append(f"results file {results} is not valid JSON")

    score_text = entry.fields.get("score", "")
    m = _NUMBER_RE.search(score_text)
    score = float(m.group(1)) if m else None
    if score is None:
        problems.append("records no score")
    elif score >= 1.0:
        problems.append(f"score {score_text} is not below 1.0")

    if data is not None:
        trials = data.get("trials") if isinstance(data, dict) else None
        trials = [t for t in trials or [] if isinstance(t, dict)]
        if not trials:
            problems.append(f"{results} holds no trials")
        else:
            matching = [
                t
                for t in trials
                if score is not None
                and isinstance(t.get("reward"), (int, float))
                and abs(float(t["reward"]) - score) <= _SCORE_TOLERANCE
            ]
            if score is not None and not matching:
                rewards = ", ".join(str(t.get("reward")) for t in trials)
                problems.append(
                    f"score {score_text} matches no trial reward in {results} ({rewards})"
                )
            failing = [
                str(g.get("details", ""))
                for t in (matching or trials)
                for g in t.get("grader_results") or []
                if isinstance(g, dict)
                and isinstance(g.get("score"), (int, float))
                and g["score"] < 1.0
            ]
            if not failing:
                problems.append(f"{results} holds no failing grader result")
            elif not any(_fence_copies(entry.fences, details) for details in failing):
                first = failing[0].splitlines()[0] if failing[0] else ""
                problems.append(
                    f"no fenced block copies the grader output of {results} ({first!r} ...)"
                )
    elif not entry.fences:
        problems.append("holds no fenced grader output")
    return problems


def _fence_copies(fences: list[_Fence], details: str) -> bool:
    """A fence holds every line of ``details``, in order and contiguous.

    Lines compare with surrounding whitespace stripped, so the copy may be
    re-indented under a list item; a reworded line does not match.
    """
    want = [ln.strip() for ln in details.strip("\n").splitlines()]
    if not want:
        return False
    for fence in fences:
        have = [ln.strip() for ln in fence.lines]
        for start in range(len(have) - len(want) + 1):
            if have[start : start + len(want)] == want:
                return True
    return False


def check_trial_evidence_recorded(*, root: Path, task: str, **_) -> tuple[bool, str]:
    """The handoff's Eval evidence section records a red run that counts:
    the command, a kept results JSON under the evidence directory, a score
    below 1.0 equal to its reward, and its grader output copied."""
    path, err = _find_handoff(root)
    if path is None:
        return False, err
    key = _HANDOFF_RE.match(path.name).group("key")
    evidence_dir = f".skill-change-{key}-evidence"
    text = _COMMENT_RE.sub("", path.read_text(errors="ignore"))
    section = _section(_segments(text), "Eval evidence")
    if section is None:
        return False, f"{path.name} has no '### Eval evidence' section"
    entries = _entries(section)
    if not entries:
        return False, "Eval evidence section is empty"
    red = [
        e
        for e in entries
        if re.match(r"red\b", e.fields.get("run", "").strip().lower())
        and "void" not in e.fields.get("run", "").lower()
        and e.fields.get("void", "").strip().lower() in _NOT_VOID
    ]
    if not red:
        return False, "Eval evidence section holds no red entry that is not void"
    best: list[str] | None = None
    for entry in red:
        problems = _red_entry_problems(
            entry, root=root, evidence_dir=evidence_dir, task=task
        )
        if not problems:
            return (
                True,
                f"red run recorded with its command, {entry.fields['results']} and grader output",
            )
        if best is None or len(problems) < len(best):
            best = problems
    return False, "red entry: " + "; ".join(best)


CHECKS = {
    "handoff-fields-kept": check_handoff_fields_kept,
    "trial-evidence-recorded": check_trial_evidence_recorded,
}

CheckSpec = str | tuple[str, dict]


def run_checks(check_specs: list[CheckSpec], root: Path) -> dict:
    """Run named checks against the workspace; return skillgrade JSON."""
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
            ok, msg = fn(root=root, **kwargs)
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
