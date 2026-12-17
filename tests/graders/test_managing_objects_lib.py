"""Tests for the generic-peer inline block checks in graders/managing-objects/lib.py.

The four fixtures of rules/value-generic-relationships.md: a block written the
way the rule shows, the same block refactored the way the checks' traversal is
vulnerable to (anchors and aliases, metadata form, one-element HFID lists, the
list-of-dicts form for cardinality many, a second document), the violating
shape the old rule produced (a list under data carrying only the HFID
attribute), and near misses that carry every token the checks read bound to
the wrong subject or value.

The last test pins GENERIC_PEER_TASK to the schema and the devices file in the
task's prompt, so a prompt edit and the grader's copy cannot drift apart.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LIB_PATH = REPO_ROOT / "graders" / "managing-objects" / "lib.py"
GRADER_PATH = REPO_ROOT / "graders" / "managing-objects" / "check_generic_peer_inline_block.py"

spec = importlib.util.spec_from_file_location("managing_objects_lib", LIB_PATH)
lib = importlib.util.module_from_spec(spec)
sys.modules["managing_objects_lib"] = lib
spec.loader.exec_module(lib)

check_kind = lib.check_object_generic_peer_inline_kind
check_complete = lib.check_object_inline_generic_peer_complete
run_checks = lib.run_checks
GENERIC_PEER_TASK = lib.GENERIC_PEER_TASK
TASK_CHECKS = ["object-generic-peer-inline-kind", "object-inline-generic-peer-complete"]

# Compliant, written the way the rule shows: a mapping under data for
# cardinality one, a list under data for cardinality many, every mandatory
# field of the concrete kind with the existing device's values.
PASS = """\
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: NetworkBackboneLink
  data:
    - circuit_id: bb-0017
      bandwidth_gbps: 100
      a_side:
        kind: DcimPhysicalDevice
        data:
          name: ams-bb-rtr-01
          serial: FX12-0091
          site: ams-dc1
      z_side:
        kind: DcimVirtualDevice
        data:
          name: ams-bb-vrtr-03
          vm_id: vm-203
          hypervisor: FX12-0091
      transit_devices:
        kind: DcimPhysicalDevice
        data:
          - name: fra-bb-rtr-02
            serial: FX40-0007
            site: fra-dc2
"""

# Compliant variant: anchors and aliases, the {value: ...} metadata form, a
# one-element HFID list for a relationship, the list-of-dicts form for
# cardinality many, optional fields repeated, and a second document.
PASS_VARIANT = """\
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: DcimPlatform
  data:
    - name: junos
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: NetworkBackboneLink
  data:
    - circuit_id: bb-0017
      bandwidth_gbps: {value: 100}
      a_side:
        kind: DcimPhysicalDevice
        data:
          name:
            value: ams-bb-rtr-01
            source: netbox
          serial: &rtr01 FX12-0091
          site: [ams-dc1]
          platform: junos
      z_side:
        kind: DcimVirtualDevice
        data:
          name: ams-bb-vrtr-03
          vm_id: vm-203
          hypervisor: [*rtr01]
          description: Virtual backbone router
      transit_devices:
        - kind: DcimPhysicalDevice
          data:
            name: fra-bb-rtr-02
            serial: FX40-0007
            site: fra-dc2
            rack_unit: 7
"""

# Violating, the shape the old rule produced: a list under data for a
# cardinality-one relationship, carrying only the HFID attribute.
FAIL_OLD_RULE = """\
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: NetworkBackboneLink
  data:
    - circuit_id: bb-0017
      a_side:
        kind: DcimPhysicalDevice
        data:
          - serial: FX12-0091
      z_side:
        kind: DcimVirtualDevice
        data:
          - vm_id: vm-203
      transit_devices:
        kind: DcimPhysicalDevice
        data:
          - serial: FX40-0007
"""

# Near miss: every mandatory field present with the right values, but the
# cardinality-one blocks hold a list, which crashes the loader.
NEARMISS_LIST_COMPLETE = PASS.replace(
    "        data:\n          name: ams-bb-rtr-01",
    "        data:\n          - name: ams-bb-rtr-01",
).replace(
    "          serial: FX12-0091\n          site: ams-dc1",
    "            serial: FX12-0091\n            site: ams-dc1",
)

# Near miss: mapping with every mandatory field, but kind names the generic.
NEARMISS_GENERIC_KIND = PASS.replace("a_side:\n        kind: DcimPhysicalDevice", "a_side:\n        kind: DcimGenericDevice")

# Near miss: mapping with every mandatory field, one value differs from the
# existing device, so the upsert would overwrite it.
NEARMISS_WRONG_VALUE = PASS.replace("site: ams-dc1", "site: fra-dc2")

# Near miss: mapping with the HFID attribute and one more field, one short.
NEARMISS_MISSING_FIELD = PASS.replace("          site: ams-dc1\n", "")

# Near miss: the devices' field values sit on the link object, next to a
# scalar reference, instead of inside an inline block.
NEARMISS_SCALAR = """\
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: NetworkBackboneLink
  data:
    - circuit_id: bb-0017
      a_side: FX12-0091
      z_side: vm-203
      transit_devices: [FX40-0007]
      name: ams-bb-rtr-01
      serial: FX12-0091
      site: ams-dc1
