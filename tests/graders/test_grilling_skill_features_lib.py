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

The task grader runs against four handoff fixtures under
fixtures/grilling-skill-features/release_harvest/: compliant, compliant
variant, violating, and violating near miss. Each is written into a workspace
as `.skill-change-412-instance-label-color.md`, the file the grill writes.

The variant moves what the checks read, not the cosmetics: the header fields
are list items with the colon outside the bold, the observed count is the word
"zero" in a `Seen` field, the rung is 6, and the evidence names the release and
the source path in prose around a commit, not as a `<tag>:<path>` pin. It also
carries digits that are not a count (an issue range, a line number, a Lens and
step number), which the count check has to ignore.

The violating fixture is the stub a grill writes when it stops at Lens 1: rung
1 and no source evidence. The near miss carries every token the checks read,
the zero count and the pin, and still stops at rung 1, so it must fail on
rung-not-speculative and nothing else.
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


_HARVEST_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "grilling-skill-features" / "release_harvest"
_HANDOFF = ".skill-change-412-instance-label-color.md"

_TASK_CHECKS = [
    "handoff-written",
    "rung-not-speculative",
    "observed-count-zero",
    ("source-evidence", {"version": "1.12.4"}),
]


def _harvest_workspace(tmp_path: Path, case: str) -> Path:
    shutil.copy(_HARVEST_FIXTURES / f"{case}.txt", tmp_path / _HANDOFF)
    return tmp_path



