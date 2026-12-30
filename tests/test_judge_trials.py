"""Judge probe trials with the local claude or codex CLI instead of an API key.

`grilling-skill-features` Lens 6 probes a planned eval prompt on the unchanged
skill. skillgrade 0.5.0 judges an `llm_rubric` grader only over HTTP with an
API key, so a user without one could not probe. The judge is
`.agents/skills/skill-pipeline-common/scripts/judge_trials.py`: it reads the
skillgrade result file of the probe run and judges each trial with `claude -p`
or `codex exec`. These tests replace the CLI with a fake and check the prompt,
strict JSON score parsing, the void rules, and
the CLI selection.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess  # noqa: S404
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".agents" / "skills" / "skill-pipeline-common" / "scripts" / "judge_trials.py"

_spec = importlib.util.spec_from_file_location("judge_trials", SCRIPT)
assert _spec and _spec.loader
judge_trials = importlib.util.module_from_spec(_spec)
sys.modules["judge_trials"] = judge_trials
_spec.loader.exec_module(judge_trials)

INSTRUCTION = (
    "Read the skill at skills/infrahub-managing-menus/SKILL.md and follow its workflow and rules.\n\n"
    "Task: Create a menu.\n\nSave ONLY the final YAML file to: output.yml\n"
)
DELIVERY = "echo 'UmVhZCB0aGUgc2tpbGw=' | base64 -d > /tmp/.prompt.md"


def _trial(output: str, trial_id: int = 1, exit_code: str = "0") -> dict:
    """One trial in the shape skillgrade 0.5.0 writes, with the probe's placeholder grader."""
    return {
        "trial_id": trial_id,
        "reward": 0,
        "grader_results": [{"grader_type": "deterministic", "score": 0, "details": "probe placeholder"}],
        "session_log": [
            {"type": "agent_start", "timestamp": "t0", "instruction": INSTRUCTION},
            {"type": "command", "timestamp": "t1", "command": DELIVERY, "stdout": "", "stderr": "", "exitCode": "0"},
            {
                "type": "command",
                "timestamp": "t2",
                "command": 'claude -p "$(cat /tmp/.prompt.md)"',
                "stdout": output,
                "stderr": "warn",
                "exitCode": exit_code,
            },
            {"type": "agent_result", "timestamp": "t3", "output": output},
            {
                "type": "grader",
                "timestamp": "t4",
                "grader_result": {"grader_type": "deterministic", "score": 0, "details": "probe placeholder"},
            },
            {"type": "reward", "timestamp": "t5", "value": "0"},
        ],
    }


def _result_file(tmp_path: Path, trials: list[dict]) -> Path:
    path = tmp_path / "probe-task_2026-12-30T00-00-00-000Z.json"
    path.write_text(json.dumps({"task": "probe-task", "trials": trials, "skills_used": []}))
    return path


# --- prompt ---------------------------------------------------------------


def test_prompt_holds_rubric_instruction_commands_and_answer() -> None:
    prompt = judge_trials.build_prompt("RUBRIC TEXT", _trial("the final answer")["session_log"])
    assert "## Rubric\nRUBRIC TEXT" in prompt
    assert f"## Task Instruction\n{INSTRUCTION}" in prompt
    assert '$ claude -p "$(cat /tmp/.prompt.md)"\nthe final answer\nSTDERR: warn\n[exit code: 0]' in prompt
    assert "## Agent Output\nthe final answer" in prompt
    assert prompt.endswith('Respond with ONLY a JSON object: {"score": <number>, "reasoning": "<brief explanation>"}')


def test_prompt_leaves_out_prompt_delivery_and_placeholder_grader() -> None:
    prompt = judge_trials.build_prompt("R", _trial("answer")["session_log"])
    assert "base64" not in prompt
    assert "probe placeholder" not in prompt
    assert "Prior Grader Results" not in prompt


# --- parsing --------------------------------------------------------------

PARSED = [
    pytest.param('```json\n{"score": 1, "reasoning": "fine"}\n```', 1.0, "fine", id="fenced"),
    pytest.param('```\n{"score": 0}\n```', 0.0, "No reasoning provided", id="bare-fence"),
    pytest.param('{"score": 0.8, "reasoning": "ok"}', 0.8, "ok", id="plain-json"),
    pytest.param('{"score": 1}', 1.0, "No reasoning provided", id="one"),
    pytest.param('{"score": 0}', 0.0, "No reasoning provided", id="genuine-zero"),
]


@pytest.mark.parametrize(("text", "score", "reasoning"), PARSED)
def test_parse_response_accepts_valid_scores(text: str, score: float, reasoning: str) -> None:
    assert judge_trials.parse_response(text) == (score, reasoning)


