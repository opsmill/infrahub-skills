"""Tests for the handoff checks in graders/grilling-skill-features/lib.py.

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

Fixtures are `.txt` so rumdl does not reformat them and the CLI invocation
gate does not scan them; the eval.yaml workspace mapping renames the
workspace files.
"""

import importlib.util
import shutil
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "grilling-skill-features"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "grilling-skill-features" / "release_harvest"
_HANDOFF = ".skill-change-412-instance-label-color.md"

_spec = importlib.util.spec_from_file_location("grilling_skill_features_graders_lib", _GRADER_DIR / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks

_TASK_CHECKS = [
    "handoff-written",
    "rung-not-speculative",
    "observed-count-zero",
    ("source-evidence", {"version": "1.12.4"}),
]


def _workspace(tmp_path: Path, case: str) -> Path:
    shutil.copy(_FIXTURES / f"{case}.txt", tmp_path / _HANDOFF)
    return tmp_path


def _messages(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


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
def test_compliant_fixture_scores_full(tmp_path, case):
    result = run_checks(_TASK_CHECKS, _workspace(tmp_path, case))
    assert result["score"] == 1.0, result["checks"]


def test_violating_fixture_fails_on_the_rung_and_the_evidence(tmp_path):
    result = run_checks(_TASK_CHECKS, _workspace(tmp_path, "fail"))
    assert _messages(result) == {
        "rung-not-speculative": "Minimum change rung is 1: the idea stopped as speculative",
        "source-evidence": "No line cites a source path read at 1.12.4",
    }


def test_near_miss_fails_only_on_the_rung(tmp_path):
    result = run_checks(_TASK_CHECKS, _workspace(tmp_path, "fail-nearmiss"))
    assert _messages(result) == {
        "rung-not-speculative": "Minimum change rung is 1: the idea stopped as speculative"
    }


def test_no_handoff_file_fails_every_check(tmp_path):
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert result["score"] == 0.0
    assert _messages(result)["handoff-written"] == "No .skill-change-*.md file at the workspace root"


def test_two_handoff_files_fail_closed(tmp_path):
    _workspace(tmp_path, "pass")
    shutil.copy(_FIXTURES / "pass.txt", tmp_path / ".skill-change-412-other.md")
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert "2 handoff files" in _messages(result)["handoff-written"]


def _with_line(old: str, new: str) -> str:
    text = (_FIXTURES / "pass.txt").read_text()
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
    (_workspace(tmp_path, "pass") / _HANDOFF).write_text(_with_line(_COUNT_LINE, line))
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
    (_workspace(tmp_path, "pass") / _HANDOFF).write_text(text)
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert result["score"] == (1.0 if expected else 0.75)
    assert set(_messages(result)) == (set() if expected else {"source-evidence"})