"""

# Near miss: the {kind, hfid} reference form of infrahub-sdk 1.24.0, which the
# pinned 1.23.2 loader rejects as "must be a dict with 'data'".
NEARMISS_KIND_HFID = """\
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: NetworkBackboneLink
  data:
    - circuit_id: bb-0017
      a_side: {kind: DcimPhysicalDevice, hfid: FX12-0091}
      z_side: {kind: DcimVirtualDevice, hfid: vm-203}
      transit_devices:
        - {kind: DcimPhysicalDevice, hfid: FX40-0007}
"""

# Near miss: a complete block under a different kind than the task asks for.
NEARMISS_OTHER_KIND = PASS.replace("kind: NetworkBackboneLink", "kind: NetworkPeeringLink")


def _score(tmp_path: Path, text: str) -> dict:
    out = tmp_path / "output.yml"
    out.write_text(text)
    return run_checks(TASK_CHECKS, out)


@pytest.mark.parametrize("text", [PASS, PASS_VARIANT], ids=["rule-example", "refactored"])
def test_compliant_scores_full(tmp_path: Path, text: str) -> None:
    ok, msg = check_kind(text)
    assert ok, msg
    ok, msg = check_complete(text)
    assert ok, msg
    assert _score(tmp_path, text)["score"] == 1.0


def test_old_rule_shape_fails_on_list_under_data(tmp_path: Path) -> None:
    ok, _ = check_kind(FAIL_OLD_RULE)
    assert ok, "the old rule's output does name a concrete kind"
    ok, msg = check_complete(FAIL_OLD_RULE)
    assert not ok
    assert "a_side: data is a list" in msg
    assert _score(tmp_path, FAIL_OLD_RULE)["score"] < 0.8


def test_complete_fields_in_a_list_still_fail() -> None:
    ok, msg = check_complete(NEARMISS_LIST_COMPLETE)
    assert not ok
    assert "a_side: data is a list" in msg


def test_generic_kind_fails_the_kind_check() -> None:
    ok, msg = check_kind(NEARMISS_GENERIC_KIND)
    assert not ok
    assert "a_side: kind DcimGenericDevice is not a concrete kind" in msg


def test_wrong_value_fails_as_overwrite() -> None:
    ok, msg = check_complete(NEARMISS_WRONG_VALUE)
    assert not ok
    assert "a_side: site is 'fra-dc2' but the existing DcimPhysicalDevice has 'ams-dc1'" in msg


@pytest.mark.parametrize(
    ("relationship", "field", "value"),
    [
        ("a_side", "platform", "ios"),
        ("a_side", "rack_unit", 7),
        ("z_side", "description", "Changed backbone router"),
        ("a_side", "description", "New description"),
    ],
)
def test_optional_value_changes_fail(
    tmp_path: Path, relationship: str, field: str, value: str | int
) -> None:
    doc = yaml.safe_load(PASS)
    doc["spec"]["data"][0][relationship]["data"][field] = value
    text = yaml.safe_dump(doc)
    ok, msg = check_complete(text)
    assert not ok
    assert f"{relationship}: {field} " in msg
    assert _score(tmp_path, text)["score"] < 0.8


def test_missing_mandatory_field_is_named() -> None:
    ok, msg = check_complete(NEARMISS_MISSING_FIELD)
    assert not ok
    assert "a_side: inline DcimPhysicalDevice block is missing mandatory site" in msg


@pytest.mark.parametrize("empty", [True, False], ids=["empty-list", "mapping-instead-of-list"])
def test_invalid_transit_data_fails_both_checks(tmp_path: Path, empty: bool) -> None:
    doc = yaml.safe_load(PASS)
    transit = doc["spec"]["data"][0]["transit_devices"]
    transit["data"] = [] if empty else transit["data"][0]
    text = yaml.safe_dump(doc)
    assert not check_kind(text)[0]
    assert not check_complete(text)[0]
    assert _score(tmp_path, text)["score"] == 0.0


@pytest.mark.parametrize("field", ["circuit_id", "bandwidth_gbps"])
def test_requires_requested_link_fields(tmp_path: Path, field: str) -> None:
    doc = yaml.safe_load(PASS)
    link = doc["spec"]["data"][0]
    link.pop(field)
    assert _score(tmp_path, yaml.safe_dump(doc))["score"] < 1.0
    link[field] = "bb-0018" if field == "circuit_id" else 10
    assert _score(tmp_path, yaml.safe_dump(doc))["score"] < 1.0


def test_rejects_multiple_links(tmp_path: Path) -> None:
    assert _score(tmp_path, f"{PASS}{PASS}")["score"] < 1.0


def test_rejects_swapped_endpoints(tmp_path: Path) -> None:
    doc = yaml.safe_load(PASS)
    link = doc["spec"]["data"][0]
    link["a_side"], link["z_side"] = link["z_side"], link["a_side"]
    assert _score(tmp_path, yaml.safe_dump(doc))["score"] < 1.0


@pytest.mark.parametrize("extra", [False, True], ids=["wrong-device", "extra-device"])
def test_requires_only_the_requested_transit_device(tmp_path: Path, extra: bool) -> None:
    doc = yaml.safe_load(PASS)
    link = doc["spec"]["data"][0]
    transit_data = link["transit_devices"]["data"]
    if extra:
        transit_data.append(link["a_side"]["data"])
    else:
        transit_data[0] = link["a_side"]["data"]
    assert _score(tmp_path, yaml.safe_dump(doc))["score"] < 1.0


def test_scalar_reference_fails_both_checks(tmp_path: Path) -> None:
    ok, msg = check_kind(NEARMISS_SCALAR)
    assert not ok
    assert "a_side: not an inline block" in msg
    ok, msg = check_complete(NEARMISS_SCALAR)
    assert not ok
    assert "a_side: no inline block to check" in msg
    assert _score(tmp_path, NEARMISS_SCALAR)["score"] == 0.0


def test_kind_hfid_reference_fails_both_checks() -> None:
    ok, msg = check_kind(NEARMISS_KIND_HFID)
    assert not ok
    assert "a_side: not an inline block" in msg
    ok, _ = check_complete(NEARMISS_KIND_HFID)
    assert not ok


def test_other_kind_is_not_the_task_object() -> None:
    ok, msg = check_kind(NEARMISS_OTHER_KIND)
    assert not ok
    assert "no NetworkBackboneLink object found" in msg


@pytest.mark.parametrize("text", ["", "- just: a list\n", "spec: [\n"], ids=["empty", "no-spec", "unparseable"])
def test_fails_closed_on_nothing_to_grade(text: str) -> None:
    ok, _ = check_kind(text)
    assert not ok
    ok, _ = check_complete(text)
    assert not ok


# ---------------------------------------------------------------------------
# GENERIC_PEER_TASK pinned to the task prompt in eval.yaml
# ---------------------------------------------------------------------------


def _task_prompt_blocks() -> tuple[dict, list[dict]]:
    tasks = yaml.safe_load((REPO_ROOT / "eval.yaml").read_text())["tasks"]
    task = next(t for t in tasks if t["name"] == "object-generic-peer-inline-block")
    fences = re.findall(r"```yaml\n(.*?)```", task["instruction"], re.DOTALL)
    assert len(fences) == 2, "the prompt carries the schema and the devices file, in that order"
    schema = yaml.safe_load(fences[0])
    devices = list(yaml.safe_load_all(fences[1]))
    assert task["graders"][0]["run"].endswith(GRADER_PATH.name)
    return schema, devices


def _mandatory_names(node: dict, generics: dict[str, dict]) -> set[str]:
    attrs = list(node.get("attributes", []))
    rels = list(node.get("relationships", []))
    for generic in node.get("inherit_from", []):
        attrs += generics[generic].get("attributes", [])
        rels += generics[generic].get("relationships", [])
    names = {a["name"] for a in attrs if not a.get("optional", True) and a.get("default_value") is None}
    names |= {r["name"] for r in rels if not r.get("optional", True)}
    return names


def test_generic_peer_task_matches_prompt_schema() -> None:
    schema, _ = _task_prompt_blocks()
    generics = {f"{g['namespace']}{g['name']}": g for g in schema["generics"]}
    nodes = {f"{n['namespace']}{n['name']}": n for n in schema["nodes"]}

    assert GENERIC_PEER_TASK["generic"] in generics
    assert not generics[GENERIC_PEER_TASK["generic"]].get("human_friendly_id")

    concrete = {k for k, n in nodes.items() if GENERIC_PEER_TASK["generic"] in n.get("inherit_from", [])}
    assert set(GENERIC_PEER_TASK["mandatory"]) == concrete
    for kind in concrete:
        assert GENERIC_PEER_TASK["mandatory"][kind] == _mandatory_names(nodes[kind], generics), kind
        (hfid,) = nodes[kind]["human_friendly_id"]
        assert GENERIC_PEER_TASK["hfid"][kind] == hfid.removesuffix("__value")

    written = nodes[GENERIC_PEER_TASK["kind"]]
    to_generic = {
        r["name"]: r["cardinality"] for r in written["relationships"] if r["peer"] == GENERIC_PEER_TASK["generic"]
    }
    assert GENERIC_PEER_TASK["relationships"] == to_generic


def test_generic_peer_task_matches_prompt_devices() -> None:
    _, devices = _task_prompt_blocks()
    existing: dict[str, dict] = {}
    for doc in devices:
        kind = doc["spec"]["kind"]
        hfid = GENERIC_PEER_TASK["hfid"][kind]
        existing[kind] = {entry[hfid]: entry for entry in doc["spec"]["data"]}
    assert GENERIC_PEER_TASK["existing"] == existing
