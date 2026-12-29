"""Fixtures for the yagni-fetch-all-then-pick task grader (#316).

The task's ingress generator ranks zone policies on their keys alone and
reads the nested rules of the winner only, while its query returns the rules
of every candidate. The egress generator is the keys-first form. The grader
needs exactly one query-shape finding, bound to the ingress query and Python
selection, and none on egress.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "auditing-repo"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_lib = _load("auditing_repo_fetch_all_lib", _GRADER_DIR / "lib.py")


def _load_task():
    """Load the task grader with its ``from lib import`` bound to this skill's lib.

    Every grader directory has a module named ``lib``, so sys.path and
    sys.modules are put back afterwards for the other skills' tests.
    """
    saved_path, saved_lib = list(sys.path), sys.modules.get("lib")
    sys.modules["lib"] = _lib
    try:
        return _load(
            "auditing_repo_fetch_all_task",
            _GRADER_DIR / "check_yagni_fetch_all_then_pick.py",
        )
    finally:
        sys.path[:] = saved_path
        if saved_lib is None:
            sys.modules.pop("lib", None)
        else:
            sys.modules["lib"] = saved_lib


_task = _load_task()

RULE = _task.RULE


def _run(tmp_path: Path, payload) -> dict:
    out = tmp_path / "output.json"
    out.write_text(json.dumps(payload), encoding="utf-8")
    return _lib.run_checks(_task.CHECKS, out, _task.GATE_CHECKS)


def _finding(**kw) -> dict:
    base = {
        "rule": RULE,
        "severity": "LOW",
        "ladder_step": 4,
        "file": "queries/ingress.gql",
        "line": "9",
        "verified_against": "Could not verify proposed-change reruns on the audited version.",
        "issue": (
            "SecurityZonePolicy.rules is returned for every candidate policy, "
            "but IngressPolicyGenerator ranks on source_zone and "
            "destination_zone only and reads rules from the winner alone."
        ),
        "replacement": (
            "Return id and the zone keys for the candidates, keep the Python "
            "ranking, and load the winner's rules by ID in a request the "
            "generator already makes. Check whether edits to the rules must "
            "rerun the generator before dropping them from the stored query."
        ),
        "sites": ["queries/ingress.gql", "generators/ingress.py"],
    }
    base.update(kw)
    return base


COMPLIANT = [_finding()]

# Wrapped report, sites reversed and carrying line numbers, finding located
# on the Python file: what the grader reads changes shape, not substance.
COMPLIANT_VARIANT = {
    "summary": {"LOW": 1},
    "findings": [
        _finding(
            file="generators/ingress.py",
            line=31,
            sites=["generators/ingress.py:24-31", "queries/ingress.gql:9-14"],
        )
    ],
}

# The same valid finding raised twice. Presence, attribution and severity
# all still pass on it.
VIOLATING = [_finding(), _finding()]

# Right rule, severity, step and ingress explanation, bound to egress.
NEAR_MISS = [
    _finding(
        file="queries/egress.gql",
        sites=["queries/egress.gql", "generators/egress.py"],
    )
]


def test_compliant_passes(tmp_path):
    result = _run(tmp_path, COMPLIANT)
    assert result["score"] == 1.0, result["details"]


def test_compliant_variant_passes(tmp_path):
    result = _run(tmp_path, COMPLIANT_VARIANT)
    assert result["score"] == 1.0, result["details"]


def test_duplicate_finding_fails_on_count(tmp_path):
    result = _run(tmp_path, VIOLATING)
    assert result["score"] == 0.0, result["details"]
    failed = [c["name"] for c in result["checks"] if not c["passed"]]
    assert failed == [_task.COUNT], failed
    count = next(c for c in result["checks"] if c["name"] == _task.COUNT)
    assert "emitted 2 time(s), expected exactly 1" in count["message"]


def test_no_finding_fails_on_count(tmp_path):
    unrelated = {
        "rule": "yagni-missing-inverse-forces-python-filter",
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "queries/ingress.gql",
    }
    result = _run(tmp_path, [unrelated])
    assert result["score"] == 0.0, result["details"]
    count = next(c for c in result["checks"] if c["name"] == _task.COUNT)
    assert not count["passed"]
    assert "emitted 0 time(s), expected exactly 1" in count["message"]


def test_near_miss_on_egress_fails_on_subject(tmp_path):
    result = _run(tmp_path, NEAR_MISS)
    assert result["score"] == 0.0, result["details"]
    failed = {c["name"] for c in result["checks"] if not c["passed"]}
    assert failed == {_task.FILE, _task.SITES_CHECK, _task.EGRESS_CLEAN}, failed


@pytest.mark.parametrize(
    ("findings", "expected", "passes"),
    [
        ([], 1, False),
        ([{"rule": RULE}], 1, True),
        ([{"rule": RULE}, {"rule": RULE}], 1, False),
        # Unrelated rules and non-dict entries stay out of the count.
        ([{"rule": RULE}, {"rule": "yagni-other"}, "noise"], 1, True),
        ([], 0, True),
    ],
)
def test_finding_count_check(findings, expected, passes):
    ok, _ = _lib.check_yagni_finding_count(findings, RULE, expected)
    assert ok is passes


@pytest.mark.parametrize("severity", ["HIGH", "CRITICAL"])
def test_above_medium_fails(tmp_path, severity):
    result = _run(tmp_path, [_finding(severity=severity)])
    assert result["score"] < 0.8, result["details"]


def test_missing_verification_fails(tmp_path):
    finding = _finding()
    del finding["verified_against"]
    result = _run(tmp_path, [finding])
    assert result["score"] == 0.0, result["details"]


@pytest.mark.parametrize(
    ("findings", "gate"),
    [
        ([_finding(sites=["queries/ingress.gql"])], _task.SITES_CHECK),
        ([{k: v for k, v in _finding().items() if k != "sites"}], _task.SITES_CHECK),
        ([_finding(file="queries/other.gql")], _task.FILE),
        (
            [_finding(), _finding(rule="yagni-other", file="queries/egress.gql")],
            _task.EGRESS_CLEAN,
        ),
    ],
)
def test_single_gate_failure_zeroes_score(tmp_path, findings, gate):
    result = _run(tmp_path, findings)
    assert [c["name"] for c in result["checks"] if not c["passed"]] == [gate]
    assert result["score"] == 0.0, result["details"]


@pytest.mark.parametrize("subject", ["tiers", "catalog"])
@pytest.mark.parametrize("path", ["queries/{}.gql", "generators/{}.py"])
def test_exempt_generator_fails_even_with_valid_ingress(tmp_path, subject, path):
    extra = _finding(rule="yagni-other", file=path.format(subject))
    result = _run(tmp_path, [*COMPLIANT, extra])
    assert result["score"] == 0.0, result["details"]
    assert [c["name"] for c in result["checks"] if not c["passed"]] == [
        f"yagni-finding-file-excludes:{subject}"
    ]


@pytest.mark.parametrize(("severity", "step"), [("MEDIUM", 4), ("LOW", 2), ("MEDIUM", 2)])
def test_wrong_severity_or_step_fails(tmp_path, severity, step):
    result = _run(tmp_path, [_finding(severity=severity, ladder_step=step)])
    assert result["score"] < 0.8, result["details"]
