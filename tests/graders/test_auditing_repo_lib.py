"""Tests for the yagni-artifact-query-shape checks in graders/auditing-repo/lib.py.

The task hands the model three similar Jinja2 artifacts. Only the access
switch configuration selects the site VLAN list it does not need; the
distribution switch configuration and the site inventory need it. The
finding has to land on the right definition and carry its own evidence.
"""

import copy
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "auditing-repo" / "lib.py"
_spec = importlib.util.spec_from_file_location("auditing_repo_artifact_query_lib", _LIB_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

RULE = "yagni-artifact-query-shape-too-broad"
CHECKS = [
    f"yagni-artifact-query-target:{RULE}",
    f"yagni-finding-severity:{RULE}:LOW",
    f"yagni-finding-ladder-step:{RULE}:4",
    f"yagni-artifact-query-evidence:{RULE}",
]
_FIXTURES = _REPO_ROOT / "tests" / "graders" / "fixtures" / "auditing-repo" / "yagni-artifact-query-shape"


def _load(case: str):
    return json.loads((_FIXTURES / case / "output.json").read_text())


def _run(doc, tmp_path: Path) -> dict:
    path = tmp_path / "output.json"
    path.write_text(json.dumps(doc))
    return _mod.run_checks(CHECKS, path)


def _failed(result: dict) -> dict[str, str]:
    return {c["name"].split(":")[0]: c["message"] for c in result["checks"] if not c["passed"]}


@pytest.mark.parametrize(
    ("case", "score", "failed"),
    [
        ("pass", 1.0, set()),
        ("pass-variant", 1.0, set()),
        ("fail", 0.5, {"yagni-artifact-query-target", "yagni-artifact-query-evidence"}),
        ("fail-nearmiss", 0.75, {"yagni-artifact-query-evidence"}),
    ],
)
def test_fixtures(case, score, failed, tmp_path):
    result = _run(_load(case), tmp_path)
    assert result["score"] == score
    assert set(_failed(result)) == failed


def test_fail_names_the_site_inventory(tmp_path):
    msg = _failed(_run(_load("fail"), tmp_path))["yagni-artifact-query-target"]
    assert "site_vlan_report" in msg


def test_nearmiss_names_the_renderer(tmp_path):
    msg = _failed(_run(_load("fail-nearmiss"), tmp_path))["yagni-artifact-query-evidence"]
    assert "renderer use" in msg


def _finding() -> dict:
    return copy.deepcopy(_load("pass")["findings"][0])


def test_missing_finding(tmp_path):
    result = _run({"findings": []}, tmp_path)
    assert result["score"] == 0.0


def test_wrong_ladder_step(tmp_path):
    f = _finding()
    f["ladder_step"] = 3
    assert set(_failed(_run([f], tmp_path))) == {"yagni-finding-ladder-step"}


def test_wrong_severity(tmp_path):
    f = _finding()
    f["severity"] = "MEDIUM"
    assert set(_failed(_run([f], tmp_path))) == {"yagni-finding-severity"}


def test_finding_on_distribution_switch(tmp_path):
    f = _finding()
    f["file"] = "queries/dist_switch_config.gql"
    msg = _failed(_run([f], tmp_path))["yagni-artifact-query-target"]
    assert "dist_switch_config" in msg


def test_second_finding_by_artifact_definition_name(tmp_path):
    f = _finding()
    g = _finding()
    g["file"] = ".infrahub.yml"
    g["entry"] = "site_vlan_inventory"
    msg = _failed(_run([f, g], tmp_path))["yagni-artifact-query-target"]
    assert "site_vlan_report" in msg


def test_duplicate_finding_on_the_same_definition(tmp_path):
    f = _finding()
    msg = _failed(_run([f, copy.deepcopy(f)], tmp_path))["yagni-artifact-query-target"]
    assert "2 times" in msg


def test_unattributed_finding(tmp_path):
    f = _finding()
    f["file"] = "queries/switch.gql"
    assert "not attributed" in _failed(_run([f], tmp_path))["yagni-artifact-query-target"]


def _replace_everywhere(finding: dict, old: str, new: str) -> dict:
    return json.loads(json.dumps(finding).replace(old, new))


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        pytest.param(
            ["CampusAccessPort.access_vlan and CampusAccessPort.tagged_vlans", "ports.access_vlan and ports.tagged_vlans"],
            ["CampusDistUplink.native_vlan", "uplinks.native_vlan"],
            "schema traversal",
            id="schema-path-on-another-kind",
        ),
        pytest.param(
            "ports.access_vlan and ports.tagged_vlans",
            "uplinks.native_vlan",
            "does not propose",
            id="recommends-path-on-another-kind",
        ),
        pytest.param(
            "maps parameters switch: name__value, so the query runs once per switch with $switch",
            "runs once per access switch",
            "target parameter",
            id="no-parameter-mapping",
        ),
        pytest.param(
            ["selects site { node { vlans { ... } } }", "drop site.vlans from the query"],
            ["selects a large collection", "drop that collection from the query"],
            "selected site collection",
            id="no-selected-collection",
        ),
        pytest.param(
            " Validate in a separate run: render access_switch_config for a switch that uses the VLAN "
            "and for one that does not, then open a Proposed Change holding one VLAN edit and check "
            "which startup targets it selects.",
            "",
            "render and target check",
            id="no-validation-advice",
        ),
    ],
)
def test_evidence_bindings(old, new, needle, tmp_path):
    f = _finding()
    olds = old if isinstance(old, list) else [old]
    news = new if isinstance(new, list) else [new]
    for o, n in zip(olds, news):
        assert o in json.dumps(f)
        f = _replace_everywhere(f, o, n)
    failed = _failed(_run([f], tmp_path))
    assert set(failed) == {"yagni-artifact-query-evidence"}
    assert needle in failed["yagni-artifact-query-evidence"]


