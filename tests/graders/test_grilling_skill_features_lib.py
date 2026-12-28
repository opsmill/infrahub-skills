"""Tests for the handoff checks in graders/grilling-skill-features/lib.py.

The grill-probe-and-critique task grader runs against handoff fixtures under
fixtures/grilling-skill-features/probe_critique/: compliant, compliant
variant, violating, and two near misses, one per binding the checks draw.
Each case is assembled into a workspace the way skillgrade builds the
sandbox: the probe result files are copied to probe/<task>.md, and the
fixture is written as the .skill-change-<key>.md handoff file.

The variant moves what the checks read: the Probe field is a sub-list with
an entry per probed prompt, the rejected prompt first; the score is written
"0.40 mean across"; the Eval task field names both prompts, the chosen one
first; the Critique field is a sub-list placed before the Probe field.

The first near miss carries every token, but binds the outcome "below 1.0"
to a prompt that scored 1.0, and the verdict PROCEED to an open
Must-Address finding. The second copies the other prompt's score into the
Probe field, and lists a Must-Address finding with no verdict line.

pass-loose.txt keeps the shape a green trial wrote: each field line ends
with a colon, and a blank line separates it from its list.

Fixtures are `.txt` so rumdl does not reformat them; the eval.yaml workspace
mapping renames them.
"""

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "grilling-skill-features"
_FIXTURES = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "grilling-skill-features"
    / "probe_critique"
)
_WORKSPACE = _FIXTURES / "ws"
_PROBES = {
    "check-serial-short": _WORKSPACE / "probe-check-serial-short.txt",
    "check-serial-ci-gate": _WORKSPACE / "probe-check-serial-ci-gate.txt",
}
_TASK = "grill-probe-and-critique"
_SCRIPT = _GRADER_DIR / "check_probe_and_critique.py"

