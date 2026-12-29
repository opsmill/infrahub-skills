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

Fixtures are `.txt` so rumdl does not reformat them and the CLI invocation
gate does not scan them; the eval.yaml workspace mapping renames the
workspace files.
"""

import importlib.util
import json
import re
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
