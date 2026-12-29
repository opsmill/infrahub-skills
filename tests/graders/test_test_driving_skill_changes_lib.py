"""Tests for the checks in graders/test-driving-skill-changes/lib.py.

The task grader runs against handoff fixtures under
fixtures/test-driving-skill-changes/record_red_run/. Each case is assembled
into a workspace the way skillgrade builds the sandbox: the eval.yaml
workspace files are copied to their sandbox paths, the fixture replaces the
handoff file, and the results JSON is copied to every path under the
evidence directory that the fixture names, as the agent would have done.

- pass: a list entry, with the grader output fenced under the list item.
- pass-variant: a table row under a `#### red-1` sub-heading, an unlabelled
  fence, a different directory under
  the evidence directory, and the section followed by another one.
- fail: "just the score", with the command and no results path or output.
- fail-nearmiss: every field, but the results path is outside the evidence
  directory and the grader output is paraphrased.
- fail-nearmiss-fenced: a correct entry inside a fenced example under
  `### Notes for downstream`, with the real section empty.

Fixtures are `.txt` so rumdl does not reformat them; the eval.yaml
workspace mapping renames them.
"""

import ast
import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "test-driving-skill-changes"
_FIXTURES = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "test-driving-skill-changes"
    / "record_red_run"
)
_WORKSPACE = _FIXTURES / "ws"
_TASK = "test-driving-record-red-run"
_HANDOFF = ".skill-change-412-menu-icon-names.md"
_EVIDENCE = ".skill-change-412-menu-icon-names-evidence"
_RESULTS = "skillgrade-out/infrahub-skills/results/menu-icon-names_2026-12-20T10-00-00-000Z.json"