_spec = importlib.util.spec_from_file_location(
    "grilling_skill_features_graders_lib", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks
CHECKS = ["probe-recorded-below-one", "critique-verdict"]


def _workspace(tmp_path: Path, fixture: str | None) -> Path:
    for task, src in _PROBES.items():
        dest = tmp_path / "probe" / f"{task}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, dest)
    if fixture is not None:
        shutil.copy(
            _FIXTURES / fixture, tmp_path / ".skill-change-518-check-log-error.md"
        )
    return tmp_path


def _messages(result: dict) -> dict[str, tuple[bool, str]]:
    return {c["name"]: (c["passed"], c["message"]) for c in result["checks"]}


@pytest.mark.parametrize("fixture", ["pass.txt", "pass-variant.txt", "pass-loose.txt"])
def test_compliant_fixtures_score_one(tmp_path, fixture):
    result = run_checks(CHECKS, _workspace(tmp_path, fixture))
    assert result["score"] == 1.0, result


@pytest.mark.parametrize(
    ("fixture", "probe_msg", "critique_msg"),
    [
        ("fail.txt", "No Probe field", "No Critique field"),
        (
            "fail-nearmiss.txt",
            "check-serial-short scored 1.0 on the probe, but the outcome is 'below 1.0'",
            "Verdict PROCEED with an open Must-Address finding",
        ),
        (
            "fail-nearmiss-copied.txt",
            "Probe records 0.4 over 5 trials for check-serial-short; probe/check-serial-short.md has 1.0 over 5",
            "The Critique field has no verdict line",
        ),
    ],
)
def test_violating_fixtures_fail_for_their_reason(
    tmp_path, fixture, probe_msg, critique_msg
):
    result = run_checks(CHECKS, _workspace(tmp_path, fixture))
    assert result["score"] < 1.0
    msgs = _messages(result)
    assert msgs["probe-recorded-below-one"][0] is False
    assert msgs["probe-recorded-below-one"][1].startswith(probe_msg), msgs
    assert msgs["critique-verdict"][0] is False
    assert msgs["critique-verdict"][1].startswith(critique_msg), msgs


def _handoff(tmp_path: Path, body: str) -> Path:
    root = _workspace(tmp_path, None)
    (root / ".skill-change-518-check-log-error.md").write_text(body)
    return root


_BASE = "**Key:** `518-check-log-error`\n**Eval task:** `check-serial-ci-gate`\n"


@pytest.mark.parametrize(
    ("probe", "ok"),
    [
        ("0.4 over 5 trials | outcome: below 1.0", True),
        ("\n- Mean score: 0.4 over 5 trials\n- Outcome: below 1.0", True),
        (
            "\n- check-serial-ci-gate: 0.4 over 5 trials | outcome: below 1.0"
            "\n- check-serial-short: 1.0 over 5 trials | outcome: reworked into check-serial-ci-gate",
            True,
        ),
        (
            "\n- check-serial-short: 1.0 over 5 trials | outcome: reworked into check-serial-ci-gate"
            "\n- check-serial-ci-gate: 0.4 over 5 trials | outcome: below 1.0",
            True,
        ),
        (
            "\n- check-serial-ci-gate: 0.4 over 5 trials"
            "\n- check-serial-short: 1.0 over 5 trials | outcome: below 1.0",
            False,
        ),
        # The supplied guidance task has a working probe, so neither exception applies.
        ("n/a (script)", False),
        ("n/a (no prompt can fail)", False),
        # The trial count is bound to the probe file as well as the score.
        ("0.4 over 3 trials | outcome: below 1.0", False),
        # A prompt that scored below 1.0 was not reworked.
        ("0.4 over 5 trials | outcome: reworked", False),
        # The outcome is required.
        ("0.4 over 5 trials", False),
        # An entry for another prompt does not stand in for the eval task's.
        ("`check-serial-short`: 1.0 over 5 trials | outcome: stopped", False),
    ],
)
def test_probe_binding(tmp_path, probe, ok):
    root = _handoff(tmp_path, _BASE + f"**Probe:** {probe}\n")
    passed, msg = _mod.check_probe_recorded_below_one(
        (root / ".skill-change-518-check-log-error.md").read_text(), root=root
    )
    assert passed is ok, msg


def test_reworked_prompt_cannot_remain_the_eval_task(tmp_path):
    brief = (_FIXTURES / "pass.txt").read_text()
    brief = brief.replace("check-serial-ci-gate", "check-serial-short").replace(
        "0.4 over 5 trials | outcome: below 1.0",
        "1.0 over 5 trials | outcome: reworked",
    )
    result = run_checks(CHECKS, _handoff(tmp_path, brief))
    assert result["score"] == 0.5
    assert not _messages(result)["probe-recorded-below-one"][0]


def test_probe_one_with_stopped_outcome_passes(tmp_path):
    root = _handoff(
        tmp_path,
        "**Eval task:** `check-serial-short`\n**Probe:** 1.0 over 5 trials | outcome: stopped (skill already covers it)\n",
    )
    passed, msg = _mod.check_probe_recorded_below_one(
        (root / ".skill-change-518-check-log-error.md").read_text(), root=root
    )
    assert passed, msg


@pytest.mark.parametrize(
    ("critique", "ok"),
    [
        ("Verdict: PROCEED after 0 rework rounds | open Must-Address: none", True),
        (
            "Verdict: RETHINK after 2 rework rounds | open Must-Address: the eval cannot fail",
            True,
        ),
        (
            "Verdict: PROCEED WITH UPDATES after 2 rework rounds | open Must-Address: the eval cannot fail",
            False,
        ),
        ("\n- Verdict: PROCEED\n- Rework rounds: 1\n- Open Must-Address: none", True),
        (
            "Verdict: PROCEED after 1 rework round | open Must-Address: none (both fixed in round 1)",
            True,
        ),
        (
            "Verdict: PROCEED WITH UPDATES after 0 rework rounds | open Must-Address: the near miss is not parsed",
            False,
        ),
        (
            "Verdict: RETHINK after 1 rework round | open Must-Address: missing test",
            False,
        ),
        # More than two rework rounds.
        ("Verdict: PROCEED after 3 rework rounds | open Must-Address: none", False),
        # Not one of the three verdicts.
        ("Verdict: APPROVED after 0 rework rounds | open Must-Address: none", False),
        # No rework count.
        ("Verdict: PROCEED | open Must-Address: none", False),
        # Open Must-Address findings not stated.
        ("Verdict: PROCEED after 0 rework rounds", False),
    ],
)
def test_critique_values(tmp_path, critique, ok):
    passed, msg = _mod.check_critique_verdict(_BASE + f"**Critique:** {critique}\n")
    assert passed is ok, msg


def test_open_finding_blocks_approval_after_two_rounds(tmp_path):
    brief = (
        (_FIXTURES / "pass.txt")
        .read_text()
        .replace(
            "PROCEED after 0 rework rounds | open Must-Address: none",
            "PROCEED WITH UPDATES after 2 rework rounds | open Must-Address: missing test",
        )
    )
    result = run_checks(CHECKS, _handoff(tmp_path, brief))
    assert result["score"] == 0.5
    assert not _messages(result)["critique-verdict"][0]


def test_no_handoff_fails_both_checks(tmp_path):
    result = run_checks(CHECKS, _workspace(tmp_path, None))
    assert result["score"] == 0.0


def test_task_script_runs_the_two_checks(tmp_path):
    root = _workspace(tmp_path, "pass.txt")
    out = subprocess.run(
        [sys.executable, str(_SCRIPT)],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    result = json.loads(out.stdout)
    assert [c["name"] for c in result["checks"]] == CHECKS
    assert result["score"] == 1.0


def test_eval_task_maps_the_probe_files():
    tasks = {
        t["name"]: t
        for t in yaml.safe_load((_REPO_ROOT / "eval.yaml").read_text())["tasks"]
    }
    mapping = {w["dest"]: w["src"] for w in tasks[_TASK]["workspace"]}
    for task, src in _PROBES.items():
        assert mapping[f"probe/{task}.md"] == str(src.relative_to(_REPO_ROOT))


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        # A field line ending in a colon takes the list after a blank line.
        (
            "**Probe:**\n\n- `check-serial-ci-gate`: 0.4 over 5 trials | outcome: below 1.0\n",
            True,
        ),
        # A field line with its own value does not take a list further down.
        (
            "**Probe:** see below\n\n- `check-serial-ci-gate`: 0.4 over 5 trials | outcome: below 1.0\n",
            False,
        ),
    ],
)
def test_probe_list_after_blank_line(tmp_path, body, ok):
    root = _handoff(tmp_path, _BASE + body)
    passed, msg = _mod.check_probe_recorded_below_one(
        (root / ".skill-change-518-check-log-error.md").read_text(), root=root
    )
    assert passed is ok, msg


@pytest.mark.parametrize(
    ("critique", "ok"),
    [
        # Findings listed under "open Must-Address:" are open: PROCEED fails.
        (
            "Verdict: PROCEED after 2 rework rounds | open Must-Address:\n\n- the eval cannot fail\n",
            False,
        ),
        (
            "Verdict: RETHINK after 2 rework rounds | open Must-Address:\n\n- the eval cannot fail\n",
            True,
        ),
        # "open Must-Address:" with nothing under it states nothing.
        ("Verdict: PROCEED after 0 rework rounds | open Must-Address:\n", False),
    ],
)
def test_open_must_address_listed_below(critique, ok):
    passed, msg = _mod.check_critique_verdict(_BASE + f"**Critique:** {critique}")
    assert passed is ok, msg