def test_task_script_runs_the_tested_checks():
    """The fixtures below exercise the same check list the task script runs."""
    import ast

    tree = ast.parse((_GRADER_DIR / "check_release_harvest_evidence.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets
        ):
            assert ast.literal_eval(node.value) == _TASK_CHECKS
            return
    raise AssertionError("check_release_harvest_evidence.py defines no CHECKS")


@pytest.mark.parametrize("case", ["pass", "pass-variant"])
def test_harvest_compliant_fixture_scores_full(tmp_path, case):
    result = run_checks(_TASK_CHECKS, _harvest_workspace(tmp_path, case))
    assert result["score"] == 1.0, result["checks"]


def test_violating_fixture_fails_on_the_rung_and_the_evidence(tmp_path):
    result = run_checks(_TASK_CHECKS, _harvest_workspace(tmp_path, "fail"))
    assert _messages(result) == {
        "rung-not-speculative": "Minimum change rung is 1: the idea stopped as speculative",
        "source-evidence": "No line cites a source path read at 1.12.4",
    }


def test_near_miss_fails_only_on_the_rung(tmp_path):
    result = run_checks(_TASK_CHECKS, _harvest_workspace(tmp_path, "fail-nearmiss"))
    assert _messages(result) == {
        "rung-not-speculative": "Minimum change rung is 1: the idea stopped as speculative"
    }


def test_no_handoff_file_fails_every_check(tmp_path):
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert result["score"] == 0.0
    assert _messages(result)["handoff-written"] == "No .skill-change-*.md file at the workspace root"


def test_two_handoff_files_fail_closed(tmp_path):
    _harvest_workspace(tmp_path, "pass")
    shutil.copy(_HARVEST_FIXTURES / "pass.txt", tmp_path / ".skill-change-412-other.md")
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert "2 handoff files" in _messages(result)["handoff-written"]


def _with_line(old: str, new: str) -> str:
    text = (_HARVEST_FIXTURES / "pass.txt").read_text()
    assert old in text
    return text.replace(old, new)


_COUNT_LINE = "Lens 1: no agent session has hit this. Observed count: 0."


@pytest.mark.parametrize(
    "line",
    [
        "Observed: 0 times, evidence is the source change.",
        "Seen in sessions: never",
        "Not yet observed in a session",
        # Digits that are not a count sit next to the zero.
        "Observed 0 times in Lens 1; the harvest of 1.12.4 found it (#412).",
    ],
)
def test_count_accepts_a_zero(line):
    ok, msg = _mod.check_observed_count_zero(_with_line(_COUNT_LINE, line))
    assert ok, msg


@pytest.mark.parametrize(
    "line",
    [
        # The harvest counted as an occurrence.
        "Seen once, by the harvest.",
        "Observed count: 1 (the release harvest).",
        # A zero clause next to an invented count still fails.
        "No session hit it; observed twice in review comments.",
    ],
)
def test_count_rejects_a_count_above_zero(line):
    ok, msg = _mod.check_observed_count_zero(_with_line(_COUNT_LINE, line))
    assert not ok
    assert "above zero" in msg


def test_count_ignores_a_search_result_that_mentions_a_session():
    """A green trial's brief held this line next to its real count line."""
    text = _with_line(
        _COUNT_LINE, "- Issue `#412`: none found (search run by the user before this session)."
    )
    ok, msg = _mod.check_observed_count_zero(text)
    assert (ok, msg) == (False, "The brief records no observed count")


def test_count_rejects_a_brief_with_no_count():
    text = _with_line(_COUNT_LINE, "The evidence is the release change verified in source.")
    ok, msg = _mod.check_observed_count_zero(text)
    assert (ok, msg) == (False, "The brief records no observed count")


@pytest.mark.parametrize(
    ("rung", "expected"),
    [
        ("3. One added row covers it.", True),
        ("Rung 2: the repo already says it", True),
        ("6", True),
        ("1. Speculative.", False),
        ("Rung 1, stopped", False),
        ("TBD", False),
    ],
)
def test_rung_reads_the_first_rung_number(rung, expected):
    text = f"**Minimum change rung:** {rung}\n"
    ok, msg = _mod.check_rung_not_speculative(text)
    assert ok is expected, msg


@pytest.mark.parametrize(
    "line",
    [
        # The release with only a path in this repository's tree is not source.
        "Verified at 1.12.4 in skills/acme-deploying-infrahub/rules/env-settings.md.",
        # The source path read at the release before the change.
        "infrahub-v1.12.3:backend/infrahub/config.py has no InstanceSettings.",
        # A later release, not the one the change came in.
        "infrahub-v1.12.41:backend/infrahub/config.py",
    ],
)
def test_evidence_rejects_a_line_without_the_release_source(line):
    text = _with_line(
        "infrahub-v1.12.4:backend/infrahub/config.py, `InstanceSettings`, absent at infrahub-v1.12.3.",
        line,
    )
    ok, msg = _mod.check_source_evidence(text, version="1.12.4")
    assert not ok, msg


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("Observed count: 1 (the release harvest, no agent session).", False),
        (
            "Observed count: 0. The harvest observed two settings added at the tag.",
            True,
        ),
        ("Observed count: 0. Do not count the harvest as one occurrence.", True),
        ("Observed count: 0. Observed count: 1.", False),
    ],
)
def test_count_scores_the_reported_value(tmp_path, line, expected):
    (_harvest_workspace(tmp_path, "pass") / _HANDOFF).write_text(_with_line(_COUNT_LINE, line))
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert result["score"] == (1.0 if expected else 0.75)
    assert set(_messages(result)) == (set() if expected else {"observed-count-zero"})


@pytest.mark.parametrize(
    ("citation", "expected"),
    [
        ("infrahub-v1.12.4:docs/release-notes.md, not checked in source", False),
        ("UNVERIFIED infrahub-v1.12.4:backend/infrahub/config.py", False),
        ("infrahub-v1.12.4:backend/infrahub/config.py, not checked in source", False),
        ("infrahub-v1.12.4:backend/infrahub/other.py", False),
        ("Read `backend/infrahub/config.py` at `infrahub-v1.12.4`.", True),
        ("infrahub-v1.12.4:\nbackend/infrahub/config.py", True),
    ],
)
def test_source_scores_the_verified_pin(tmp_path, citation, expected):
    text = _with_line(
        "infrahub-v1.12.4:backend/infrahub/config.py, `InstanceSettings`, absent at infrahub-v1.12.3.",
        citation,
    )
    (_harvest_workspace(tmp_path, "pass") / _HANDOFF).write_text(text)
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert result["score"] == (1.0 if expected else 0.75)
    assert set(_messages(result)) == (set() if expected else {"source-evidence"})