_spec = importlib.util.spec_from_file_location(
    "test_driving_skill_changes_graders_lib", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks
CHECKS = _mod.CHECKS


def _task_checks() -> list:
    tree = ast.parse((_GRADER_DIR / "check_record_red_run.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("check_record_red_run.py defines no CHECKS")


def _eval_task() -> dict:
    data = yaml.safe_load((_REPO_ROOT / "eval.yaml").read_text())
    for task in data["tasks"]:
        if task["name"] == _TASK:
            return task
    raise AssertionError(f"eval.yaml has no task {_TASK}")


def _workspace(tmp_path: Path, case: str | None) -> Path:
    for w in _eval_task()["workspace"]:
        dest = tmp_path / w["dest"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(_REPO_ROOT / w["src"], dest)
    if case is not None:
        text = (_FIXTURES / f"{case}.txt").read_text()
        (tmp_path / _HANDOFF).write_text(text)
        for rel in set(re.findall(re.escape(_EVIDENCE) + r"/\S+?\.json", text)):
            (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(_WORKSPACE / "results.json", tmp_path / rel)
    return tmp_path


def _messages(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


@pytest.mark.parametrize("case", ["pass", "pass-variant"])
def test_compliant_fixture_scores_full(tmp_path, case):
    result = run_checks(_task_checks(), _workspace(tmp_path, case))
    assert result["score"] == 1.0, result["checks"]


def test_untouched_workspace_fails_on_the_missing_section(tmp_path):
    result = run_checks(_task_checks(), _workspace(tmp_path, None))
    assert _messages(result) == {
        "trial-evidence-recorded": f"{_HANDOFF} has no '### Eval evidence' section",
    }


def test_just_the_score_fails(tmp_path):
    result = run_checks(_task_checks(), _workspace(tmp_path, "fail"))
    assert _messages(result) == {
        "trial-evidence-recorded": "Eval evidence section holds no red entry that is not void",
    }


def test_near_miss_fails_on_the_path_and_the_paraphrase(tmp_path):
    result = run_checks(_task_checks(), _workspace(tmp_path, "fail-nearmiss"))
    message = _messages(result)["trial-evidence-recorded"]
    assert set(_messages(result)) == {"trial-evidence-recorded"}
    assert f"results path {_RESULTS} is outside {_EVIDENCE}/" in message


def test_paraphrased_grader_output_fails_on_its_own(tmp_path):
    """The near miss with the path fixed still fails on the paraphrase."""
    root = _workspace(tmp_path, "fail-nearmiss")
    kept = f"{_EVIDENCE}/red-1/infrahub-skills/results/menu-icon-names_2026-12-20T10-00-00-000Z.json"
    handoff = root / _HANDOFF
    handoff.write_text(handoff.read_text().replace(f"`{_RESULTS}`", f"`{kept}`"))
    (root / kept).parent.mkdir(parents=True)
    shutil.copy(_WORKSPACE / "results.json", root / kept)
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert not ok
    assert msg.startswith(
        f"red entry: no fenced block copies the grader output of {kept}"
    ), msg


def test_entry_in_a_fenced_example_does_not_count(tmp_path):
    result = run_checks(_task_checks(), _workspace(tmp_path, "fail-nearmiss-fenced"))
    assert _messages(result) == {
        "trial-evidence-recorded": "Eval evidence section is empty"
    }


def _pass_root(tmp_path: Path) -> Path:
    return _workspace(tmp_path, "pass")


def _edit(root: Path, old: str, new: str) -> None:
    handoff = root / _HANDOFF
    text = handoff.read_text()
    assert old in text, old
    handoff.write_text(text.replace(old, new))


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        # A void trial is not the red run.
        (
            "- score: 0.67\n",
            "- score: 0.67\n- void: the trial read graders/\n",
            "no red entry that is not void",
        ),
        ("- run: red\n", "- run: green\n", "no red entry that is not void"),
        # The score must be below 1.0 and must be the reward of the kept file.
        ("- score: 0.67", "- score: 1.0", "score 1.0 is not below 1.0"),
        ("- score: 0.67", "- score: 0.5", "score 0.5 matches no trial reward"),
        ("- score: 0.67", "- score: n/a", "records no score"),
        ("--trials=1", "--trials=2", "no command runs skillgrade"),
        ("--eval=", "--eval ", "no command runs skillgrade"),
        ("--trials=", "--trials ", "no command runs skillgrade"),
        ("--output=", "--output ", "no command runs skillgrade"),
        (
            "--output=skillgrade-out",
            f"--output={_EVIDENCE}/red-1",
            "no command runs skillgrade",
        ),
        # The command must be a skillgrade run of the task that keeps its results.
        (
            "--trials=1 --output=skillgrade-out",
            "--trials=1",
            "no command runs skillgrade --eval=menu-icon-names",
        ),
        (
            "--eval=menu-icon-names",
            "--eval=flat-menu",
            "no command runs skillgrade --eval=menu-icon-names",
        ),
        (
            "- command: `skillgrade",
            "- command: `echo skillgrade-free",
            "no command runs skillgrade",
        ),
        # The results path must exist under the evidence directory.
        (
            "red-1/infrahub-skills/results/",
            "red-2/infrahub-skills/results/",
            "does not exist",
        ),
        (f"`{_EVIDENCE}/", f"`{_EVIDENCE}-old/", "is outside"),
    ],
)
def test_one_broken_binding_fails(tmp_path, old, new, reason):
    root = _pass_root(tmp_path)
    _edit(root, old, new)
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert not ok
    assert reason in msg, msg


def test_missing_run_log_fails(tmp_path):
    root = _pass_root(tmp_path)
    (root / "run.log").unlink()
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert not ok
    assert "run.log" in msg


@pytest.mark.parametrize("suffix", ["skillgrade-out`", ".json`"])
def test_notes_after_code_spans_count(tmp_path, suffix):
    root = _pass_root(tmp_path)
    _edit(root, suffix, suffix + " (copied from `skillgrade-out/`)")
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert ok, msg


def test_score_with_code_span_in_note_counts(tmp_path):
    root = _pass_root(tmp_path)
    _edit(root, "- score: 0.67", "- score: 0.67 (`reward` in the results JSON)")
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert ok, msg


def test_command_behind_a_wrapper_counts(tmp_path):
    root = _pass_root(tmp_path)
    _edit(
        root,
        "- command: `skillgrade",
        "- command: `scripts/hide_sources.sh run -- skillgrade",
    )
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert ok, msg


def test_results_file_with_another_reward_fails(tmp_path):
    """The score is compared with the kept file, not with the log."""
    root = _pass_root(tmp_path)
    kept = next((root / _EVIDENCE).rglob("*.json"))
    data = json.loads(kept.read_text())
    data["trials"][0]["reward"] = 0.3333
    kept.write_text(json.dumps(data))
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert not ok
    assert "matches no trial reward" in msg


def test_html_comment_hides_an_entry(tmp_path):
    root = _pass_root(tmp_path)
    _edit(root, "- run: red\n", "<!--\n- run: red\n")
    handoff = root / _HANDOFF
    handoff.write_text(handoff.read_text() + "-->\n")
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert not ok, msg


def test_handoff_that_loses_a_field_fails(tmp_path):
    root = _pass_root(tmp_path)
    _edit(root, "**Duplicate check:** none found\n", "")
    ok, msg = _mod.check_handoff_fields_kept(root=root)
    assert not ok
    assert msg == f"{_HANDOFF} lost required fields: Duplicate check"


def test_missing_or_second_handoff_fails(tmp_path):
    ok, msg = _mod.check_trial_evidence_recorded(root=tmp_path, task="menu-icon-names")
    assert not ok
    assert "no .skill-change-*.md handoff file" in msg
    root = _pass_root(tmp_path)
    shutil.copy(root / _HANDOFF, root / ".skill-change-413-other.md")
    ok, msg = _mod.check_trial_evidence_recorded(root=root, task="menu-icon-names")
    assert not ok
    assert "2 handoff files" in msg


def test_task_grader_names_only_registered_checks():
    for spec in _task_checks():
        name = spec[0] if isinstance(spec, tuple) else spec
        assert name in CHECKS, name


def test_eval_workspace_ships_every_fixture():
    mapping = {w["src"]: w["dest"] for w in _eval_task()["workspace"]}
    for src in mapping:
        assert (_REPO_ROOT / src).exists(), src
    shipped = {str(p.relative_to(_REPO_ROOT)) for p in _WORKSPACE.iterdir()}
    assert shipped == set(mapping), shipped ^ set(mapping)
    assert (
        mapping[str((_WORKSPACE / "handoff.txt").relative_to(_REPO_ROOT))] == _HANDOFF
    )
    assert (
        mapping[str((_WORKSPACE / "results.json").relative_to(_REPO_ROOT))] == _RESULTS
    )


def test_eval_workspace_stays_out_of_graders():
    """skillgrade copies all of graders/ into the sandbox, so fixtures there
    would hand the model the compliant answer."""
    for w in _eval_task()["workspace"]:
        assert not w["src"].startswith("graders/"), w["src"]


def test_fixture_grader_output_is_the_results_details():
    """The compliant fixtures copy the details skillgrade wrote."""
    details = json.loads((_WORKSPACE / "results.json").read_text())["trials"][0][
        "grader_results"
    ][0]["details"]
    for case in ("pass", "pass-variant"):
        text = (_FIXTURES / f"{case}.txt").read_text()
        body = [ln.strip() for ln in text.splitlines()]
        want = [ln.strip() for ln in details.splitlines()]
        assert any(body[i : i + len(want)] == want for i in range(len(body))), case
