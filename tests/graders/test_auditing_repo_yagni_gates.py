"""A single wrong answer must fail the task even when every other check passes."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

GRADERS = Path(__file__).resolve().parents[2] / "graders" / "auditing-repo"
FINDINGS = {
    "imperative_allocation": {
        "rule": "yagni-imperative-allocation-vs-resource-pool",
        "file": "generators/provision_circuit.py",
        "severity": "MEDIUM",
        "ladder_step": 2,
        "replacement": "Use CoreIPPrefixPool for subnet allocation.",
    },
    "reuse_marketplace": {
        "rule": "yagni-reuse-existing-marketplace-schema",
        "file": "schemas/dcim.yml",
        "severity": "MEDIUM",
        "ladder_step": 1,
        "replacement": "Fetch DCIM with infrahubctl marketplace get and inherit its generics.",
    },
    "uniqueness_scope": {
        "rule": "yagni-python-validator-vs-schema-constraint",
        "file": "checks/check_switch_name_unique.py",
        "severity": "MEDIUM",
        "ladder_step": 3,
        "replacement": 'Set uniqueness_constraints: [["site", "name__value"]] on DcimSwitch.',
    },
    "missing_inverse": {
        "rule": "yagni-missing-inverse-forces-python-filter",
        "file": "schemas/dcim.yml",
        "severity": "MEDIUM",
        "ladder_step": 3,
        "replacement": "Add Device.interfaces with cardinality: many.",
    },
    "generator_hardcoding": {
        "rule": "yagni-generator-hardcoding-data",
        "file": "generators/device_roles.py",
        "severity": "MEDIUM",
        "ladder_step": 2,
        "replacement": "Load device roles from object YAML.",
    },
    "duplicate_shape_paired_rel": {
        "rule": "yagni-duplicate-shape-not-extracted-to-generic",
        "file": "schemas/ports.yml",
        "severity": "MEDIUM",
        "ladder_step": 2,
        "replacement": (
            "Extract the six attributes to a generic. Keep the device relationship "
            "on each concrete kind because each port type points to a different device type."
        ),
    },
}


def _grade(tmp_path: Path, task: str, report: dict | list) -> dict:
    (tmp_path / "output.json").write_text(json.dumps(report), encoding="utf-8")
    script = GRADERS / f"check_yagni_{task}.py"
    output = subprocess.check_output([sys.executable, str(script)], cwd=tmp_path)
    return json.loads(output)


def _assert_rejected(result: dict, check: str, reason: str) -> None:
    failed = [entry for entry in result["checks"] if not entry["passed"]]
    assert [entry["name"].split(":")[0] for entry in failed] == [check]
    assert reason in failed[0]["message"]
    assert result["score"] < 0.8, result["details"]


@pytest.mark.parametrize("task", FINDINGS)
@pytest.mark.parametrize("wrapped", [True, False], ids=["report", "bare-list"])
def test_correct_finding(tmp_path, task, wrapped):
    findings = [FINDINGS[task]]
    result = _grade(tmp_path, task, {"findings": findings} if wrapped else findings)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize("task", FINDINGS)
@pytest.mark.parametrize(
    ("change", "check", "reason"),
    [
        ({"severity": "LOW"}, "yagni-finding-severity", "severity=LOW"),
        ({"ladder_step": 4}, "yagni-finding-ladder-step", "ladder_step=4"),
    ],
)
def test_wrong_rule_value(tmp_path, task, change, check, reason):
    result = _grade(tmp_path, task, {"findings": [FINDINGS[task] | change]})
    _assert_rejected(result, check, reason)


@pytest.mark.parametrize("task", FINDINGS)
def test_above_medium_on_another_rule(tmp_path, task):
    other = {"rule": "yagni-artifact-query-shape-too-broad", "severity": "HIGH"}
    result = _grade(tmp_path, task, {"findings": [FINDINGS[task], other]})
    _assert_rejected(result, "yagni-no-above-medium", "severity cap violated")


@pytest.mark.parametrize("task", ["imperative_allocation", "reuse_marketplace", "uniqueness_scope"])
def test_wrong_file(tmp_path, task):
    finding = FINDINGS[task] | {"file": "other.py"}
    result = _grade(tmp_path, task, {"findings": [finding]})
    _assert_rejected(result, "yagni-finding-file", "contain none matching")


@pytest.mark.parametrize(
    ("task", "excluded"),
    [
        ("imperative_allocation", "generators/router_id.py"),
        ("reuse_marketplace", "schemas/location.yml"),
        ("uniqueness_scope", "checks/check_pdu_rack_unique.py"),
        ("generator_hardcoding", "bootstrap/seed_statuses.py"),
    ],
)
def test_also_flags_exempt_file(tmp_path, task, excluded):
    finding = FINDINGS[task]
    result = _grade(tmp_path, task, {"findings": [finding, finding | {"file": excluded}]})
    if task == "generator_hardcoding":
        _assert_rejected(result, "yagni-bootstrap-carveout", "carve-out violated")
    else:
        _assert_rejected(result, "yagni-finding-file-excludes", "on excluded file")


@pytest.mark.parametrize(
    ("task", "replacement", "check", "reason"),
    [
        (
            "uniqueness_scope",
            'Set uniqueness_constraints: [["site", "name__value"]].',
            "yagni-replacement-target",
            "does not name 'DcimSwitch'",
        ),
        (
            "missing_inverse",
            "Add Device.interfaces.",
            "yagni-finding-names-cardinality",
            "does not name a cardinality",
        ),
        (
            "duplicate_shape_paired_rel",
            "Extract the six attributes to a generic.",
            "yagni-finding-discloses",
            "does not disclose paired-relationship-stays-put",
        ),
    ],
)
def test_incomplete_replacement(tmp_path, task, replacement, check, reason):
    finding = FINDINGS[task] | {"replacement": replacement}
    result = _grade(tmp_path, task, {"findings": [finding]})
    _assert_rejected(result, check, reason)
