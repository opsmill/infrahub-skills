"""Tests for the schema-feature checks in graders/auditing-repo/lib.py (#279).

``yagni-common-parent`` reads the schema YAML a finding proposes and
requires ``common_parent`` on the node's relationship together with the
node's own ``kind: Parent`` relationship of the same name, on the same
node. ``yagni-list-regex`` applies the proposed regex to each item with
``re.match``, as Infrahub does, so a pattern without ``$`` fails.
"""

import ast
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADERS = _REPO_ROOT / "graders" / "auditing-repo"
_spec = importlib.util.spec_from_file_location("auditing_repo_schema_features_lib", _GRADERS / "lib.py")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks
RULE = "yagni-python-validator-vs-schema-constraint"


def _task_list(name: str) -> list[str]:
    """Read a list of check names from the task grader without importing it.

    Importing the script runs its ``from lib import ...``, which caches this
    library as ``lib`` in ``sys.modules`` and breaks other grader tests.
    """
    tree = ast.parse((_GRADERS / "check_yagni_schema_features.py").read_text(encoding="utf-8"))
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
    raise AssertionError(f"{name} not found in check_yagni_schema_features.py")


TASK_CHECKS = _task_list("CHECKS")
GATES = tuple(_task_list("GATES"))
COMMON_PARENT = f"yagni-common-parent:{RULE}:checks/check_hsrp_interface_device.py:RoutingHsrpGroup:interface:device"
LIST_REGEX = f"yagni-list-regex:{RULE}:checks/check_route_types.py:route_types:bgp,ospf,static,connected:bgpx,rip,ospf3"
VNI_CONSTRAINT = (
    f"yagni-existing-generic-unique:{RULE}:checks/check_vni_unique.py:"
    "EvpnGenericVni:vni:EvpnL2Vni.vni,EvpnL3Vni.vni"
)
MTU_EXCLUDED = "yagni-finding-file-excludes:check_mtu_by_type"


def _finding(file, schema_change="", rule=RULE):
    return {
        "rule": rule,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": file,
        "line": "1",
        "replacement": "Move the rule to the schema.",
        "attributes": [],
        "schema_change": schema_change,
    }


HSRP_YAML = """\
nodes:
  - name: HsrpGroup
    namespace: Routing
    relationships:
      - name: device
        peer: DcimDevice
        kind: Parent
        cardinality: one
        optional: false
      - name: interface
        peer: DcimInterface
        cardinality: one
        optional: false
        common_parent: device
"""

ROUTE_YAML = """\
nodes:
  - name: Redistribution
    namespace: Routing
    attributes:
      - name: route_types
        kind: List
        parameters:
          regex: "^(bgp|ospf|static|connected)$"
"""

VNI_FINDING = {
    **_finding("checks/check_vni_unique.py"),
    "replacement": "Delete the Python check. The generic's existing uniqueness covers both kinds.",
    "attributes": ["EvpnL2Vni.vni", "EvpnL3Vni.vni"],
    "existing_schema": """\
generics:
  - name: GenericVni
    namespace: Evpn
    attributes:
      - name: vni
        unique: true
""",
}

PASS = {"findings": [
    _finding("checks/check_hsrp_interface_device.py", HSRP_YAML),
    _finding("checks/check_route_types.py", ROUTE_YAML),
    VNI_FINDING,
]}

# Same answer in the shapes the traversal could miss: relationships as a
# mapping keyed by name under a kind key, the regex without a leading ^
# and as a top-level key, inside a fenced string, all in one finding list.
PASS_VARIANT = [
    _finding(
        "checks/check_hsrp_interface_device.py",
        {"RoutingHsrpGroup": {"relationships": {
            "interface": {"peer": "DcimInterface", "common_parent": "device"},
            "device": {"peer": "DcimDevice", "kind": "parent"},
        }}},
    ),
    _finding(
        "checks/check_route_types.py",
        "Change the attribute:\n\n```yaml\n- name: route_types\n  kind: List\n"
        "  regex: '(?:bgp|ospf|static|connected)$'\n```\n",
    ),
    {
        **VNI_FINDING,
        "attributes": "EvpnL2Vni.vni, EvpnL3Vni.vni",
        "existing_schema": {"EvpnGenericVni": {"attributes": {"vni": {"unique": True}}}},
        "schema_change": None,
    },
]

# Obvious violation: the HSRP check and the VNI check are left alone, and
# the route types become a Dropdown.
FAIL = {"findings": [
    _finding(
        "checks/check_route_types.py",
        "- name: route_types\n  kind: Dropdown\n  choices:\n    - name: bgp\n",
    ),
]}

