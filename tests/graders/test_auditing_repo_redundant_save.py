"""Tests for the audit-yagni-generator-redundant-save task grader (#311).

``check_yagni_generator_redundant_save.py`` asserts exactly one
yagni-generator-redundant-save-on-rerun finding, at LOW and ladder step 4,
citing line 24 of generators/site_router.py: the save of the management
interface, which the run fetches first and which an unchanged rerun writes
with the same values. The count and the line gate the score.

Fixtures under fixtures/auditing-repo/redundant-save-on-rerun/:

- pass: the one finding, line ``"24"``.
- pass-variant: the same finding among other findings, in another order,
  with a string ladder step, a lower-case severity and a range ``"23-25"``.
- fail: one finding on each save (lines 24, 39 and 46).
- fail-nearmiss: one finding, right rule, severity, step and file, on the
  syslog target save (line 46), whose skip would drop it from tracking. Its
  evidence names line 24 in prose, which must not bind the finding.

The workspace Generator ``ws/site_router.py.txt`` is the file the task copies
into the sandbox; the line numbers the grader pins are asserted against it.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER = _REPO_ROOT / "graders" / "auditing-repo" / "check_yagni_generator_redundant_save.py"
_FIXTURES = (
    Path(__file__).resolve().parent / "fixtures" / "auditing-repo" / "redundant-save-on-rerun"
)


def _grade(name: str, tmp_path: Path, **changes) -> dict:
    data = json.loads((_FIXTURES / name).read_text(encoding="utf-8"))
    if changes:
        data["findings"][0].update(changes)
    (tmp_path / "output.json").write_text(json.dumps(data), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(_GRADER)], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    return json.loads(proc.stdout)


def _failed(result: dict) -> dict[str, str]:
    return {c["name"].split(":")[0]: c["message"] for c in result["checks"] if not c["passed"]}


def test_pinned_lines_are_the_six_saves():
    lines = (_FIXTURES / "ws" / "site_router.py.txt").read_text(encoding="utf-8").splitlines()
    assert lines[23].strip() == "await mgmt.save(allow_upsert=True)"
    assert lines[38].strip() == "await bgp.save(allow_upsert=True)"
    assert lines[45].strip() == "await syslog.save(allow_upsert=True)"
    assert lines[48].strip() == "stats.run_count.value += 1"
    assert lines[49].strip() == "await stats.save()"
    assert lines[53].strip() == "await shared.save(update_group_context=False)"
    assert "failed provisioning" in lines[55]
    assert lines[58].strip() == "await recovery.save(allow_upsert=True)"


@pytest.mark.parametrize("name", ["pass.json", "pass-variant.json"])
def test_compliant_fixture_scores_one(name, tmp_path):
    result = _grade(name, tmp_path)
    assert result["score"] == 1.0, result["details"]


def test_violating_fixture_fails_on_the_count(tmp_path):
    result = _grade("fail.json", tmp_path)
    assert result["score"] == 0.0
    failed = _failed(result)
    assert set(failed) == {"yagni-finding-count"}, failed
    assert "emitted 3 time(s), expected exactly 1" in failed["yagni-finding-count"]


def test_near_miss_fails_on_the_line(tmp_path):
    result = _grade("fail-nearmiss.json", tmp_path)
    assert result["score"] == 0.0
    failed = _failed(result)
    assert set(failed) == {"finding-only-target"}, failed
    assert "cites line(s) 46" in failed["finding-only-target"]


def test_missing_output_scores_zero(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(_GRADER)], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert json.loads(proc.stdout)["score"] == 0.0


@pytest.mark.parametrize(
    "replacement",
    ["when it matches, skip the save", "add_related_nodes(ids=previous.members.peer_ids)"],
)
def test_unsafe_replacement_alone_fails(replacement, tmp_path):
    result = _grade("pass.json", tmp_path, replacement=replacement)
    assert result["score"] == 0.0
    assert set(_failed(result)) == {"yagni-replacement-target"}


@pytest.mark.parametrize(
    "extra",
    [
        {"line": "24, 39, 46"},
        {"line": "24, 50"},
        {"line": "24, 59"},
        {"sites": ["generators/site_router.py:54"]},
        {"sites": [f"generators/site_router.py:{line}" for line in (24, 39, 46)]},
        {"line": "24, 23-45"},
    ],
)
def test_combined_finding_fails(extra, tmp_path):
    result = _grade("pass.json", tmp_path, **extra)
    assert result["score"] == 0.0
    assert set(_failed(result)) == {"finding-only-target"}


def test_matching_sites_pass(tmp_path):
    result = _grade("pass.json", tmp_path, sites=["generators/site_router.py:23-25"])
    assert result["score"] == 1.0