UNPARSED = [
    'Intro\n```json\n{"score": 1}\n```',
    '```json\n{"score": 1}\n```\nEnd',
    '```\n```json\n{"score": 1}\n```\n```',
    '```json\n{"score": 2}\n```',
    pytest.param('{"score": 0.4, "reasoning": "cut" off}', id="truncated"),
    pytest.param('Here you go: {"score": "0.5", "reasoning": "half"} done', id="string-score"),
    pytest.param('{"score": 1.7, "reasoning": "x"}', id="clamped-high"),
    pytest.param('{"score": -2, "reasoning": "x"}', id="clamped-low"),
    pytest.param('{"score": 0.4, "reasoning": "cut off', id="no-close"),
    pytest.param("Score: 0.6", id="plain-text"),
    "I cannot give a score: 5 of the sections are missing.",
    "Score: 8/10",
    '{"score": 80}',
    '{"score": true}',
    '{"score": "0.5"}',
    '{"score": NaN}',
    '{"score": 1} {"score": 0}',
    '{"score": 1, "score": 0}',
    pytest.param("I cannot judge this.", id="no-score"),
    pytest.param('{"reasoning": "forgot the score"}', id="json-without-score"),
    pytest.param('{"score": "high", "reasoning": "x"}', id="non-numeric-score"),
    pytest.param('{"score": null}', id="null-score"),
    pytest.param("", id="empty"),
]


@pytest.mark.parametrize("text", UNPARSED)
def test_parse_response_rejects_invalid_scores(text: str) -> None:
    with pytest.raises(judge_trials.JudgeError):
        judge_trials.parse_response(text)


def test_invalid_answer_preview_is_bounded() -> None:
    with pytest.raises(judge_trials.JudgeError) as error:
        judge_trials.parse_response("refusal " + "x" * 300 + "end")
    assert "refusal" in str(error.value)
    assert "end" not in str(error.value)
    assert len(str(error.value)) < 250


# --- CLI selection and command line ---------------------------------------


def _which(*installed: str):
    return lambda name: f"/usr/bin/{name}" if name in installed else None


@pytest.mark.parametrize(
    ("requested", "installed", "expected"),
    [
        pytest.param("auto", ("claude", "codex"), "claude", id="both-prefers-claude"),
        pytest.param("auto", ("codex",), "codex", id="codex-only"),
        pytest.param("auto", ("claude",), "claude", id="claude-only"),
        pytest.param("codex", ("claude", "codex"), "codex", id="explicit-codex"),
    ],
)
def test_choose_cli(requested: str, installed: tuple[str, ...], expected: str) -> None:
    assert judge_trials.choose_cli(requested, which=_which(*installed)) == expected


@pytest.mark.parametrize(("requested", "installed"), [("auto", ()), ("codex", ("claude",))])
def test_choose_cli_fails_without_the_cli(requested: str, installed: tuple[str, ...]) -> None:
    with pytest.raises(LookupError):
        judge_trials.choose_cli(requested, which=_which(*installed))


