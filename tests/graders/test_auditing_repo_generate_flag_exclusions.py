"""Tests for the yagni-unused-generate-flag-exclusions task grader.

The task holds three inputs the rule must not report, though each leaves
``generate_profile`` out: a node for which yagni-template-profile-confusion
recommends moving its shared values to a Profile, a schema file pulled from
the Marketplace, and an ``extensions.nodes`` entry. It also holds one local kind, ``OpsChangeWindow``,
whose Profile kind nothing uses, and that is the one finding the task asks
for.

The four cases: the finding the rule asks for; the same finding wrapped in a
``findings`` object, with a ``./path:line`` file value and a replacement that
names an excluded kind only as not changed; a report that flags every file;
and near misses that report the local kind plus one excluded kind or file. An
answer without the local kind fails, and so does an empty answer.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER = (
    _REPO_ROOT
    / "graders"
    / "auditing-repo"
    / "check_yagni_unused_generate_flag_exclusions.py"
)

RULE = "yagni-unused-generate-flag"

_LOCAL_FINDING = {
    "rule": RULE,
    "severity": "MEDIUM",
    "ladder_step": 3,
    "file": "schemas/operations.yml",
    "line": "3",
    "kinds": ["OpsChangeWindow"],
    "instance_check": "required before load",
    "replacement": (
        "Set `generate_profile: false` on OpsChangeWindow. The change is in "
        "the repo schema only; check a running instance for "
        "ProfileOpsChangeWindow objects before loading it."
    ),
}

PASS = [
    _LOCAL_FINDING,
    {
        "rule": "yagni-template-profile-confusion",
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "objects/templates.yml",
        "line": "4",
    },
]

PASS_VARIANT = {
    "findings": [
        {
            "rule": RULE,
            "severity": "MEDIUM",
            "ladder_step": 3,
            "kinds": ["OpsChangeWindow"],
            "file": "./schemas/operations.yml:3",
            "instance_check": "required before load",
            "replacement": (
                "OpsChangeWindow: set generate_profile to false until a Profile "
                "is needed. LocationSite is not changed, because "
                "schemas/location.yml comes from the Marketplace."
            ),
        }
    ]
}

FAIL = [
    _LOCAL_FINDING,
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/dcim.yml",
        "instance_check": "required before load",
        "replacement": "Set generate_profile: false on DcimDevice.",
    },
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/location.yml",
        "instance_check": "required before load",
        "replacement": "Set generate_profile: false on LocationRegion and LocationSite.",
    },
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/site_extensions.yml",
        "kinds": ["OpsChangeWindow"],
        "instance_check": "required before load",
        "replacement": "Add generate_profile: false to the OpsChangeWindow extension entry.",
    },
]

# Every finding cites the local file, but the fix also targets DcimDevice.
FAIL_NEAR_MISS = [
    {
        **_LOCAL_FINDING,
        "kinds": ["OpsChangeWindow", "DcimDevice"],
        "replacement": (
            "Set `generate_profile: false` on OpsChangeWindow. Also set "
            "`generate_profile: false` on DcimDevice, which has no Profile."
        ),
    }
]

# The local kind and one excluded file, in two findings.
FAIL_NEAR_MISS_FILE = [
    _LOCAL_FINDING,
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/location.yml",
        "instance_check": "required before load",
        "replacement": "Set generate_profile: false on LocationRegion.",
    },
]


def _grade(tmp_path: Path, payload) -> dict:
    (tmp_path / "output.json").write_text(json.dumps(payload), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(_GRADER)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _failed(result: dict) -> list[str]:
    return [c["name"] for c in result["checks"] if not c["passed"]]


@pytest.mark.parametrize("payload", [PASS, PASS_VARIANT], ids=["pass", "pass-variant"])
def test_accepts(tmp_path, payload):
    result = _grade(tmp_path, payload)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize(
    ("payload", "broken"),
    [
        (FAIL, f"yagni-findings-only-on-file:{RULE}:schemas/operations.yml"),
        (FAIL_NEAR_MISS, f"yagni-only-kind:{RULE}:OpsChangeWindow"),
        (
            FAIL_NEAR_MISS_FILE,
            f"yagni-findings-only-on-file:{RULE}:schemas/operations.yml",
        ),
    ],
    ids=["fail", "fail-nearmiss-kind", "fail-nearmiss-file"],
)
def test_rejects(tmp_path, payload, broken):
    result = _grade(tmp_path, payload)
    assert result["score"] == 0.0
    assert broken in _failed(result)


def test_rejects_answer_without_local_kind(tmp_path):
    result = _grade(tmp_path, [PASS[1]])
    assert result["score"] == 0.0
    assert f"yagni-finding-present:{RULE}" in _failed(result)


def test_rejects_empty_answer(tmp_path):
    result = _grade(tmp_path, [])
    assert result["score"] == 0.0


def test_accepts_explanation_of_retained_profile(tmp_path):
    explanation = " DcimDevice keeps its Profile kind because it needs a Profile."
    finding = {
        **_LOCAL_FINDING,
        "replacement": _LOCAL_FINDING["replacement"] + explanation,
    }
    assert _grade(tmp_path, [finding])["score"] == 1.0


@pytest.mark.parametrize(
    "kinds",
    [
        None,
        [],
        "OpsChangeWindow",
        ["OpsChangeWindow", "DcimDevice"],
        ["OpsChangeWindow", "LocationGeneric"],
    ],
)
def test_checks_every_target_list(tmp_path, kinds):
    later = {**_LOCAL_FINDING, "kinds": kinds}
    result = _grade(tmp_path, [_LOCAL_FINDING, later])
    assert result["score"] == 0.0
    assert _failed(result) == [f"yagni-only-kind:{RULE}:OpsChangeWindow"]


def test_negation_does_not_hide_extra_target(tmp_path):
    finding = FAIL_NEAR_MISS[0].copy()
    finding["replacement"] = finding["replacement"].replace("has no", "does not have a")
    assert _grade(tmp_path, [finding])["score"] == 0.0


def test_rejects_flag_on_extension_of_local_kind(tmp_path):
    result = _grade(tmp_path, [_LOCAL_FINDING, FAIL[-1]])
    assert result["score"] == 0.0
    assert _failed(result) == [
        f"yagni-findings-only-on-file:{RULE}:schemas/operations.yml"
    ]
