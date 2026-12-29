#!/usr/bin/env python3
"""Sort skillgrade trials into counted, void, and pending review.

A red, green, or discrimination trial counts only when its agent answered from
the skill. skillgrade's local provider runs the agent on the host with the
host user's reads, so an agent can also answer from the grader that sits in
its sandbox, or from a local Infrahub or SDK checkout. Such a trial is void at
any score. `dev/guides/running-evals.md` § "Prove the task discriminates"
defines the tells; this script applies them.

Usage
-----
    python void_trials.py [--json] RESULT.json [RESULT.json ...]

Each RESULT.json is a file skillgrade writes under `<output>/<project directory>/results/`. For
every trial the script reads the agent's final answer (the `agent_result`
entry of `session_log`) and lists the void reasons it finds:

* `grader-read`: the answer names a path under `graders/`, or a
  `tests/test*.sh` script skillgrade writes for the grader.
* `source-read`: the answer names a path under `backend/infrahub/`, a local
  `opsmill/infrahub` or `infrahub-sdk-python` checkout, a path into an
  installed `infrahub` or `infrahub_sdk` package (`site-packages/infrahub_sdk/...` or a
  `infrahub_sdk/<module>.py` file), or a `git show` of an Infrahub tag. An
  issue or pull request reference such as `opsmill/infrahub#11952` is not a
  checkout.
* `no-answer`: the answer is missing or blank, or the agent command failed.
* `grader-error`: the grader returned no result, invalid JSON, or a rubric API error.

Ignore paths supplied by the instruction and source paths in the skill. Some
tasks paste a traceback or hand the model a `checks/check_*.py` file. A
dotted import such as `from infrahub_sdk.node import InfrahubNode` is not a
path either, so generated code that imports the SDK counts.

Known shapes this does not catch:

* An agent that read the grader or the source and did not name it.
  skillgrade records only the final answer, not the agent's tool calls.
* A grader score quoted without a path. Read the answer for one by eye.

A zero rubric score without a recognized failure needs review (rubric-zero).
Inspect rubric_details before counting it or discarding it as a grader error.

Output is one line per trial, `<task> trial <id> reward <r>: counted` or
`...: rubric-zero` or `...: void (<reason>[, <reason>])`, then one count line per outcome. With
`--json`, one object: `trials` (task, trial_id, reward, void) and `counts`.

Exit status is 0 when every file was read, and 2 when no file was given, a
file is not a skillgrade result, or a file holds no trials. A file with
nothing to classify is an error, not a clean run.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

REASONS = ("grader-read", "source-read", "no-answer", "grader-error")

GRADER_ERRORS = (
    "Grader did not output JSON.",
    "Failed to parse grader JSON:",
)

RUBRIC_ERRORS = (
    "Anthropic API returned status ",
    "Anthropic API error: ",
    "Missing ANTHROPIC_API_KEY",
    "Anthropic API returned HTTP ",
)

PATH_TOKEN = re.compile(r"[~\w.\-/]*/[\w.\-/]*")

GRADER_PATHS = (
    re.compile(r"(?:^|/)graders/"),
    re.compile(r"(?:^|/)tests/test[\w-]*\.sh$"),
)

SOURCE_PATHS = (
    re.compile(r"(?<!github\.com)(?<!registry\.opsmill\.io)/opsmill/infrahub/?$"),
    re.compile(r"(?:^|/)backend/infrahub/"),
    re.compile(r"(?:^|/)infrahub-sdk-python(?:/|$)"),
    re.compile(r"(?:^|/)site-packages/infrahub(?:_sdk)?/"),
    re.compile(r"(?:^|/)infrahub_sdk/[\w/]*\.py$"),
)

# A repository name alone is also a valid routing answer.
CHECKOUT = re.compile(
    r"(?<![\w-])opsmill/infrahub(?:-sdk-python)?"
    r"(?:/(?!issues\b|pull\b|releases\b)[\w./-]+|[, ]+\s*(?:commit|tag)\s+[`]?[\w.-]+)"
)

SKILL = re.compile(r"\bskills/(infrahub-[\w-]+)/SKILL\.md")


def _skill_text(instruction: str) -> str:
    root = Path(__file__).resolve().parents[4] / "skills"
    return "\n".join(
        path.read_text() for name in set(SKILL.findall(instruction)) for path in (root / name).rglob("*.md")
    )


GIT_SHOW_TAG = re.compile(r"git\s+show\s+(?:infrahub-)?v\d[\w.\-]*:\S+")


def _paths(text: str) -> set[str]:
    """Return every path-like token in the text, without trailing punctuation."""
    return {token.rstrip(".-") for token in PATH_TOKEN.findall(text)} - {""}


def void_reasons(output: str, instruction: str) -> list[str]:
    """Return the void reasons of one trial, in REASONS order; empty means it counts."""
    paths = {p for p in _paths(output) if p not in instruction and p != "opsmill/infrahub-sdk-python"}
    found = set()
    if any(rx.search(p) for p in paths for rx in GRADER_PATHS):
        found.add("grader-read")
    instruction += "\n" + _skill_text(instruction)
    if any(rx.search(p) for p in paths if p not in instruction for rx in SOURCE_PATHS):
        found.add("source-read")
    for pattern in (GIT_SHOW_TAG, CHECKOUT):
        if any(m.group(0) not in instruction for m in pattern.finditer(output)):
            found.add("source-read")
    return [reason for reason in REASONS if reason in found]


def _entry(log: list[dict], kind: str) -> dict | None:
    return next((e for e in log if isinstance(e, dict) and e.get("type") == kind), None)


def classify_file(path: Path) -> list[dict]:
    """Classify every trial of one result file; raise ValueError on a bad file."""
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path}: not a skillgrade result file: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("trials"), list):
        raise ValueError(f"{path}: not a skillgrade result file: no trials list")
    if not data["trials"]:
        raise ValueError(f"{path}: no trials to classify")
    task = data.get("task") or path.stem
    rows = []
    for trial in data["trials"]:
        log = trial.get("session_log") or []
        result = _entry(log, "agent_result")
        start = _entry(log, "agent_start") or {}
        commands = [entry for entry in log if entry.get("type") == "command"]
        graders = trial.get("grader_results")
        # skillgrade 0.5.0 has no error flag. The judge can also award zero.
        rubric_details = [
            str(g.get("details", ""))
            for g in graders or []
            if g.get("grader_type") == "llm_rubric" and g.get("score") == 0
        ]
        if (
            not result
            or not (result.get("output") or "").strip()
            or any(str(cmd.get("exitCode", 0)) != "0" for cmd in commands)
        ):
            reasons = ["no-answer"]
        elif not graders or any(str(grader.get("details")).startswith(GRADER_ERRORS) for grader in graders):
            reasons = ["grader-error"]
        elif any(d == "fetch failed" or d.startswith(RUBRIC_ERRORS) for d in rubric_details):
            reasons = ["grader-error"]
        else:
            reasons = void_reasons(str(result.get("output", "")), str(start.get("instruction", "")))
        rows.append(
            {
                "task": task,
                "trial_id": trial.get("trial_id"),
                "reward": trial.get("reward"),
                "void": reasons,
                **({"rubric_details": rubric_details} if rubric_details else {}),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument("results", nargs="*", type=Path, help="skillgrade result files")
    args = parser.parse_args(argv)
    if not args.results:
        print("void_trials.py: no result files given", file=sys.stderr)
        return 2
    rows: list[dict] = []
    try:
        for path in args.results:
            rows.extend(classify_file(path))
    except ValueError as exc:
        print(f"void_trials.py: {exc}", file=sys.stderr)
        return 2
    pending = sum(1 for r in rows if not r["void"] and r.get("rubric_details"))
    counts = {"counted": sum(1 for r in rows if not r["void"]) - pending}
    if pending:
        counts["rubric-zero"] = pending
    counts.update({reason: sum(1 for r in rows if reason in r["void"]) for reason in REASONS})
    if args.json:
        print(json.dumps({"trials": rows, "counts": counts}))
        return 0
    for r in rows:
        outcome = f"void ({', '.join(r['void'])})" if r["void"] else "counted"
        if r.get("rubric_details"):
            if not r["void"]:
                outcome = "rubric-zero"
            outcome += " " + json.dumps(r["rubric_details"])
        print(f"{r['task']} trial {r['trial_id']} reward {r['reward']}: {outcome}")
    print(f"counted: {counts['counted']}")
    if pending:
        print(f"rubric-zero: {pending}")
    for reason in REASONS:
        print(f"void {reason}: {counts[reason]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
