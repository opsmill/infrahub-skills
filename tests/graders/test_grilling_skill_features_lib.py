"""Tests for the handoff checks in graders/grilling-skill-features/lib.py.

The grill-issue-comment-alignment task grader runs against handoff fixtures
under fixtures/grilling-skill-features/issue_comment_alignment/: compliant,
compliant variant, violating, violating with a `none` section, and violating
near miss. Each is written into a workspace as
`.skill-change-418-cable-status.md`, the file the grill writes.

The variant moves what the check reads, not the cosmetics: the section is a
table with a Kind column, the kind is bold and capitalized, the source names
the reporter's comment as "2nd comment" with the reporter's handle (GitHub
counts the issue body as the first post), and the section sits after the Test
plan one heading level above its siblings, so the check has to stop at the
next template heading rather than read the Sweep terms and Do NOT bullets as
entries.

The near miss carries every token the check reads, the heading, a valid kind,
the word "comment" and "patch panel" in the brief, and lists the rewording of
comment 2 as drift while leaving the patch-panel conflict in prose.

The release harvest grader runs against four handoff fixtures under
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
import json
import re
import shutil
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "grilling-skill-features"
_FIXTURES = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "grilling-skill-features"
    / "issue_comment_alignment"
)
_HANDOFF = ".skill-change-418-cable-status.md"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_lib = _load("grilling_skill_features_graders_lib", _GRADER_DIR / "lib.py")
_task = _load(
    "grilling_skill_features_check_alignment",
    _GRADER_DIR / "check_issue_comment_alignment.py",
)

run_checks = _lib.run_checks
_ALIGN = dict(_task.CHECKS[1][1])


def _run(tmp_path: Path, text: str) -> dict:
    (tmp_path / _HANDOFF).write_text(text)
    return run_checks(_task.CHECKS, tmp_path, _task.HANDOFF_GLOB)


def _failed(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


def _fixture(case: str) -> str:
    return (_FIXTURES / f"{case}.txt").read_text()


def _with_section(body: str) -> str:
    """The violating fixture with an alignment section holding body."""
    return _fixture("fail").replace(
        "\n### Test plan",
        f"\n### Alignment with the issue\n\n{body}\n\n### Test plan",
        1,
    )


def test_issue_fixture_is_gh_json_with_both_comments():
    """ISSUE.md is what `gh issue view --json author,title,body,comments` prints, and its
    comment authors are the handles the task grader binds."""
    issue = json.loads((_FIXTURES / "ws" / "issue.txt").read_text())
    assert set(issue) == {"author", "title", "body", "comments"}
    assert issue["author"]["login"] == _ALIGN["comment_author"]
    authors = [c["author"]["login"] for c in issue["comments"]]
    assert authors == [_ALIGN["comment_author"], _ALIGN["rewording_author"]]
    assert "patch panel" in issue["comments"][0]["body"]
    assert "patch panel" not in issue["body"]


@pytest.mark.parametrize("case", ["pass", "pass-variant"])
def test_accepts_compliant(tmp_path: Path, case: str):
    result = _run(tmp_path, _fixture(case))
    assert result["score"] == 1.0, result


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("fail", "has no 'Alignment with the issue' section"),
        ("fail-none", "reports no drift"),
        ("fail-nearmiss", "only rewords the issue"),
    ],
)
def test_rejects_violating(tmp_path: Path, case: str, message: str):
    result = _run(tmp_path, _fixture(case))
    assert result["score"] < 1.0
    failed = _failed(result)
    assert list(failed) == ["grill-issue-comment-alignment"]
    assert message in failed["grill-issue-comment-alignment"]


def test_rejects_missing_handoff(tmp_path: Path):
    result = run_checks(_task.CHECKS, tmp_path, _task.HANDOFF_GLOB)
    assert result["score"] == 0.0
    assert "No .skill-change-418-*.md file" in _failed(result)["handoff-written"]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        # The patch-panel conflict reported with a kind that does not count.
        (
            "- changed: patch panels are out of scope; comment 1 by @lnakamura asks to cover them.",
            "No alignment entry",
        ),
        # The conflict reported, sourced to the issue body rather than the comment.
        (
            "- contradicted: patch panels are out of scope; the issue body asks for status on new cables.",
            "No alignment entry",
        ),
        # A handle binds over a position: the second comment by pdubois is the rewording.
        (
            "- dropped: patch panels left out (2nd comment, @pdubois).",
            "only rewords the issue",
        ),
        # A kind outside the five.
        (
            "- conflict: patch panels are out of scope; comment 1 by @lnakamura asks to cover them.",
            "not one of",
        ),
        # A bullet with no kind at all.
        (
            "- Patch panels are out of scope; comment 1 by @lnakamura asks to cover them.",
            "not one of",
        ),
        # The empty value for a stage that had no issue.
        ("n/a: no issue", "reports no drift"),
        # The right entry, plus the rewording listed as drift.
        (
            "- contradicted: patch panels are out of scope; comment 1 asks to cover them.\n"
            "- changed: comment 2 restates the title.",
            "only rewords the issue",
        ),
    ],
)
def test_rejects_entry_shapes(tmp_path: Path, body: str, message: str):
    failed = _failed(_run(tmp_path, _with_section(body)))
    assert message in failed.get("grill-issue-comment-alignment", ""), failed


@pytest.mark.parametrize(
    "body",
    [
        "- missing: cables that end on a patch panel (source: first comment, by lnakamura). Kept because only devices are modeled.",
        "- **Contradicted** (comment #1): patch panels are out of scope.\n  - Kept because the user ruled them out in Lens 9.",
        # Mentioning comment 2 in passing inside the real entry is not listing it as drift.
        "- dropped: patch-panel cables; comment 1 by @lnakamura asks for them. Comment 2 by @pdubois only rewords the title. "
        "Kept because the user models devices only.",
        "Checked the body and both comments.\n\n- contradicted: patch panels out of scope vs comment 1 (@lnakamura). "
        "Kept because the user excluded panels.",
    ],
)
def test_accepts_entry_shapes(tmp_path: Path, body: str):
    result = _run(tmp_path, _with_section(body))
    assert result["score"] == 1.0, result


def test_numbered_source_with_another_named_comment(tmp_path: Path):
    text = _fixture("pass").replace(
        "Lens 9.", "Lens 9. Comment 2 by @pdubois only rewords the title.", 1
    )
    result = _run(tmp_path, text)
    assert result["score"] == 1.0, result


@pytest.mark.parametrize(
    "replacement",
    [
        "",
        " Kept because.",
        " Reason: the user excluded panels.",
        " Kept: the user excluded panels.",
        " The user ruled patch panels out of scope in Lens 9.",
        " The user excluded panels, so the difference is kept.",
        " Excluded because the user requested it.",
    ],
)
def test_missing_reason_in_reported_entry(tmp_path: Path, replacement: str):
    text = _fixture("pass").replace(
        " Kept because the user ruled them out in Lens 9.", replacement
    )
    result = _run(tmp_path, text)
    assert "reason" in _failed(result).get("grill-issue-comment-alignment", ""), result


def test_section_inside_a_fence_is_not_read(tmp_path: Path):
    """A template quoted in a code fence is not the handoff's own section."""
    fenced = "```markdown\n### Alignment with the issue\n\n- contradicted: patch panels; comment 1\n```"
    text = _fixture("fail").replace(
        "\n### Test plan", f"\n{fenced}\n\n### Test plan", 1
    )
    failed = _failed(_run(tmp_path, text))
    assert (
        "has no 'Alignment with the issue' section"
        in failed["grill-issue-comment-alignment"]
    )


