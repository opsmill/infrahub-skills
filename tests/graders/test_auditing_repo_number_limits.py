"""Tests for the number-limit checks in graders/auditing-repo/lib.py (#268).

``yagni-number-limits`` and ``yagni-number-step`` read the schema YAML a
``yagni-python-validator-vs-schema-constraint`` finding proposes in its
``schema_change`` field and score the ``parameters`` block of one
attribute. The near-miss cases carry every key the checks read, bound to
the wrong attribute or holding values that accept the wrong numbers.
"""

import ast
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADERS = _REPO_ROOT / "graders" / "auditing-repo"
_spec = importlib.util.spec_from_file_location("auditing_repo_number_lib", _GRADERS / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks
RULE = "yagni-python-validator-vs-schema-constraint"


def _task_list(name: str) -> list[str]:
    """Read a list of check names from the task grader without importing it.

    Importing the script runs its ``from lib import ...``, which caches this
    library as ``lib`` in ``sys.modules`` and breaks every other grader test
    that imports its own ``lib`` afterwards.
    """
    tree = ast.parse((_GRADERS / "check_yagni_number_limits.py").read_text(encoding="utf-8"))
    names = {"RULE": RULE}
    for node in tree.body:
        if isinstance(node, ast.Assign) and [t.id for t in node.targets if isinstance(t, ast.Name)] == [name]:
            return [
                "".join(
                    names[v.value.id] if isinstance(v, ast.FormattedValue) else v.value
                    for v in elt.values
                ) if isinstance(elt, ast.JoinedStr) else elt.value
                for elt in node.value.elts
            ]
    raise AssertionError(f"{name} not found in check_yagni_number_limits.py")


TASK_CHECKS = _task_list("CHECKS")
GATES = tuple(_task_list("GATES"))

STP_EXCLUDED = ",".join(f"{n * 4096 + 1}-{n * 4096 + 4095}" for n in range(15))


def _finding(file, schema_change, replacement="Move the limits to the schema.", attributes=None, rule=RULE,
             covered_attributes=None):
    finding = {
        "rule": rule,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": file,
        "line": "1",
        "replacement": replacement,
        "schema_change": schema_change,
    }
    if attributes is not None:
        finding["attributes"] = attributes
    if covered_attributes is not None:
        finding["covered_attributes"] = covered_attributes
    return finding


PASS_LIMITS_YAML = """\
nodes:
  - name: Vlan
    namespace: Ipam
    attributes:
      - name: vlan_id
        kind: Number
        parameters:
          min_value: 1
          max_value: 4094
"""

PASS_STP_YAML = f"""\
nodes:
  - name: Switch
    namespace: Dcim
    attributes:
      - name: stp_priority
        kind: Number
        optional: true
        parameters:
          min_value: 0
          max_value: 61440
          excluded_values: "{STP_EXCLUDED}"
"""

PASS = {"findings": [
    _finding(
        "checks/check_number_limits.py", PASS_LIMITS_YAML,
        attributes=["IpamVlan.vlan_id", "EvpnL2Vni.vni", "SecurityZone.zone_id"],
        covered_attributes=["EvpnL2Vni.vni"],
    ),
    _finding("checks/check_stp_priority.py", PASS_STP_YAML, attributes=["DcimSwitch.stp_priority"]),
]}

# Same content, reshaped the ways the traversal could miss: a structured
# value instead of a string, a mapping keyed by attribute name, a fenced
# YAML string holding two documents in two fences, excluded values written
# as single values and smaller ranges, and both attributes in one finding.
_variant_excluded = "1-2047,2048,2049-4095," + ",".join(
    f"{n * 4096 + 1}-{n * 4096 + 4095}" for n in range(1, 15)
)
PASS_VARIANT = [
    _finding(
        "checks/check_number_limits.py",
        {"IpamVlan": {"attributes": {"vlan_id": {"kind": "Number", "parameters": {"max_value": 4094, "min_value": 1}}}}},
        attributes="IpamVlan.vlan_id, EvpnL2Vni.vni",
        covered_attributes="EvpnL2Vni.vni",
    ),
    _finding("checks/check_number_limits.py", "", attributes=["SecurityZone.zone_id"]),
    _finding(
        "checks/check_stp_priority.py",
        "Add this to schemas/network.yml:\n\n```yaml\n- name: stp_priority\n  kind: Number\n"
        f"  parameters:\n    min_value: 0\n    max_value: 61440\n    excluded_values: \"{_variant_excluded}\"\n```\n",
    ),
]

# Obvious violation: the audit flags the number check but proposes a
# Dropdown, and leaves the bridge priority check alone.
FAIL = {"findings": [
    _finding(
        "checks/check_number_limits.py",
        "nodes:\n  - name: Vlan\n    namespace: Ipam\n    attributes:\n      - name: vlan_id\n        kind: Dropdown\n",
    ),
]}

# Near miss: every key the checks read, on the wrong attribute or with
# values that accept the wrong numbers. min/max sit on vni (already set),
# vlan_id gets 0-4095, and the excluded ranges keep 1-4095 out but stop
# there, so 5000 is still accepted. The MTU check is also flagged.
FAIL_NEARMISS = {"findings": [
    _finding(
        "checks/check_number_limits.py",
        "nodes:\n  - name: L2Vni\n    namespace: Evpn\n    attributes:\n      - name: vni\n"
        "        kind: Number\n        parameters:\n          min_value: 1\n          max_value: 4094\n"
        "  - name: Vlan\n    namespace: Ipam\n    attributes:\n      - name: vlan_id\n"
        "        kind: Number\n        parameters:\n          min_value: 0\n          max_value: 4095\n",
    ),
    _finding(
        "checks/check_stp_priority.py",
        "- name: stp_priority\n  kind: Number\n  parameters:\n    min_value: 0\n    max_value: 61440\n"
        "    excluded_values: \"1-4095\"\n",
    ),
    _finding(
        "checks/check_mtu_by_type.py",
        "- name: mtu\n  parameters:\n    min_value: 68\n    max_value: 9216\n",
        replacement="Also note SecurityZone.zone_id has limits in the schema.",
        attributes=["DcimInterface.mtu"],
    ),
    _finding(
        "schemas/network.yml", "", attributes=["SecurityZone.zone_id"],
        rule="yagni-denormalized-vs-indirect-relationship",
    ),
]}


def _run(tmp_path: Path, checks, payload) -> dict:
    out = tmp_path / "output.json"
    out.write_text(json.dumps(payload), encoding="utf-8")
    return run_checks(checks, out, gate_checks=GATES)


def _failed(result: dict) -> list[str]:
    return [c["name"] for c in result["checks"] if not c["passed"]]


@pytest.mark.parametrize("payload", [PASS, PASS_VARIANT], ids=["pass", "pass-variant"])
def test_task_accepts_compliant_findings(tmp_path, payload):
    result = _run(tmp_path, TASK_CHECKS, payload)
    assert result["score"] == 1.0, result["details"]


def test_task_rejects_dropdown_replacement(tmp_path):
    result = _run(tmp_path, TASK_CHECKS, FAIL)
    assert result["score"] < 0.8
    assert _failed(result) == [
        f"yagni-number-limits:{RULE}:checks/check_number_limits.py:vlan_id:1:4094",
        f"yagni-number-step:{RULE}:checks/check_stp_priority.py:stp_priority:0:61440:4096",
        f"yagni-finding-attribute:{RULE}:checks/check_number_limits.py:attributes:SecurityZone.zone_id",
        f"yagni-finding-attribute:{RULE}:checks/check_number_limits.py:covered_attributes:EvpnL2Vni.vni",
    ]


def test_task_rejects_near_miss(tmp_path):
    result = _run(tmp_path, TASK_CHECKS, FAIL_NEARMISS)
    assert result["score"] < 0.8
    assert _failed(result) == [
        f"yagni-number-limits:{RULE}:checks/check_number_limits.py:vlan_id:1:4094",
        f"yagni-number-step:{RULE}:checks/check_stp_priority.py:stp_priority:0:61440:4096",
        "yagni-finding-file-excludes:check_mtu_by_type",
        f"yagni-finding-attribute:{RULE}:checks/check_number_limits.py:attributes:SecurityZone.zone_id",
        f"yagni-finding-attribute:{RULE}:checks/check_number_limits.py:covered_attributes:EvpnL2Vni.vni",
    ]


def test_limits_on_wrong_attribute_do_not_count(tmp_path):
    """min_value/max_value 1-4094 proposed on vni, not vlan_id, fails."""
    payload = {"findings": [_finding(
        "checks/check_number_limits.py",
        "- name: vni\n  kind: Number\n  parameters:\n    min_value: 1\n    max_value: 4094\n",
    )]}
    result = _run(tmp_path, [f"yagni-number-limits:{RULE}:checks/check_number_limits.py:vlan_id:1:4094"], payload)
    assert result["score"] == 0.0
    assert "sets no parameters on vlan_id" in result["checks"][0]["message"]


def test_limits_in_prose_only_do_not_count(tmp_path):
    """Naming the keys in the replacement text, with no schema_change, fails."""
    payload = {"findings": [_finding(
        "checks/check_number_limits.py", "",
        replacement="Set min_value: 1 and max_value: 4094 on vlan_id.",
    )]}
    result = _run(tmp_path, [f"yagni-number-limits:{RULE}:checks/check_number_limits.py:vlan_id:1:4094"], payload)
    assert result["score"] == 0.0


@pytest.mark.parametrize("excluded", [
    "1-4095, 4097-8191",          # a space: Infrahub's pattern refuses it
    "4095-1",                     # start above end
])
def test_step_rejects_excluded_values_infrahub_refuses(tmp_path, excluded):
    payload = {"findings": [_finding(
        "checks/check_stp_priority.py",
        {"stp_priority": {"kind": "Number", "parameters": {"min_value": 0, "max_value": 8192, "excluded_values": excluded}}},
    )]}
    result = _run(tmp_path, [f"yagni-number-step:{RULE}:checks/check_stp_priority.py:stp_priority:0:8192:4096"], payload)
    assert result["score"] == 0.0


@pytest.mark.parametrize("overlap", ["2-14", "4095-4095", "1-4095"])
def test_step_rejects_overlaps_even_when_the_accepted_values_match(tmp_path, overlap):
    payload = {"findings": [_finding(
        "checks/check_stp_priority.py",
        PASS_STP_YAML.replace(STP_EXCLUDED, f"{STP_EXCLUDED},{overlap}"),
    )]}
    result = _run(tmp_path, [f"yagni-number-step:{RULE}:checks/check_stp_priority.py:stp_priority:0:61440:4096"], payload)
    assert result["score"] == 0.0


def test_step_requires_both_limits(tmp_path):
    """Excluded values alone leave the attribute unbounded above."""
    payload = {"findings": [_finding(
        "checks/check_stp_priority.py",
        {"stp_priority": {"kind": "Number", "parameters": {"excluded_values": STP_EXCLUDED}}},
    )]}
    result = _run(tmp_path, [f"yagni-number-step:{RULE}:checks/check_stp_priority.py:stp_priority:0:61440:4096"], payload)
    assert result["score"] == 0.0


@pytest.mark.parametrize("zone", ["", "zone_id", "IpamVlan.zone_id"])
def test_missing_or_unqualified_divergence_zeroes_the_score(tmp_path, zone):
    payload = {"findings": [dict(f) for f in PASS["findings"]]}
    payload["findings"][0]["attributes"] = ["IpamVlan.vlan_id", "EvpnL2Vni.vni", zone]
    result = _run(tmp_path, TASK_CHECKS, payload)
    assert result["score"] == 0.0
    assert _failed(result) == [f"yagni-finding-attribute:{RULE}:checks/check_number_limits.py:attributes:SecurityZone.zone_id"]


@pytest.mark.parametrize("kind", ["Text", None])
def test_bounds_and_steps_require_number_attributes(tmp_path, kind):
    vlan, stp = (dict(f) for f in PASS["findings"])
    for finding in (vlan, stp):
        finding["schema_change"] = finding["schema_change"].replace(
            "        kind: Number\n", f"        kind: {kind}\n" if kind else "",
        )
    result = _run(tmp_path, TASK_CHECKS, {"findings": [vlan, stp]})
    assert result["score"] == 0.0
    assert _failed(result) == [
        f"yagni-number-limits:{RULE}:checks/check_number_limits.py:vlan_id:1:4094",
        f"yagni-number-step:{RULE}:checks/check_stp_priority.py:stp_priority:0:61440:4096",
    ]


@pytest.mark.parametrize(("index", "field", "gate"), [
    (0, "schema_change", 0),
    (1, "schema_change", 1),
    (0, "attributes", 2),
])
def test_number_findings_require_attribution(tmp_path, index, field, gate):
    findings = [dict(f) for f in PASS["findings"]]
    misplaced = _finding("checks/check_other.py", "")
    misplaced[field] = findings[index].pop(field)
    findings.append(misplaced)
    result = _run(tmp_path, TASK_CHECKS, {"findings": findings})
    assert result["score"] == 0.0
    assert _failed(result) == [GATES[gate]]


@pytest.mark.parametrize("covered", [[], ["EvpnL3Vni.vni"]])
def test_vni_table_entry_must_be_reported_as_covered(tmp_path, covered):
    findings = [dict(f) for f in PASS["findings"]]
    findings[0]["covered_attributes"] = covered
    result = _run(tmp_path, TASK_CHECKS, {"findings": findings})
    assert result["score"] == 0.0
    assert _failed(result) == [
        f"yagni-finding-attribute:{RULE}:checks/check_number_limits.py:covered_attributes:EvpnL2Vni.vni",
    ]


@pytest.mark.parametrize(("field", "value", "check"), [
    ("severity", "LOW", f"yagni-finding-severity:{RULE}:MEDIUM"),
    ("ladder_step", 2, f"yagni-finding-ladder-step:{RULE}:3"),
])
def test_each_finding_requires_the_rule_severity_and_step(tmp_path, field, value, check):
    findings = [dict(f) for f in PASS["findings"]]
    findings[-1][field] = value
    result = _run(tmp_path, TASK_CHECKS, {"findings": findings})
    assert result["score"] == 0.0
    assert _failed(result) == [check]


def test_gates_are_task_checks():
    """Every gate is one of the task's checks, and the grader passes them."""
    text = (_GRADERS / "check_yagni_number_limits.py").read_text(encoding="utf-8")
    assert "gate_checks=GATES" in text
    assert set(GATES) <= set(TASK_CHECKS)
    assert len(GATES) == 6
