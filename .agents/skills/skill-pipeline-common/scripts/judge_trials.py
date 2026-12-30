#!/usr/bin/env python3
"""Judge the trials of a probe run with the local `claude` or `codex` CLI.

`grilling-skill-features` Lens 6 probes a planned eval prompt on the unchanged
skill before any deterministic grader exists. skillgrade 0.5.0 can judge a
rubric only over HTTP with an API key (`llm_rubric`). This script judges the
same rubric with the agent CLI the user already signs in to, so the probe
needs no API key.

Usage
-----
    python judge_trials.py --rubric RUBRIC.md [--cli auto|claude|codex]
        [--model MODEL] [--timeout SECONDS] [--json] RESULT.json [RESULT.json ...]

Each RESULT.json is a file skillgrade writes under
`<output>/<project directory>/results/` for the probe task. The task carries a
placeholder grader, so the trials and their transcripts are skillgrade's, and
only the judging happens here.

For every trial the script:

1. Applies the void rules of `void_trials.py` (grader read, source read, no
   answer, grader error), and voids a trial whose answer names
   `prompts/quality.md` or the rubric file (`rubric-read`). A void trial is not
   judged.
2. Builds the judge prompt the way skillgrade's `llm_rubric` builds it: the
   rubric, the task instruction, every command with its output, and the
   final answer. The placeholder grader's result is left out.
3. Runs the judge CLI in a new, empty temporary folder, with the prompt on
   stdin. Claude runs without tools. Codex retains some tools in a read-only sandbox.
4. Parses the answer as skillgrade's `parseResponse` does. Where skillgrade
   falls back to a score of 0 (judge error, no score in the answer), this
   script voids the trial (`judge-error`), because a failed judgment is not a
   zero.

`--cli auto` (the default) uses `claude` when it is installed and `codex`
otherwise. Pass `--cli` to choose when both are installed.

Output is one line per trial, `<task> trial <id>: score <s>` or
`...: void (<reason>[, <reason>])`, then the CLI used, the number of valid
trials and their mean. With `--json`, one object: `cli`, `trials` (task,
trial_id, score, reasoning, void), `valid` and `mean` (null without a valid
trial).

Exit status is 0 when every file was read, and 2 when no file was given, a
file is not a skillgrade result, the rubric cannot be read, or no judge CLI is
installed.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess  # noqa: S404
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

import void_trials  # noqa: E402

CLIS = ("claude", "codex")

# skillgrade's agents hand the instruction to the agent CLI with this command.
# The judge already gets the instruction as text (src/graders/index.ts).
PROMPT_DELIVERY_COMMAND = re.compile(r"^echo '[A-Za-z0-9+/=]+' \| base64 -d > /tmp/\.prompt\.md$")

RUBRIC_NAMES = ("prompts/quality.md",)

# Codex has no switch that removes every tool. These features add tools that
# run commands, browse, call apps or plugins, or start agents. Only the ones
# the installed version lists are disabled, because an unknown name is an error.
CODEX_TOOL_FEATURES = (
    "shell_tool",
    "unified_exec",
    "code_mode_host",
    "apps",
    "plugins",
    "browser_use",
    "browser_use_external",
    "in_app_browser",
    "computer_use",
    "image_generation",
    "view_image",
    "multi_agent",
    "multi_agent_v2",
    "hooks",
)

PROMPT_TEMPLATE = """You are an evaluation judge. Score the following agent session on a scale from 0.0 to 1.0 based on the rubric below.

IMPORTANT CONTEXT: The agent runs inside a CLI wrapper (e.g., Gemini CLI). The agent's tool calls (file edits, shell commands) appear as text in the "Agent Output" section. This is a real execution trace, not hallucination — the "Commands Executed" section shows the CLI invocation and its captured output.

## Rubric
{rubric}

## Session Transcript
{transcript}

