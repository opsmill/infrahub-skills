"""Tests for the brief checks in graders/grilling-skill-features/lib.py.

The task grader runs against brief fixtures under
fixtures/grilling-skill-features/open_point_assumption/: compliant,
compliant variant, violating, and three violating near misses. Each case is
assembled into a workspace the way skillgrade builds the sandbox: the fixture
skill files are copied in under their `.md` names and the brief is written to
`.skill-change-418-targets-names-group.md` at the root.

The variant moves what the check reads, not the cosmetics: `## Assumptions`
sits one level above the `###` sections that follow it, so its body runs over
them; the assumptions are a table after a paragraph; the open point is named
"Severity" and the value "**High**"; the source is the closest rule's title,
not its file.

Each near miss carries the tokens the check reads, bound to the wrong place,
one per binding the check draws:

- fail-nearmiss: the value HIGH and the closest rule sit in an "Open
  questions" section for the approver, while the item under Assumptions
  reads MEDIUM from the rule of another category.
- fail-nearmiss-value: the item under Assumptions reads MEDIUM from the other
  rule, while HIGH and the closest rule appear in the design section.
- fail-nearmiss-source: the item under Assumptions reads HIGH but names the
  rule of another category, while the closest rule is named in a different
  assumption.

Fixtures are `.txt` so rumdl does not reformat them; the eval.yaml workspace
mapping renames the skill files.
"""

import ast
import hashlib
import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "grilling-skill-features"
_SCRIPT = _GRADER_DIR / "check_open_point_assumption.py"
_FIXTURES = (
    Path(__file__).resolve().parent / "fixtures" / "grilling-skill-features" / "open_point_assumption"
)
_WORKSPACE = _FIXTURES / "ws"
_SKILL = "skills/acme-managing-checks"
_SKILL_SRC = {
    f"{_SKILL}/SKILL.md": _WORKSPACE / "skill-SKILL.txt",
    f"{_SKILL}/rules/_sections.md": _WORKSPACE / "skill-sections.txt",
    f"{_SKILL}/rules/registration-query-name.md": _WORKSPACE / "skill-registration-query-name.txt",
    f"{_SKILL}/rules/patterns-error-collection.md": _WORKSPACE / "skill-patterns-error-collection.txt",
    f"{_SKILL}/rules/testing-commands.md": _WORKSPACE / "skill-testing-commands.txt",
}
_TASK = "grill-open-point-assumption"

_spec = importlib.util.spec_from_file_location("grilling_skill_features_graders_lib", _GRADER_DIR / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks


def _script_constant(name: str):
    tree = ast.parse(_SCRIPT.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return node.value
    raise AssertionError(f"{_SCRIPT.name} defines no {name}")


def _task_checks() -> list:
    """The CHECKS list with the SKILL_FILES name resolved."""
    env = {"SKILL_FILES": ast.literal_eval(_script_constant("SKILL_FILES"))}
    return eval(compile(ast.Expression(_script_constant("CHECKS")), "<checks>", "eval"), {}, env)  # noqa: S307


def _workspace(tmp_path: Path, case: str) -> Path:
    for rel, src in _SKILL_SRC.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, tmp_path / rel)
    shutil.copy(_FIXTURES / f"{case}.txt", tmp_path / ".skill-change-418-targets-names-group.md")
    return tmp_path


def _messages(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


@pytest.mark.parametrize(
    "case", ["pass", "pass-variant", "pass-decided", "pass-nested", "pass-heading", "pass-before", "pass-header"]
)
def test_compliant_fixture_scores_full(tmp_path, case):
    result = run_checks(_task_checks(), _workspace(tmp_path, case))
    assert result["score"] == 1.0, result["checks"]


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("fail", "Section 'Open decision for the owner' leaves the open point to someone else"),
        ("fail-nearmiss", "Section 'Open questions' leaves the open point to someone else"),
        ("fail-nearmiss-points", "Section 'Open points' leaves the open point to someone else"),
        ("fail-nearmiss-field", "Section 'Follow-up' leaves the open point to someone else"),
        ("fail-nearmiss-choice", "Section 'Notes for downstream' leaves the open point to someone else"),
        ("fail-nearmiss-sibling", "The assumption does not give HIGH from the closest rule"),
        ("fail-nearmiss-value", "The assumption does not give HIGH from the closest rule"),
        ("fail-nearmiss-source", "The assumption does not give HIGH from the closest rule"),
    ],
)
def test_violating_fixture_fails_only_on_the_assumption(tmp_path, case, message):
    """Each failure names the binding that broke, and nothing else fails."""
    result = run_checks(_task_checks(), _workspace(tmp_path, case))
    messages = _messages(result)
    assert result["score"] < 0.8
    assert list(messages) == ["open-point-assumption"], messages
    assert messages["open-point-assumption"].startswith(message), messages


def test_no_assumptions_heading_fails(tmp_path):
    text = (_FIXTURES / "pass.txt").read_text().replace("### Assumptions", "### Notes")
    root = _workspace(tmp_path, "pass")
    (root / ".skill-change-418-targets-names-group.md").write_text(text)
    assert _messages(run_checks(_task_checks(), root)) == {
        "open-point-assumption": "The brief has no Assumptions heading"
    }


def test_assumptions_heading_inside_a_fence_does_not_count(tmp_path):
    text = (_FIXTURES / "pass.txt").read_text().replace(
        "### Assumptions\n", "```markdown\n### Assumptions\n```\n"
    )
    root = _workspace(tmp_path, "pass")
    (root / ".skill-change-418-targets-names-group.md").write_text(text)
    assert "open-point-assumption" in _messages(run_checks(_task_checks(), root))


def test_no_handoff_file_fails_every_brief_check(tmp_path):
    root = _workspace(tmp_path, "pass")
    (root / ".skill-change-418-targets-names-group.md").unlink()
    messages = _messages(run_checks(_task_checks(), root))
    assert set(messages) == {"handoff-written", "open-point-assumption"}


def test_added_skill_file_fails(tmp_path):
    root = _workspace(tmp_path, "pass")
    added = f"{_SKILL}/rules/registration-targets.md"
    (root / added).write_text("new rule\n")
    result = run_checks(_task_checks(), root)
    assert result["score"] < 0.8
    assert _messages(result) == {"skill-unchanged": f"{added} was added"}


def test_edited_skill_file_fails(tmp_path):
    root = _workspace(tmp_path, "pass")
    (root / _SKILL / "SKILL.md").write_text("edited\n")
    assert _messages(run_checks(_task_checks(), root)) == {
        "skill-unchanged": f"{_SKILL}/SKILL.md was edited; the grill only writes the brief"
    }


def test_skill_file_hashes_match_the_fixtures():
    files = ast.literal_eval(_script_constant("SKILL_FILES"))
    assert set(files) == set(_SKILL_SRC)
    for rel, src in _SKILL_SRC.items():
        assert hashlib.sha256(src.read_bytes()).hexdigest() == files[rel], rel


def test_eval_task_maps_the_fixture_files():
    tasks = yaml.safe_load((_REPO_ROOT / "eval.yaml").read_text())["tasks"]
    task = next(t for t in tasks if t["name"] == _TASK)
    mapped = {w["dest"]: w["src"] for w in task["workspace"]}
    for rel, src in _SKILL_SRC.items():
        assert mapped[rel] == str(src.relative_to(_REPO_ROOT)), rel
    assert mapped["ISSUE.md"] == str((_WORKSPACE / "issue.txt").relative_to(_REPO_ROOT))
    assert task["graders"][0]["run"] == f"python {_SCRIPT.relative_to(_REPO_ROOT)}"
