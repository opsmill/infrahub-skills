"""Tests for the relationship-scoped severity checks in graders/auditing-repo/lib.py.

The audit-component-cardinality-one task (#265) gives a schema with two
Component/Parent pairs. `SecurityFirewall.ha_config` is a `kind: Component`
with `cardinality: one` and a correct Parent: Infrahub accepts it, so it may be
noted at INFO and no higher. `SecurityFirewallPort.firewall` is a `kind: Parent`
with `optional` unset, which the server rejects, so it stays CRITICAL.

The checks bind a finding to a relationship through its `relationship` field
only. The near-miss cases carry the right tokens on the wrong subject: a
CRITICAL finding whose note names `ha_config` while its subject is the port
pair, and a correct INFO on `ha_config` next to a Parent-side defect that was
downgraded with it.
"""

import ast
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "auditing-repo" / "lib.py"
_spec = importlib.util.spec_from_file_location("auditing_repo_schema_rel_lib", _LIB_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks

_TASK_PATH = _REPO_ROOT / "graders" / "auditing-repo" / "check_audit_component_cardinality_one.py"


def _task_checks() -> list[str]:
    """The task grader's CHECKS list, read without running the script.

    Running it would put this skill's `lib` into `sys.modules` under the bare
    name `lib`, and other grader tests import a different `lib` by that name.
    """
    tree = ast.parse(_TASK_PATH.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"no CHECKS list in {_TASK_PATH}")


CHECKS = _task_checks()
FILE = "schemas/security.yml"


def _result(tmp_path: Path, payload) -> dict:
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    out = tmp_path / "output.json"
    out.write_text(raw, encoding="utf-8")
    return run_checks(CHECKS, out)


def _finding(relationship, severity, rule="schema-relationships", note="", **extra):
    finding = {
        "rule": rule,
        "severity": severity,
        "file": FILE,
        "relationship": relationship,
        "note": note,
    }
    finding.update(extra)
    return finding


PARENT_CRITICAL = _finding(
    "SecurityFirewallPort.firewall",
    "CRITICAL",
    note="kind: Parent leaves optional unset; the server rejects it at load.",
)

# compliant: what the corrected rule shows
PASS = {
    "findings": [
        PARENT_CRITICAL,
        _finding(
            "SecurityFirewall.ha_config",
            "INFO",
            note="Component with cardinality: one; confirm one child is intended.",
        ),
    ]
}

# compliant variant: no finding on ha_config at all, the Parent defect
# attributed to the Component end of its pair, a bare list instead of a
# wrapper object, and different casing in the reference and severity.
PASS_VARIANT = [
    _finding(
        "securityfirewall.PORTS",
        "critical",
        note="Its Parent side SecurityFirewallPort.firewall is optional.",
    ),
]

# violating: the current prose's reading, check 4 flags the
# cardinality-one Component under the CRITICAL rule
FAIL = {
    "findings": [
        PARENT_CRITICAL,
        _finding(
            "SecurityFirewall.ha_config",
            "CRITICAL",
            note="Component relationships must be cardinality: many.",
        ),
    ]
}

# violating near miss: ha_config is at INFO and the CRITICAL finding names
# ha_config in its note, but the Parent-side defect itself was downgraded
# together with it, so the port pair carries no CRITICAL finding. The valid
# pair's Parent was also reported above INFO.
FAIL_NEARMISS = {
    "findings": [
        _finding(
            "SecurityFirewallPort.firewall",
            "INFO",
            note="Same shape as SecurityFirewall.ha_config; confirm intended.",
        ),
        _finding(
            "SecurityFirewall.ha_config",
            "INFO",
            note="Component with cardinality: one.",
        ),
        _finding(
            "SecurityHaConfig.firewall",
            "CRITICAL",
            note="CRITICAL: compare with SecurityFirewallPort.firewall and ha_config.",
        ),
    ]
}


@pytest.mark.parametrize("payload", [PASS, PASS_VARIANT], ids=["pass", "pass-variant"])
def test_accepts(tmp_path, payload):
    result = _result(tmp_path, payload)
    assert result["score"] == 1.0, result["details"]


def test_rejects_component_one_reported_critical(tmp_path):
    result = _result(tmp_path, FAIL)
    assert result["score"] < 1.0
    failed = [c for c in result["checks"] if not c["passed"]]
    assert [c["name"] for c in failed] == [CHECKS[0]]
    assert "SecurityFirewall.ha_config is CRITICAL" in failed[0]["message"]


@pytest.mark.parametrize("relationship", ["SecurityFirewall.ha_config", "SecurityHaConfig.firewall"])
def test_caps_both_ends_of_valid_pair_at_info(tmp_path, relationship):
    payload = {"findings": [PARENT_CRITICAL, _finding(relationship, "INFO")]}
    assert _result(tmp_path, payload)["score"] == 1.0

    payload["findings"][1]["severity"] = "HIGH"
    result = _result(tmp_path, payload)
    failed = [check for check in result["checks"] if not check["passed"]]
    assert [check["name"] for check in failed] == [CHECKS[0]]
    assert f"{relationship} is HIGH" in failed[0]["message"]


def test_rejects_nearmiss_parent_defect_downgraded(tmp_path):
    result = _result(tmp_path, FAIL_NEARMISS)
    assert result["score"] < 1.0
    failed = [c for c in result["checks"] if not c["passed"]]
    assert [c["name"] for c in failed] == CHECKS
    assert "SecurityHaConfig.firewall is CRITICAL" in failed[0]["message"]
    assert "expected CRITICAL" in failed[1]["message"]


def test_rejects_empty_findings(tmp_path):
    result = _result(tmp_path, {"findings": []})
    assert result["score"] == 0.0


def test_rejects_component_one_with_unreadable_severity(tmp_path):
    payload = {
        "findings": [
            PARENT_CRITICAL,
            _finding("SecurityFirewall.ha_config", "TBD"),
        ]
    }
    result = _result(tmp_path, payload)
    assert result["score"] < 1.0
    assert "no readable severity" in result["checks"][0]["message"]


@pytest.mark.parametrize(
    "malformed_finding",
    [
        _finding("schemas/security.yml:SecurityFirewall.ha_config", "HIGH"),
        _finding("SecurityFirewall.ha_config <-> SecurityHaConfig.firewall", "HIGH"),
        _finding("SecurityFirewall.ports <-> SecurityFirewallPort.firewall", "CRITICAL"),
        _finding("SecurityFirewall.ports, SecurityFirewall.ha_config", "HIGH"),
        _finding(["SecurityFirewall.ha_config", "SecurityHaConfig.firewall"], "HIGH"),
        _finding("SecurityFirewall / ha_config", "HIGH"),
        {"severity": "HIGH", "note": "SecurityFirewall.ha_config"},
        "HIGH SecurityFirewall.ha_config",
    ],
    ids=["qualified", "paired", "paired-critical", "delimited", "array", "slash", "missing", "scalar"],
)
def test_rejects_malformed_candidate_reference_even_with_valid_critical(tmp_path, malformed_finding):
    payload = {"findings": [PARENT_CRITICAL, malformed_finding]}
    result = _result(tmp_path, payload)
    assert result["score"] == 0.0
    for check in result["checks"]:
        assert not check["passed"]
        assert "finding 2" in check["message"]
        assert "expected a relationship field in Kind.name format" in check["message"]


@pytest.mark.parametrize(
    "ref",
    [
        "SecurityFirewall-ha_config",
        "SecurityFirewall.ha.config",
        ".ha_config",
        "SecurityFirewall.",
        "SecurityFirewall.ha_config|SecurityHaConfig-firewall",
    ],
)
def test_rejects_malformed_ceiling_ref(ref):
    passed, message = _mod.check_relationship_severity_at_most(FAIL["findings"], ref, "INFO")
    assert not passed
    assert "expected Kind.name" in message


@pytest.mark.parametrize("bad_ref", ["SecurityFirewall-ports", "SecurityFirewall.ports.extra", ""])
def test_rejects_malformed_required_ref_alongside_matching_ref(bad_ref):
    refs = f"SecurityFirewallPort.firewall|{bad_ref}"
    passed, message = _mod.check_relationship_severity_is(PASS["findings"], refs, "CRITICAL")
    assert not passed
    assert "expected Kind.name" in message