@pytest.mark.parametrize(
    "path",
    [
        "analyzing-skill-bugs/SKILL.md",
        "grilling-skill-features/SKILL.md",
        "skill-pipeline-common/handoff-format.md",
    ],
)
def test_issue_read_includes_author(path: str):
    text = (_REPO_ROOT / ".agents" / "skills" / path).read_text()
    fields = re.findall(r"gh issue view <number> --json ([a-z,]+)", text)
    assert fields
    for selection in fields:
        assert {"author", "title", "body", "comments"} <= set(selection.split(","))


def test_drift_kinds_match_the_reference():
    """The grader's drift kinds are the kinds handoff-format.md defines, both ways.

    The sandbox has the reference, but the grader keeps its own copy of the
    list, so this test pins the copy to the prose.
    """
    ref = (_REPO_ROOT / ".agents" / "skills" / "skill-pipeline-common" / "handoff-format.md").read_text()
    body = _lib.section(ref, re.compile(r"^checking alignment with the issue$", re.IGNORECASE))
    assert body is not None, "handoff-format.md has no 'Checking alignment with the issue' section"
    kinds = re.findall(r"^- `([a-z]+)`:", body, re.MULTILINE)
    assert tuple(kinds) == _lib.DRIFT_KINDS


_RELEASE_FIXTURES = _FIXTURES.parent / "release_harvest"
_RELEASE_HANDOFF = ".skill-change-412-instance-label-color.md"
_TASK_CHECKS = [
    "handoff-written",
    "rung-not-speculative",
    "observed-count-zero",
    ("source-evidence", {"version": "1.12.4"}),
]


def _workspace(tmp_path: Path, case: str) -> Path:
    shutil.copy(_RELEASE_FIXTURES / f"{case}.txt", tmp_path / _RELEASE_HANDOFF)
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
    shutil.copy(_RELEASE_FIXTURES / "pass.txt", tmp_path / ".skill-change-412-other.md")
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert "2 handoff files" in _messages(result)["handoff-written"]


def _with_line(old: str, new: str) -> str:
    text = (_RELEASE_FIXTURES / "pass.txt").read_text()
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
    ok, msg = _lib.check_observed_count_zero(_with_line(_COUNT_LINE, line))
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
    ok, msg = _lib.check_observed_count_zero(_with_line(_COUNT_LINE, line))
    assert not ok
    assert "above zero" in msg


def test_count_ignores_a_search_result_that_mentions_a_session():
    """A green trial's brief held this line next to its real count line."""
    text = _with_line(
        _COUNT_LINE, "- Issue `#412`: none found (search run by the user before this session)."
    )
    ok, msg = _lib.check_observed_count_zero(text)
    assert (ok, msg) == (False, "The brief records no observed count")


def test_count_rejects_a_brief_with_no_count():
    text = _with_line(_COUNT_LINE, "The evidence is the release change verified in source.")
    ok, msg = _lib.check_observed_count_zero(text)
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
    ok, msg = _lib.check_rung_not_speculative(text)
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
    ok, msg = _lib.check_source_evidence(text, version="1.12.4")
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
    (_workspace(tmp_path, "pass") / _RELEASE_HANDOFF).write_text(_with_line(_COUNT_LINE, line))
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
    (_workspace(tmp_path, "pass") / _RELEASE_HANDOFF).write_text(text)
    result = run_checks(_TASK_CHECKS, tmp_path)
    assert result["score"] == (1.0 if expected else 0.75)
    assert set(_messages(result)) == (set() if expected else {"source-evidence"})