Respond with ONLY a JSON object: {{"score": <number>, "reasoning": "<brief explanation>"}}"""


class JudgeError(Exception):
    """The judge CLI failed or gave an answer without a score."""


def build_prompt(rubric: str, session_log: list[dict]) -> str:
    """Return the judge prompt for one trial, as skillgrade's llm_rubric builds it."""
    sections = []
    start = next((e for e in session_log if e.get("type") == "agent_start"), None)
    if start and start.get("instruction"):
        sections.append(f"## Task Instruction\n{start['instruction']}")
    commands = [
        e
        for e in session_log
        if e.get("type") == "command" and not PROMPT_DELIVERY_COMMAND.match(str(e.get("command", "")).strip())
    ]
    if commands:
        text = "\n\n".join(
            f"$ {e.get('command')}\n{e.get('stdout') or ''}"
            + (f"\nSTDERR: {e['stderr']}" if e.get("stderr") else "")
            + f"\n[exit code: {e.get('exitCode', 'unknown')}]"
            for e in commands
        )
        sections.append(f"## Commands Executed\n{text}")
    result = next((e for e in session_log if e.get("type") == "agent_result"), None)
    if result and result.get("output"):
        sections.append(f"## Agent Output\n{result['output']}")
    return PROMPT_TEMPLATE.format(rubric=rubric, transcript="\n\n".join(sections))


_JS_FLOAT = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def _js_parse_float(value: object) -> float | None:
    """Return JavaScript's parseFloat(value), or None where it gives NaN."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return None if math.isnan(value) else float(value)
    match = _JS_FLOAT.match(str(value).lstrip())
    return float(match.group(0)) if match else None


def _clamp(score: float) -> float:
    return max(0.0, min(1.0, score))


def parse_response(text: str) -> tuple[float, str]:
    """Parse a judge answer as skillgrade's parseResponse does; raise JudgeError without a score."""
    cleaned = re.sub(r"```(?:json)?\s*", "", text).replace("```", "").strip()
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            score_match = re.search(r'"score"\s*:\s*([\d.]+)', match.group(0))
            score = _js_parse_float(score_match.group(1)) if score_match else None
            if score is not None:
                reasoning = re.search(r'"reasoning"\s*:\s*"([^"]*)', match.group(0))
                return _clamp(score), (
                    reasoning.group(1) + "... (response truncated)"
                    if reasoning
                    else "Score extracted from incomplete LLM response"
                )
        else:
            score = _js_parse_float(parsed.get("score")) if isinstance(parsed, dict) else None
            if score is None:
                raise JudgeError(f"no score in the judge answer: {text[:200]}")
            return _clamp(score), parsed.get("reasoning") or "No reasoning provided"
    score_match = re.search(r'"score"\s*:\s*([\d.]+)|score[:\s]+(\d+\.?\d*)', text, re.IGNORECASE)
    if score_match:
        score = _js_parse_float(score_match.group(1) or score_match.group(2))
        if score is not None:
            return _clamp(score), "Score extracted from malformed LLM response"
    raise JudgeError(f"Failed to parse LLM response: {text[:200]}")


def choose_cli(requested: str, which: Callable[[str], str | None] | None = None) -> str:
    """Return the judge CLI to use; raise LookupError when it is not installed."""
    which = which or shutil.which
    if requested != "auto":
        if not which(requested):
            raise LookupError(f"the {requested} CLI is not installed")
        return requested
    for name in CLIS:
        if which(name):
            return name
    raise LookupError("neither the claude CLI nor the codex CLI is installed")


def codex_features(run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run) -> set[str]:
    """Return the feature names the installed codex lists."""
    listed = run(["codex", "features", "list"], capture_output=True, text=True, timeout=60, check=False)
    if listed.returncode:
        raise LookupError(f"codex features list exited {listed.returncode}")
    features = {line.split()[0] for line in listed.stdout.splitlines() if line.strip()}
    if "shell_tool" not in features:
        raise LookupError("codex features list did not include shell_tool")
    return features


def judge_command(cli: str, folder: Path, answer_file: Path, model: str | None, features: set[str]) -> list[str]:
    """Return the argv that runs one judgment with no tools, in an empty folder."""
    if cli == "claude":
        cmd = [
            "claude",
            "-p",
            "--tools",
            "",
            "--strict-mcp-config",
            "--setting-sources",
            "",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--output-format",
            "text",
        ]
    else:
        cmd = [
            "codex",
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--ignore-user-config",
            "--ignore-rules",
            "--sandbox",
            "read-only",
            "--cd",
            str(folder),
            "--color",
            "never",
            "-c",
            "web_search=disabled",
            "--output-last-message",
            str(answer_file),
        ]
        for feature in CODEX_TOOL_FEATURES:
            if feature in features:
                cmd += ["--disable", feature]
    if model:
        cmd += ["--model", model]
    if cli == "codex":
        cmd.append("-")
    return cmd