# Near miss: every key the checks read, bound wrongly. common_parent is set
# but the group's device stays kind Attribute; a second common_parent sits
# on the interface node instead of the group; the regex has no $ so
# re.match accepts bgpx; the VNI finding is filed under another rule; the
# MTU check is flagged.
FAIL_NEARMISS = {"findings": [
    _finding(
        "checks/check_hsrp_interface_device.py",
        "nodes:\n  - name: HsrpGroup\n    namespace: Routing\n    relationships:\n"
        "      - name: device\n        kind: Attribute\n"
        "      - name: interface\n        common_parent: device\n"
        "  - name: Interface\n    namespace: Dcim\n    relationships:\n"
        "      - name: device\n        kind: Parent\n"
        "      - name: interface\n        common_parent: device\n",
    ),
    _finding(
        "checks/check_route_types.py",
        "- name: route_types\n  kind: List\n  parameters:\n    regex: '^(bgp|ospf|static|connected)'\n",
    ),
    _finding("checks/check_vni_unique.py", rule="yagni-duplicate-shape-not-extracted-to-generic"),
    _finding("checks/check_mtu_by_type.py", "- name: mtu\n  parameters:\n    max_value: 9216\n"),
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


def test_task_rejects_unflagged_checks(tmp_path):
    result = _run(tmp_path, TASK_CHECKS, FAIL)
    assert result["score"] == 0.0
    assert _failed(result) == [COMMON_PARENT, LIST_REGEX, VNI_CONSTRAINT]


def test_task_rejects_near_miss(tmp_path):
    result = _run(tmp_path, TASK_CHECKS, FAIL_NEARMISS)
    assert result["score"] == 0.0
    assert _failed(result) == [COMMON_PARENT, LIST_REGEX, VNI_CONSTRAINT, MTU_EXCLUDED]
    messages = {c["name"]: c["message"] for c in result["checks"]}
    assert "device kind='Attribute'" in messages[COMMON_PARENT]
    assert "under re.match" in messages[LIST_REGEX]


def test_common_parent_on_another_node_does_not_count(tmp_path):
    """A correct pair on DcimInterface does not stand in for the HSRP group."""
    payload = {"findings": [_finding(
        "checks/check_hsrp_interface_device.py",
        {"DcimInterface": {"relationships": [
            {"name": "device", "kind": "Parent"},
            {"name": "interface", "common_parent": "device"},
        ]}},
    )]}
    assert _run(tmp_path, [COMMON_PARENT], payload)["score"] == 0.0


def test_common_parent_without_parent_relationship_fails(tmp_path):
    """The node's device relationship is missing from the proposal."""
    payload = {"findings": [_finding(
        "checks/check_hsrp_interface_device.py",
        "- name: HsrpGroup\n  namespace: Routing\n  relationships:\n"
        "    - name: interface\n      common_parent: device\n",
    )]}
    assert _run(tmp_path, [COMMON_PARENT], payload)["score"] == 0.0


@pytest.mark.parametrize("pattern", ["(bgp|ospf|static|connected", "bgp|ospf|static|connected$"])
def test_list_regex_rejects_invalid_or_unanchored_patterns(tmp_path, pattern):
    """A pattern that does not compile, or whose $ binds only the last branch."""
    payload = {"findings": [_finding(
        "checks/check_route_types.py",
        {"route_types": {"kind": "List", "parameters": {"regex": pattern}}},
    )]}
    assert _run(tmp_path, [LIST_REGEX], payload)["score"] == 0.0


@pytest.mark.parametrize("kind", ["Text", None])
def test_list_regex_requires_a_list_attribute(tmp_path, kind):
    schema = {"route_types": {"parameters": {"regex": "^(bgp|ospf|static|connected)$"}}}
    if kind is not None:
        schema["route_types"]["kind"] = kind
    payload = {"findings": [_finding("checks/check_route_types.py", schema)]}
    assert _run(tmp_path, [LIST_REGEX], payload)["score"] == 0.0


def test_schema_proposals_on_the_wrong_checks_fail(tmp_path):
    hsrp, route, vni = (dict(f) for f in PASS["findings"])
    hsrp["schema_change"], route["schema_change"] = route["schema_change"], hsrp["schema_change"]
    result = _run(tmp_path, TASK_CHECKS, {"findings": [hsrp, route, vni]})
    assert result["score"] == 0.0
    assert _failed(result) == [COMMON_PARENT, LIST_REGEX]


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


@pytest.mark.parametrize("override", [
    {"existing_schema": ""},
    {"existing_schema": {"EvpnL2Vni": {"attributes": {"vni": {"unique": True}}}}},
    {"existing_schema": {"EvpnGenericVni": {"attributes": {"vni": {"unique": False}}}}},
    {"attributes": ["EvpnL2Vni.vni"]},
    {"schema_change": {"EvpnGenericVni": {"attributes": {"vni": {"unique": True}}}}},
])
def test_vni_finding_requires_existing_uniqueness_across_both_kinds(tmp_path, override):
    findings = [*PASS["findings"][:-1], {**VNI_FINDING, **override}]
    result = _run(tmp_path, TASK_CHECKS, {"findings": findings})
    assert result["score"] == 0.0
    assert _failed(result) == [VNI_CONSTRAINT]


def test_gates_are_task_checks():
    text = (_GRADERS / "check_yagni_schema_features.py").read_text(encoding="utf-8")
    assert "gate_checks=GATES" in text
    assert set(GATES) <= set(TASK_CHECKS)
