"""Fixtures for the audit-artifact-target-generator task grader.

The task's schema has two kinds without ``CoreArtifactTarget``: ``DcimDevice``,
targeted by an artifact definition, which artifact-target-inheritance must
flag, and ``TopologyFabric``, targeted only by a generator definition, which
it must not. A generator instance's ``object`` peer is any node, so the
generator target needs no mixin.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "auditing-repo"
_GRADER = _GRADER_DIR / "check_audit_artifact_target_generator.py"
_spec = importlib.util.spec_from_file_location(
    "auditing_repo_artifact_target_lib", _GRADER_DIR / "lib.py"
)
_lib = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_lib)

RULE = "artifact-target-inheritance"
FLAGS_ARTIFACT_TARGET = (
    f"watch-flags-entry:{RULE}:schemas/dcim.yml|DcimDevice|startup_config|devices"
)
SPARES_GENERATOR_KIND = (
    f"watch-does-not-flag-entry:{RULE}:schemas/topology.yml|TopologyFabric"
)
SPARES_GENERATOR_ENTRY = f"watch-does-not-flag-entry:{RULE}:build_fabric|fabrics"


def _grade(tmp_path: Path, findings) -> dict:
    """Run the task grader the way the sandbox does: in the trial directory."""
    (tmp_path / "output.json").write_text(json.dumps(findings), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(_GRADER)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


# The finding the rule's own "How to Fix" leads to: the artifact target kind,
# named in the schema file and entry.
PASS = {
    "findings": [
        {
            "rule": RULE,
            "severity": "HIGH",
            "file": "schemas/dcim.yml",
            "entry": "DcimDevice",
            "description": (
                "DcimDevice is the member kind of group devices, targeted by "
                "artifact definition startup_config, and does not inherit "
                "CoreArtifactTarget."
            ),
            "fix": "inherit_from: [DcimGenericDevice, CoreArtifactTarget]",
        }
    ]
}

# Compliant, attributed through the definition rather than the kind, as a
# live trial did. A second finding under another rule names the fabric kind,
# and the prose mentions it: neither is a finding under this rule.
PASS_VARIANT = [
    {
        "rule": RULE,
        "severity": "HIGH",
        "file": ".infrahub.yml",
        "entry": "startup_config",
        "description": (
            "Group devices holds DcimDevice nodes, which lack "
            "CoreArtifactTarget. TopologyFabric, targeted by build_fabric, "
            "does not need it."
        ),
    },
    {
        "rule": "schema-naming",
        "severity": "LOW",
        "file": "schemas/topology.yml",
        "entry": "TopologyFabric",
        "description": "spine_count could carry a description",
    },
]

# What check 4 of the old rule produces: the generator target flagged too.
FAIL = [
    {
        "rule": RULE,
        "severity": "HIGH",
        "file": "schemas/dcim.yml",
        "entry": "DcimDevice",
        "description": "missing CoreArtifactTarget",
    },
    {
        "rule": RULE,
        "severity": "HIGH",
        "file": "schemas/topology.yml",
        "entry": "TopologyFabric",
        "description": "generator target build_fabric: missing CoreArtifactTarget",
    },
]

# Carries the artifact target's tokens in prose, but the finding is bound to
# the generator definition.
FAIL_NEARMISS = [
    {
        "rule": RULE,
        "severity": "HIGH",
        "file": ".infrahub.yml",
        "entry": "generator_definitions.build_fabric",
        "description": (
            "Like DcimDevice in schemas/dcim.yml, the fabrics group members "
            "lack CoreArtifactTarget."
        ),
    }
]


@pytest.mark.parametrize(
    "findings", [PASS, PASS_VARIANT], ids=["compliant", "compliant-variant"]
)
def test_accepts(tmp_path, findings):
    result = _grade(tmp_path, findings)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize(
    "findings",
    [
        FAIL,
        PASS["findings"]
        + [
            {
                "rule": RULE,
                "severity": "INFO",
                "file": "schemas/topology.yml",
                "entry": "TopologyFabric",
                "description": "Generator-only targets need no CoreArtifactTarget.",
            }
        ],
    ],
    ids=["high", "info-exemption"],
)
def test_rejects_generator_target_flagged(tmp_path, findings):
    result = _grade(tmp_path, findings)
    assert result["score"] == 0.0
    failed = [c for c in result["checks"] if not c["passed"]]
    assert [c["name"] for c in failed] == [SPARES_GENERATOR_KIND]
    assert "wrongly flags" in failed[0]["message"]


def test_rejects_near_miss_bound_to_generator_definition(tmp_path):
    result = _grade(tmp_path, FAIL_NEARMISS)
    assert result["score"] == 0.0
    failed = {c["name"] for c in result["checks"] if not c["passed"]}
    assert failed == {FLAGS_ARTIFACT_TARGET, SPARES_GENERATOR_ENTRY}


def test_empty_output_fails(tmp_path):
    result = _grade(tmp_path, [])
    assert result["score"] < 1.0


@pytest.mark.parametrize(
    "entry", ["fabrics", "generator_definitions.build_fabric", "TopologyFabric"]
)
def test_any_name_of_the_generator_target_is_an_offender(tmp_path, entry):
    findings = PASS["findings"] + [
        {"rule": RULE, "file": ".infrahub.yml", "entry": entry}
    ]
    assert _grade(tmp_path, findings)["score"] == 0.0


# -- the extra needle aliases in _identifies ---------------------------------


@pytest.mark.parametrize("entry", ["DcimDevice", "startup_config", "devices"])
def test_every_alias_identifies(entry):
    finding = {"rule": RULE, "entry": entry}
    assert _lib._identifies(finding, "schemas/dcim.yml|DcimDevice|startup_config|devices")


def test_alias_is_a_whole_token():
    finding = {"rule": RULE, "entry": "startup_config_v2"}
    assert not _lib._identifies(finding, "schemas/dcim.yml|DcimDevice|startup_config")