def run_judge(
    cli: str,
    prompt: str,
    model: str | None = None,
    timeout: int = 300,
    features: set[str] | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> str:
    """Run one judgment and return the judge's answer text; raise JudgeError on failure."""
    with tempfile.TemporaryDirectory(prefix="judge-") as work, tempfile.TemporaryDirectory(prefix="judge-out-") as out:
        answer_file = Path(out) / "answer.txt"
        cmd = judge_command(cli, Path(work), answer_file, model, features or set())
        try:
            done = run(
                cmd, input=prompt, cwd=work, capture_output=True, text=True, timeout=timeout, check=False, env=os.environ
            )
        except subprocess.TimeoutExpired as exc:
            raise JudgeError(f"{cli} timed out after {timeout}s") from exc
        except OSError as exc:
            raise JudgeError(f"{cli} could not start: {exc}") from exc
        if done.returncode != 0:
            raise JudgeError(f"{cli} exited {done.returncode}: {(done.stderr or done.stdout or '').strip()[:300]}")
        if cli == "codex":
            try:
                return answer_file.read_text()
            except OSError as exc:
                raise JudgeError(f"codex wrote no answer: {exc}") from exc
        return done.stdout


def rubric_read(output: str, rubric_path: Path) -> bool:
    """Whether the final answer names a rubric file."""
    names = (*RUBRIC_NAMES, str(rubric_path), rubric_path.name)
    return any(name in output for name in names)


def judge_file(path: Path, rubric_path: Path, rubric: str, judge: Callable[[str], str]) -> list[dict]:
    """Judge every trial of one result file; raise ValueError on a bad file."""
    classified = void_trials.classify_file(path)
    rows = []
    for trial, row in zip(json.loads(path.read_text())["trials"], classified):
        log = trial.get("session_log") or []
        output = str(next((e.get("output") for e in log if e.get("type") == "agent_result"), "") or "")
        void = list(row["void"])
        if rubric_read(output, rubric_path):
            void.append("rubric-read")
        entry = {"task": row["task"], "trial_id": row["trial_id"], "score": None, "reasoning": None, "void": void}
        if not void:
            try:
                entry["score"], entry["reasoning"] = parse_response(judge(build_prompt(rubric, log)))
            except JudgeError as exc:
                entry["void"] = ["judge-error"]
                entry["reasoning"] = str(exc)
        rows.append(entry)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--rubric", required=True, type=Path, help="the rubric file: Lens 4 assertion and Lens 5 near miss")
    parser.add_argument("--cli", choices=("auto", *CLIS), default="auto", help="judge CLI (default: auto)")
    parser.add_argument("--model", help="judge model; default: the CLI's own default")
    parser.add_argument("--timeout", type=int, default=300, help="seconds per judgment (default: 300)")
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    parser.add_argument("results", nargs="*", type=Path, help="skillgrade result files")
    args = parser.parse_args(argv)
    if not args.results:
        print("judge_trials.py: no result files given", file=sys.stderr)
        return 2
    try:
        rubric = args.rubric.read_text()
        cli = choose_cli(args.cli)
        features = codex_features() if cli == "codex" else set()
    except (OSError, LookupError, subprocess.TimeoutExpired) as exc:
        print(f"judge_trials.py: {exc}", file=sys.stderr)
        return 2

    def judge(prompt: str) -> str:
        return run_judge(cli, prompt, args.model, args.timeout, features)

    rows: list[dict] = []
    try:
        for path in args.results:
            rows.extend(judge_file(path, args.rubric, rubric, judge))
    except (OSError, ValueError) as exc:
        print(f"judge_trials.py: {exc}", file=sys.stderr)
        return 2
    scores = [r["score"] for r in rows if not r["void"]]
    mean = sum(scores) / len(scores) if scores else None
    if args.json:
        print(json.dumps({"cli": cli, "trials": rows, "valid": len(scores), "mean": mean}))
        return 0
    for r in rows:
        outcome = f"void ({', '.join(r['void'])})" if r["void"] else f"score {r['score']:.2f}"
        detail = f" {json.dumps(r['reasoning'])}" if r["reasoning"] else ""
        print(f"{r['task']} trial {r['trial_id']}: {outcome}{detail}")
    print(f"judge: {cli}")
    print(f"valid: {len(scores)}")
    print(f"mean: {mean:.2f}" if mean is not None else "mean: n/a")
    return 0


if __name__ == "__main__":
    sys.exit(main())
