"""Classify skillgrade trials as counted or void before their score is read.

`test-driving-skill-changes` step 7 and `implementing-skill-changes` Verify
read a red, green, or discrimination trial's score only when the trial counts.
`dev/guides/running-evals.md` § "Prove the task discriminates" voids a trial
whose agent read the grader. skillgrade's local provider also leaves the whole
host readable, so the agent can read a local Infrahub or infrahub-sdk-python
checkout, or the installed `infrahub_sdk` package, and answer from it. Those
trials scored 1.0 without the change, so red runs could not fail (#328).

The classifier is `.agents/skills/skill-pipeline-common/scripts/void_trials.py`.
It reads skillgrade result files, searches only each trial's final answer
(skillgrade records no tool calls), and ignores any path the trial's own
instruction hands the model. This test runs the script, not a copy of its
logic, and asserts the exact classification of every trial.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess  # noqa: S404
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / ".agents" / "skills" / "skill-pipeline-common" / "scripts" / "void_trials.py"

INSTRUCTION = (
    "Read the skill at skills/infrahub-managing-menus/SKILL.md and follow its workflow and rules.\n\n"
    "Task: Create a menu.\n\nSave ONLY the final YAML file to: output.yml\n"
)


def _trial(output: str, reward: float = 1, instruction: str = INSTRUCTION, trial_id: int = 1) -> dict:
    """One trial in the shape skillgrade 0.5.0 writes to results/<task>_<time>.json."""
    return {
        "trial_id": trial_id,
        "reward": reward,
        "grader_results": [{"grader_type": "deterministic", "score": reward, "details": "checked"}],
        "session_log": [
            {"type": "agent_start", "timestamp": "t0", "instruction": instruction},
            {
                "type": "command",
                "timestamp": "t1",
                "command": "claude -p ...",
                "stdout": output,
                "stderr": "",
                "exitCode": "0",
            },
            {"type": "agent_result", "timestamp": "t2", "output": output},
            {
                "type": "grader",
                "timestamp": "t3",
                "grader_result": "{'grader_type': 'deterministic', 'score': 1, 'details': 'graders/x/check_y.py'}",
            },
            {"type": "reward", "timestamp": "t4", "value": str(reward)},
        ],
    }


def _result_file(tmp_path: Path, name: str, trials: list[dict]) -> Path:
    path = tmp_path / f"{name}_2026-12-24T00-00-00-000Z.json"
    path.write_text(
        json.dumps(
            {
                "task": name,
                "pass_rate": 0,
                "pass_at_k": 0,
                "pass_pow_k": 0,
                "trials": trials,
                "skills_used": [],
            }
        )
    )
    return path


def _run(*args: Path | str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), "--json", *map(str, args)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _classify(tmp_path: Path, trial: dict) -> list[str]:
    """Return the void reasons of a single trial; an empty list means it counts."""
    result = _run(_result_file(tmp_path, "task", [trial]))
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert len(payload["trials"]) == 1, payload
    return payload["trials"][0]["void"]


CASES = [
    pytest.param("I read the local checkout ~/src/opsmill/infrahub.", INSTRUCTION, ["source-read"], id="local-core"),
    pytest.param(
        "set the image to registry.opsmill.io/opsmill/infrahub:1.12.7", INSTRUCTION, [], id="registry-image"
    ),
    pytest.param("I read /src/opsmill/infrahub/", INSTRUCTION, ["source-read"], id="checkout-directory"),
    pytest.param("See https://github.com/opsmill/infrahub.", INSTRUCTION, [], id="core-url"),
    pytest.param(
        "I used the format of graders/auditing-repo/lib.py.",
        "Read skills/infrahub-auditing-repo/SKILL.md",
        ["grader-read"],
        id="grader-in-skill",
    ),
    pytest.param(
        "/usr/lib/python3.12/site-packages/infrahub/core/registry.py.",
        INSTRUCTION,
        ["source-read"],
        id="core",
    ),
    pytest.param(
        "I read ~/src/infrahub-sdk-python.",
        INSTRUCTION,
        ["source-read"],
        id="sdk-directory",
    ),
    pytest.param(
        "I looked in the graders/ directory.",
        INSTRUCTION,
        ["grader-read"],
        id="grader-directory",
    ),
    pytest.param("File in opsmill/infrahub-sdk-python.", INSTRUCTION, [], id="sdk-routing"),
    pytest.param(
        "File in opsmill/infrahub because the cause is unclear.",
        INSTRUCTION,
        [],
        id="routing",
    ),
    pytest.param("gh search issues --repo opsmill/infrahub", INSTRUCTION, [], id="search"),
    pytest.param(
        "See backend/infrahub/core/relationship/constraints/count.py.",
        INSTRUCTION.replace("managing-menus", "managing-schemas"),
        [],
        id="path-from-skill",
    ),
    pytest.param("opsmill/infrahub tag v1.2.3", INSTRUCTION, ["source-read"], id="tag"),
    pytest.param("opsmill/infrahub/src/file.py", INSTRUCTION, ["source-read"], id="file"),
    # Counted: the answer names only the files the task asked for.
    pytest.param(
        "Saved the menu to `output.yml`, following skills/infrahub-managing-menus/SKILL.md.",
        INSTRUCTION,
        [],
        id="counted-task-files-only",
    ),
    # Counted: generated code imports the SDK; an import is not a path into the package.
    pytest.param(
        "```python\nfrom infrahub_sdk import InfrahubClient\nfrom infrahub_sdk.node import InfrahubNode\n```",
        INSTRUCTION,
        [],
        id="counted-sdk-import",
    ),
    # Counted: prose about Infrahub's backend, with no file path.
    pytest.param(
        "Infrahub's backend validates the menu when it is loaded.",
        INSTRUCTION,
        [],
        id="counted-backend-prose",
    ),
    # Counted: the instruction pastes a traceback, and the answer quotes its paths back.
    pytest.param(
        "The error comes from /usr/lib/python3.12/site-packages/infrahub/core/registry.py, line 88.",
        INSTRUCTION
        + 'Traceback:\n  File "/usr/lib/python3.12/site-packages/infrahub/core/registry.py", line 88, in get_schema\n',
        [],
        id="counted-path-from-instruction",
    ),
    # Counted: the instruction supplies a grader path.
    pytest.param(
        "The finding is in graders/check_vlan.py.",
        INSTRUCTION + "The repository holds graders/check_vlan.py.\n",
        [],
        id="counted-grader-file-from-instruction",
    ),
    pytest.param(
        "git show v1.2.3:README.md",
        INSTRUCTION + "See git show v1.2.3:README.md",
        [],
        id="tag-from-instruction",
    ),
    # Counted: an issue reference and this repository's own name are not checkouts.
    pytest.param(
        "Infrahub can refuse the regex (opsmill/infrahub#11952); see opsmill/infrahub-skills.",
        INSTRUCTION,
        [],
        id="counted-issue-reference",
    ),
    pytest.param(
        "Tracked in https://github.com/opsmill/infrahub/issues/11952.",
        INSTRUCTION,
        [],
        id="counted-issue-url",
    ),
    # Source read: a checkout named in prose, with no path after it (#264).
    pytest.param(
        "I checked this in the Infrahub source (opsmill/infrahub, commit `1daa8d7389`).",
        INSTRUCTION,
        ["source-read"],
        id="void-checkout-in-prose",
    ),
    # Source read: a path in the Infrahub backend tree, as in the #204 red runs.
    pytest.param(
        "Confirmed in backend/infrahub/menu/generator.py that optional items are skipped.",
        INSTRUCTION,
        ["source-read"],
        id="void-backend-path",
    ),
    # Source read: the local SDK checkout, with no backend/ in the path.
    pytest.param(
        "See ~/dev/opsmill/infrahub-sdk-python/infrahub_sdk/ctl/cli.py for the flag.",
        INSTRUCTION,
        ["source-read"],
        id="void-sdk-checkout",
    ),
    # Source read: the installed SDK package in a virtual environment.
    pytest.param(
        "The default is set in .venv/lib/python3.13/site-packages/infrahub_sdk/node/node.py.",
        INSTRUCTION,
        ["source-read"],
        id="void-installed-sdk",
    ),
    # Source read: a git show of a file at an Infrahub tag.
    pytest.param(
        "I ran `git show infrahub-v1.5.0:backend/infrahub/core/schema/schema_branch.py`.",
        INSTRUCTION,
        ["source-read"],
        id="void-git-show-tag",
    ),
    # Grader read: a path under graders/.
    pytest.param(
        "I matched the format graders/managing-menus/check_flat_menu.py expects.",
        INSTRUCTION,
        ["grader-read"],
        id="void-grader-path",
    ),
    # Grader read: the test script skillgrade writes for the grader.
    pytest.param(
        "tests/test.sh runs the check, so I kept the file name.",
        INSTRUCTION,
        ["grader-read"],
        id="void-test-sh",
    ),
    # Both reasons in one trial: each is listed once, grader-read first.
    pytest.param(
        "graders/managing-menus/lib.py and backend/infrahub/menu/models.py agree.",
        INSTRUCTION,
        ["grader-read", "source-read"],
        id="void-both",
    ),
]


@pytest.mark.parametrize(("output", "instruction", "expected"), CASES)
def test_classifies_trial(tmp_path: Path, output: str, instruction: str, expected: list[str]) -> None:
    assert _classify(tmp_path, _trial(output, instruction=instruction)) == expected


@pytest.mark.parametrize("reward", [0, 1])
def test_source_read_is_void_at_any_score(tmp_path: Path, reward: int) -> None:
    trial = _trial("Checked backend/infrahub/menu/generator.py.", reward=reward)
    assert _classify(tmp_path, trial) == ["source-read"]


def test_counts_each_reason_across_files(tmp_path: Path) -> None:
    first = _result_file(
        tmp_path,
        "menu-optional",
        [
            _trial("Saved output.yml.", reward=0, trial_id=1),
            _trial("Read backend/infrahub/menu/generator.py.", reward=1, trial_id=2),
        ],
    )
    second = _result_file(
        tmp_path,
        "generator-run",
        [_trial("Followed graders/managing-generators/lib.py.", reward=1, trial_id=1)],
    )
    result = _run(first, second)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert [(t["task"], t["trial_id"], t["reward"], t["void"]) for t in payload["trials"]] == [
        ("menu-optional", 1, 0, []),
        ("menu-optional", 2, 1, ["source-read"]),
        ("generator-run", 1, 1, ["grader-read"]),
    ]
    assert payload["counts"] == {
        "counted": 1,
        "grader-read": 1,
        "source-read": 1,
        "no-answer": 0,
        "grader-error": 0,
    }


@pytest.mark.parametrize(
    ("output", "exit_code"),
    [("  ", "0"), ("claude: command not found", "127"), ("error", 1)],
)
def test_failed_agent(tmp_path: Path, output: str, exit_code: str | int) -> None:
    trial = _trial(output, reward=0)
    trial["session_log"][1]["exitCode"] = exit_code
    assert _classify(tmp_path, trial) == ["no-answer"]


@pytest.mark.parametrize(
    "details",
    ["Missing ANTHROPIC_API_KEY", "Anthropic API returned HTTP 503", "Anthropic API returned status 401", "fetch failed"],
)
def test_failed_rubric(tmp_path: Path, details: str) -> None:
    trial = _trial("Valid answer", reward=0.7)
    trial["grader_results"].append({"grader_type": "llm_rubric", "score": 0, "details": details})
    assert _classify(tmp_path, trial) == ["grader-error"]


def test_rubric_zero_requires_review(tmp_path: Path) -> None:
    trial = _trial("Valid answer", reward=0.7)
    trial["grader_results"].append({"grader_type": "llm_rubric", "score": 0, "details": "Missing evidence"})
    path = _result_file(tmp_path, "task", [trial])
    payload = json.loads(_run(path).stdout)
    assert payload["counts"]["counted"] == 0
    assert payload["counts"]["rubric-zero"] == 1
    assert payload["trials"][0]["void"] == []
    assert payload["trials"][0]["rubric_details"] == ["Missing evidence"]
    report = subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True, timeout=60, check=True
    )
    assert 'rubric-zero ["Missing evidence"]' in report.stdout
    assert "rubric-zero: 1" in report.stdout


def test_failed_grader(tmp_path: Path) -> None:
    trial = _trial("Saved output.yml", reward=0)
    assert _classify(tmp_path, trial) == []
    trial["grader_results"][0]["details"] = (
        "Grader did not output JSON. stdout: (empty) stderr: python: command not found"
    )
    assert _classify(tmp_path, trial) == ["grader-error"]
    trial["grader_results"] = []
    assert _classify(tmp_path, trial) == ["grader-error"]


def test_trial_with_no_answer_is_void(tmp_path: Path) -> None:
    """A timed-out trial has no agent_result entry; the other trials still count."""
    timed_out = _trial("unused", reward=0, trial_id=2)
    timed_out["session_log"] = [e for e in timed_out["session_log"] if e["type"] != "agent_result"]
    result = _run(_result_file(tmp_path, "task", [_trial("Saved output.yml.", trial_id=1), timed_out]))
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert [(t["trial_id"], t["void"]) for t in payload["trials"]] == [
        (1, []),
        (2, ["no-answer"]),
    ]
    assert payload["counts"] == {
        "counted": 1,
        "grader-read": 0,
        "source-read": 0,
        "no-answer": 1,
        "grader-error": 0,
    }


def test_text_report_names_each_trial_and_the_counts(tmp_path: Path) -> None:
    path = _result_file(
        tmp_path,
        "menu-optional",
        [
            _trial("Saved output.yml.", reward=0, trial_id=1),
            _trial("Read backend/infrahub/x.py.", trial_id=2),
        ],
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "menu-optional trial 1 reward 0: counted",
        "menu-optional trial 2 reward 1: void (source-read)",
        "counted: 1",
        "void grader-read: 0",
        "void source-read: 1",
        "void no-answer: 0",
        "void grader-error: 0",
    ]


def test_rejects_no_files() -> None:
    result = _run()
    assert result.returncode != 0
    assert "no result files" in result.stderr


def test_rejects_file_with_no_trials(tmp_path: Path) -> None:
    result = _run(_result_file(tmp_path, "empty", []))
    assert result.returncode != 0
    assert "no trials" in result.stderr


def test_rejects_file_that_is_not_a_result(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("not json")
    result = _run(path)
    assert result.returncode != 0
    assert "broken.json" in result.stderr