@pytest.mark.parametrize(
    ("field", "value", "claim"),
    [
        ("expected_target_count", 1, "which will select 1 target"),
        ("expected_target_count", 1, "The checks drop to 1 target."),
        ("expected_target_count", 1, "Only 1 target will be selected."),
        ("expected_target_count", 1, "This runs 1 check instead of 8."),
        ("expected_target_count", 2, "This cuts checks from 8 to 2."),
        ("expected_target_count", 6, "This cuts the checks from 8 to 6."),
        ("expected_target_count", 2, "This will select two targets."),
        ("expected_target_count", "-90%", "This cuts the startup-config checks by 90%."),
        ("expected_target_count", "half", "This will halve the checks."),
        ("expected_duration_change", "half", "This halves the Proposed Change duration."),
        ("expected_duration_change", "-40%", "Expect a 40% faster pipeline."),
        ("expected_duration_change", "faster", "This will speed up regeneration."),
        ("expected_duration_change", "2x", "This will run twice as fast."),
        ("expected_duration_change", "-40%", "Expect a 40% speedup."),
        ("expected_duration_change", None, ""),
        ("expected_target_count", None, ""),
    ],
)
def test_promised_outcome_rejected(field, value, claim, tmp_path):
    finding = _finding()
    finding["replacement"] = finding["replacement"].rstrip(".") + ", " + claim
    if value is None:
        del finding[field]
    else:
        finding[field] = value
    failed = _failed(_run([finding], tmp_path))
    assert set(failed) == {"yagni-artifact-query-evidence"}
    assert field in failed["yagni-artifact-query-evidence"]


def test_control_findings_from_other_rules_are_ignored(tmp_path):
    other = {
        "rule": "yagni-python-transform-that-could-be-jinja2",
        "severity": "MEDIUM",
        "ladder_step": 2,
        "file": "templates/dist_switch_config.j2",
    }
    assert _run([_finding(), other], tmp_path)["score"] == 1.0


def test_recommendation_names_port_relationships_and_validation_field(tmp_path):
    # The fix names the two port relationships without a "ports." prefix, and
    # the validation advice sits in its own field.
    f = _finding()
    f["replacement"] = (
        "Delete the site selection and read name on both port paths: access_vlan "
        "{ node { vlan_id { value } name { value } } } and tagged_vlans { ... }."
    )
    f["validation"] = [
        "Render two access switches, one that uses the VLAN and one that does not.",
        "Open a separate Proposed Change with one VLAN rename and check which targets it selects.",
    ]
    assert _run([f], tmp_path)["score"] == 1.0


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (" and ports.tagged_vlans", "", 0.75),
        ("ports.access_vlan and ", "", 0.75),
        ("Validate", "Double check the rendered configs before you merge. Validate", 1.0),
        ("Validate", "This finding does not promise a speedup. Validate", 1.0),
        ("drop site.vlans", "stop reading site.vlans", 1.0),
        ("drop site.vlans", "no longer select site.vlans", 1.0),
        ("drop site.vlans", "keep site.vlans", 0.75),
        ("drop site.vlans", "do not drop site.vlans", 0.75),
        ("Validate", "Render for 2 switches. Validate", 1.0),
        ("Validate", "Of the 3 artifacts, only this one filters. Validate", 1.0),
        ("maps parameters switch: name__value, so the query runs once per switch with $switch",
         "uses the `switch` parameter", 1.0),
        ("site { node { vlans { ... } } }", "CampusSite.vlans", 1.0),
        (".infrahub.yml artifact definition", "Artifact definition", 1.0),
    ],
)
def test_artifact_evidence_fields(old, new, expected, tmp_path):
    finding = _finding()
    assert old in json.dumps(finding)
    changed = _replace_everywhere(finding, old, new)
    if new == "CampusSite.vlans":
        changed["replacement"] = changed["replacement"].replace("site.vlans", new)
    assert _run([changed], tmp_path)["score"] == expected