def test_claude_command_has_no_tools_and_no_mcp(tmp_path: Path) -> None:
    cmd = judge_trials.judge_command("claude", tmp_path, tmp_path / "a.txt", "sonnet", set())
    assert cmd[:2] == ["claude", "-p"]
    assert cmd[cmd.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--setting-sources") + 1] == ""
    assert cmd[-2:] == ["--model", "sonnet"]


def test_codex_command_disables_only_listed_tool_features(tmp_path: Path) -> None:
    cmd = judge_trials.judge_command("codex", tmp_path, tmp_path / "a.txt", None, {"shell_tool", "apps", "unrelated"})
    disabled = {cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--disable"}
    assert disabled == {"shell_tool", "apps"}
    assert cmd[cmd.index("--sandbox") + 1] == "read-only"
    assert cmd[cmd.index("--cd") + 1] == str(tmp_path)
    assert "--ignore-user-config" in cmd
    assert "--model" not in cmd
    assert cmd[-1] == "-"


def test_run_judge_runs_in_an_empty_folder_with_the_prompt_on_stdin() -> None:
    seen = {}

    def fake(cmd, **kwargs):
        seen.update(kwargs, files=list(Path(kwargs["cwd"]).iterdir()))
        return subprocess.CompletedProcess(cmd, 0, stdout='{"score": 1}', stderr="")

    assert judge_trials.run_judge("claude", "PROMPT", run=fake) == '{"score": 1}'
    assert seen["input"] == "PROMPT"
    assert seen["files"] == []


def test_run_judge_reads_the_codex_answer_file() -> None:
    def fake(cmd, **kwargs):
        Path(cmd[cmd.index("--output-last-message") + 1]).write_text('{"score": 0.3}')
        return subprocess.CompletedProcess(cmd, 0, stdout="progress noise", stderr="")

    assert judge_trials.run_judge("codex", "P", run=fake) == '{"score": 0.3}'


def test_run_judge_raises_on_exit_code_and_timeout() -> None:
    def failing(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="not signed in")

    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    with pytest.raises(judge_trials.JudgeError, match="not signed in"):
        judge_trials.run_judge("claude", "P", run=failing)
    with pytest.raises(judge_trials.JudgeError, match="timed out"):
        judge_trials.run_judge("claude", "P", timeout=5, run=slow)


# --- judging a result file ------------------------------------------------


def _judge_with(answers: dict[str, str | Exception]):
    """A fake judge that answers by a marker in the trial's final answer."""

    def judge(prompt: str) -> str:
        for marker, answer in answers.items():
            if marker in prompt.split("## Agent Output", 1)[1]:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise AssertionError("judge called for an unexpected trial")

    return judge


def test_judge_file_scores_voids_and_skips(tmp_path: Path) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("R")
    path = _result_file(
        tmp_path,
        [
            _trial("answer-good", 1),
            _trial("answer-error", 2),
            _trial("answer-garbled", 3),
            _trial("I looked at graders/managing-menus/lib.py", 4),
            _trial("I followed prompts/quality.md", 5),
            _trial("answer-failed", 6, exit_code="1"),
        ],
    )
    judge = _judge_with(
        {
            "answer-good": '{"score": 0.5, "reasoning": "half"}',
            "answer-error": judge_trials.JudgeError("claude exited 1"),
            "answer-garbled": "no idea",
        }
    )
    rows = judge_trials.judge_file(path, rubric, "R", judge)
    assert [(r["trial_id"], r["score"], r["void"]) for r in rows] == [
        (1, 0.5, []),
        (2, None, ["judge-error"]),
        (3, None, ["judge-error"]),
        (4, None, ["grader-read"]),
        (5, None, ["rubric-read"]),
        (6, None, ["no-answer"]),
    ]


def test_judge_file_voids_a_trial_that_names_the_rubric_file(tmp_path: Path) -> None:
    rubric = tmp_path / "probe-rubric.md"
    path = _result_file(tmp_path, [_trial("I read probe-rubric.md first")])
    rows = judge_trials.judge_file(path, rubric, "R", _judge_with({}))
    assert rows[0]["void"] == ["rubric-read"]


def test_main_prints_mean_of_valid_trials_only(tmp_path: Path, monkeypatch, capsys) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("R")
    path = _result_file(tmp_path, [_trial("answer-a", 1), _trial("answer-b", 2), _trial("answer-c", 3)])
    monkeypatch.setattr(judge_trials, "choose_cli", lambda requested: "claude")
    answers = {
        "answer-a": '{"score": 1, "reasoning": "a"}',
        "answer-b": '{"score": 0, "reasoning": "b"}',
        "answer-c": judge_trials.JudgeError("boom"),
    }
    monkeypatch.setattr(judge_trials, "run_judge", lambda cli, prompt, *a: _judge_with(answers)(prompt))
    assert judge_trials.main(["--json", "--rubric", str(rubric), str(path)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert (payload["cli"], payload["valid"], payload["mean"]) == ("claude", 2, 0.5)


def test_main_reports_no_mean_without_a_valid_trial(tmp_path: Path, monkeypatch, capsys) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("R")
    path = _result_file(tmp_path, [_trial("answer-a")])
    monkeypatch.setattr(judge_trials, "choose_cli", lambda requested: "claude")
    monkeypatch.setattr(judge_trials, "run_judge", lambda *a: "garbage")
    assert judge_trials.main(["--rubric", str(rubric), str(path)]) == 0
    out = capsys.readouterr().out
    assert "trial 1: void (judge-error)" in out
    assert out.endswith("valid: 0\nmean: n/a\n")


@pytest.mark.parametrize(
    "args",
    [
        pytest.param([], id="no-results"),
        pytest.param(["missing.json"], id="missing-file"),
        pytest.param(["bad.json"], id="not-a-result"),
    ],
)
def test_main_exits_2_on_bad_input(tmp_path: Path, monkeypatch, args: list[str]) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("R")
    (tmp_path / "bad.json").write_text("{}")
    monkeypatch.setattr(judge_trials, "choose_cli", lambda requested: "claude")
    assert judge_trials.main(["--rubric", str(rubric), *(str(tmp_path / a) for a in args)]) == 2


def test_main_exits_2_without_a_judge_cli(tmp_path: Path, monkeypatch) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("R")
    monkeypatch.setattr(judge_trials.shutil, "which", lambda name: None)
    assert judge_trials.main(["--rubric", str(rubric), str(_result_file(tmp_path, [_trial("a")]))]) == 2


@pytest.mark.parametrize(("status", "output"), [(1, "shell_tool stable true"), (0, "apps stable true"), (0, "")])
def test_main_stops_without_verified_shell_feature(tmp_path: Path, monkeypatch, capsys, status: int, output: str) -> None:
    rubric = tmp_path / "rubric.md"
    rubric.write_text("R")
    results = _result_file(tmp_path, [_trial("a")])
    monkeypatch.setattr(judge_trials.shutil, "which", lambda name: name)

    def fake(cmd, **kwargs):
        assert cmd == ["codex", "features", "list"]
        return subprocess.CompletedProcess(cmd, status, stdout=output, stderr="")

    monkeypatch.setattr(judge_trials, "run_judge", lambda *args: pytest.fail("judge started"))
    monkeypatch.setattr(judge_trials, "codex_features", lambda discover=judge_trials.codex_features: discover(fake))
    assert judge_trials.main(["--rubric", str(rubric), "--cli", "codex", str(results)]) == 2
    assert "codex features list" in capsys.readouterr().err
