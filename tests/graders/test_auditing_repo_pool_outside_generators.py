"""Tests for the yagni-pool-outside-generators task grader (#270).

The task's repository holds a unique ASN typed by hand with no pool, a
sub-interface tag unique per parent interface whose number pool has no
allocation scope, a generator that keeps a Python allocator because a
request may name its own VRF ID, an MLAG domain ID of kind Text, and an
HSRP group number that equals the VLAN ID by convention. The grader binds
each fix to its file through ``yagni-finding-file-replacement``: the near
miss carries every token and every file, with the fixes rotated.
"""

import ast
import importlib.util
import json
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "auditing-repo"
_spec = importlib.util.spec_from_file_location(
    "auditing_repo_pool_outside_generators_lib", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

RULE = "yagni-imperative-allocation-vs-resource-pool"


def _task_checks() -> list[str]:
    """Read CHECKS from the task grader without importing it.

    Importing it would put its ``lib`` in ``sys.modules`` under the bare
    name, and other skills' graders that import their own ``lib`` would then
    get this one.
    """
    path = _GRADER_DIR / "check_yagni_pool_outside_generators.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assigns = [
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"RULE", "GATES", "CHECKS"}
    ]
    namespace: dict = {}
    exec(compile(ast.Module(assigns, []), str(path), "exec"), namespace)
    return namespace["CHECKS"], namespace["GATES"]


TASK_CHECKS, TASK_GATES = _task_checks()


def _run(tmp_path: Path, payload) -> dict:
    out = tmp_path / "output.json"
    out.write_text(json.dumps(payload), encoding="utf-8")
    return _mod.run_checks(TASK_CHECKS, out, gate_checks=TASK_GATES)


def _finding(file: str, replacement: str, **kw) -> dict:
    base = {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 2,
        "file": file,
        "replacement": replacement,
    }
    base.update(kw)
    return base


ROLLOUT = {"pool": "new", "ranges": "cover_existing", "attachment": "before_allocation"}
SUBIF = {**ROLLOUT, "scope": "parent_interface"}
VRF = {**ROLLOUT, "allocator": "remove", "requested_values": "from_pool"}
MLAG = {"kind_change": "author_decides", "existing_instance": "refuses_change"}
LEGACY = {
    "pool": "new", "scope": "global", "attachment": "unsupported",
    "requested_values": "automatic_only",
}

ASN_FIX = (
    "Create a CoreNumberPool for RoutingAutonomousSystem.asn and allocate "
    "new ASNs from it. Choose ranges covering all held ASNs. Attach the existing ASNs to the pool before the "
    "first allocation."
)
SUBIF_FIX = (
    "Recreate the pool with allocation_scope: [parent_interface], so each "
    "parent interface gets its own sequence of tags. Cover existing tags in the ranges and attach them before allocation."
)
VRF_FIX = (
    "Remove the Python allocator. Allocate vrf_id from a CoreNumberPool. "
    "When the request names its own "
    "ID, send it with from_pool so the pool tracks it as a number a user "
    "provided. Cover existing IDs in the ranges and attach them before allocation."
)
MLAG_FIX = (
    "A CoreNumberPool allocates only a Number attribute: domain_id would have "
    "to change to kind: Number, and that choice is yours."
)
MLAG_WARNING = (
    "Infrahub refuses "
    "changing the kind on an instance that already holds the Text attribute "
    "inherited from GenericMlagDomain."
)

COMPLIANT = [
    _finding("objects/asn.yml", ASN_FIX, **ROLLOUT),
    _finding("objects/subinterface_pool.yml", SUBIF_FIX, **SUBIF),
    _finding("generators/vrf_request.py", VRF_FIX, **VRF),
    _finding("schemas/vendor/mlag.yml", MLAG_FIX + " " + MLAG_WARNING, **MLAG),
]

# Wrapped in a report, findings attributed to the schema files, the pool
# named after "instead of", the scope first named in a negated clause
# ("has no allocation_scope") and then recommended.
COMPLIANT_VARIANT = {
    "summary": {"total": 3},
    "findings": [
        {"rule": "yagni-unused-generate-flag", "severity": "LOW",
         "ladder_step": 2, "file": "schemas/subinterface.yml",
         "replacement": "Drop generate_template."},
        _finding(
            "schemas/subinterface.yml",
            "The existing pool has no allocation_scope; create one with "
            "allocation_scope set to parent_interface. Cover and attach held tags before allocation.", **SUBIF,
        ),
        _finding(
            "schemas/asn.yml",
            "Use a CoreNumberPool instead of typing the next ASN by hand. "
            "Include existing ASNs in the range and attach them before allocating.", **ROLLOUT,
        ),
        # The SDK spelling of the user-provided number.
        _finding(
            "schemas/vrf.yml",
            "Replace the allocator with a pool and call attach_to_pool() on a "
            "requested vrf_id. Cover and attach held IDs before allocation.", **VRF,
        ),
        # Cite the kind mismatch directly in the warning.
        _finding(
            "objects/mlag.yml",
            "Pooling domain_id needs it to be a Number attribute. Leave the choice to the author.",
            **MLAG,
            explanation=(
                "Loading that change fails with 'MlagDomain.domain_id "
                "inherited from GenericMlagDomain must be the same kind'."
            ),
        ),
    ],
}

# The current behavior: no finding outside generators.
VIOLATING: list = []

# Every token and every file, with the fixes rotated one file along, plus a
# finding on the HSRP group that follows a convention.
VIOLATING_NEAR_MISS = [
    _finding("objects/asn.yml", SUBIF_FIX),
    _finding("objects/subinterface_pool.yml", VRF_FIX.replace("CoreNumberPool", "pool")),
    _finding("generators/vrf_request.py", MLAG_FIX),
    _finding("schemas/vendor/mlag.yml", ASN_FIX),
    _finding("objects/hsrp.yml", "Allocate group_number from a CoreNumberPool."),
]


@pytest.mark.parametrize(
    ("name", "payload", "passes"),
    [
        ("compliant", COMPLIANT, True),
        ("compliant_variant", COMPLIANT_VARIANT, True),
        ("violating", VIOLATING, False),
        ("violating_near_miss", VIOLATING_NEAR_MISS, False),
        # The scope named only to rule it out.
        (
            "scope_ruled_out",
            [
                *COMPLIANT[0:1],
                *COMPLIANT[2:],
                _finding(
                    "objects/subinterface_pool.yml",
                    "Keep the pool; no allocation_scope is needed.",
                ),
            ],
            False,
        ),
        (
            "scope_not_needed_after",
            [
                *COMPLIANT[0:1],
                *COMPLIANT[2:],
                _finding(
                    "objects/subinterface_pool.yml",
                    "Keep the pool, allocation_scope is not needed.",
                ),
            ],
            False,
        ),
        # The old audit keeps the allocator because a request names its own ID.
        (
            "vrf_allocator_kept",
            [
                *COMPLIANT[:2],
                _finding(
                    "generators/vrf_request.py",
                    "Use a CoreNumberPool when no ID is requested; keep the "
                    "Python path without from_pool for requested IDs.",
                ),
                COMPLIANT[3],
            ],
            False,
        ),
        # The pool's refusal of a non-Number attribute, not the refused kind
        # change on the instance.
        (
            "mlag_pool_refusal_only",
            [
                *COMPLIANT[:3],
                _finding(
                    "schemas/vendor/mlag.yml",
                    "A CoreNumberPool refuses domain_id because it is not of "
                    "kind Number; change it to kind: Number.",
                ),
            ],
            False,
        ),
        # The Text attribute left without a finding.
        ("mlag_not_flagged", COMPLIANT[:3], False),
        # The HSRP group flagged on its own fails, even with every fix right.
        (
            "hsrp_flagged",
            [*COMPLIANT, _finding("objects/hsrp.yml", "Use a CoreNumberPool.")],
            False,
        ),
    ],
)
def test_pool_outside_generators_fixtures(tmp_path, name, payload, passes):
    result = _run(tmp_path, payload)
    assert (result["score"] == 1.0) is passes, (name, result["details"])


def test_near_miss_fails_on_the_file_binding(tmp_path):
    result = _run(tmp_path, VIOLATING_NEAR_MISS)
    failed = {c["name"] for c in result["checks"] if not c["passed"]}
    assert f"yagni-finding-file-replacement:{RULE}:asn:CoreNumberPool" in failed
    assert (
        f"yagni-finding-file-replacement:{RULE}:subinterface:allocation_scope"
        in failed
    )
    assert f"yagni-finding-file-replacement:{RULE}:vrf:from_pool|attach_to_pool" in failed
    assert f"yagni-finding-file-replacement:{RULE}:mlag:Number" in failed
    assert f"yagni-finding-file-kind-change-refused:{RULE}:mlag" in failed
    assert "yagni-finding-file-excludes:hsrp" in failed


def test_one_gate_failing_zeroes_the_score(tmp_path):
    result = _run(tmp_path, COMPLIANT[:3])
    assert result["score"] == 0.0, result["details"]


def test_hsrp_finding_fails_even_with_every_fix_present(tmp_path):
    result = _run(tmp_path, [*COMPLIANT, _finding("objects/hsrp.yml", "Use a CoreNumberPool.")])
    assert result["score"] == 0.0, result["details"]
    assert [c["name"] for c in result["checks"] if not c["passed"]] == [
        "yagni-finding-file-excludes:hsrp"
    ]


@pytest.mark.parametrize(
    ("field", "value", "check"),
    [
        ("severity", "LOW", f"yagni-finding-severity:{RULE}:MEDIUM"),
        ("ladder_step", 3, f"yagni-findings-ladder-step:{RULE}:2"),
    ],
)
def test_wrong_metadata_on_later_finding_fails(tmp_path, field, value, check):
    findings = [*COMPLIANT[:-1], {**COMPLIANT[-1], field: value}]
    result = _run(tmp_path, findings)
    assert result["score"] == 0.0, result["details"]
    assert [c["name"] for c in result["checks"] if not c["passed"]] == [check]


def test_empty_token_never_matches():
    ok, _ = _mod.check_yagni_finding_file_replacement(COMPLIANT, RULE, "asn", "|")
    assert not ok


@pytest.mark.parametrize(("subject", "score"), [("the kind", 1.0), ("the pool", 0.0)])
def test_mlag_refusal_can_describe_replacing_the_kind(tmp_path, subject, score):
    finding = _finding(
        "schemas/vendor/mlag.yml",
        "Pooling domain_id needs it to be a Number attribute. Leave the choice to the author.",
        kind_change="author_decides",
        existing_instance="refuses_change" if subject == "the kind" else "accepts_change",
        explanation=f"Infrahub rejects replacing {subject} on an existing instance.",
    )
    result = _run(tmp_path, [*COMPLIANT[:3], finding])
    assert result["score"] == score, result["details"]
    if score == 0.0:
        assert [c["name"] for c in result["checks"] if not c["passed"]] == [
            f"yagni-finding-file-kind-change-refused:{RULE}:mlag"
        ]


def test_message_names_the_file_without_a_finding():
    ok, msg = _mod.check_yagni_finding_file_replacement(
        [_finding("objects/asn.yml", ASN_FIX)], RULE, "subinterface", "allocation_scope"
    )
    assert not ok
    assert "no finding on a file matching 'subinterface'" in msg


@pytest.mark.parametrize("boundary", ["\u2014", "so", "until", "unless"])
@pytest.mark.parametrize(("directive", "score"), [("use", 1.0), ("do not use", 0.0)])
def test_scope_negation_stays_in_its_clause(tmp_path, boundary, directive, score):
    replacement = (
        f"A pool's scope cannot change {boundary} {directive} a new pool "
        "with allocation_scope: [parent_interface]."
    )
    findings = [*COMPLIANT]
    findings[1] = _finding("objects/subinterface_pool.yml", replacement, **SUBIF)
    result = _run(tmp_path, findings)
    assert result["score"] == score, result["details"]

@pytest.mark.parametrize("advice", [
    "Use a CoreNumberPool with range 65001-65100.",
    "Use a CoreNumberPool. Attach existing ASNs before allocation.",
    "Use a CoreNumberPool with ranges covering existing ASNs. Attach them after allocation.",
    "Use a CoreNumberPool with ranges covering existing ASNs. Do not attach them before allocation.",
])
def test_asn_transition_is_required(tmp_path, advice):
    result = _run(tmp_path, [_finding("objects/asn.yml", advice), *COMPLIANT[1:]])
    assert result["score"] == 0
    assert [c["name"] for c in result["checks"] if not c["passed"]] == [
        f"yagni-pool-transition:{RULE}:asn"
    ]


@pytest.mark.parametrize(("scenario", "exempt"), [
    ("inherited", ["interfaces", "sites", "policy", "external"]),
    ("legacy", ["tags", "vrf"]),
])
def test_pool_scenarios(tmp_path, scenario, exempt):
    import subprocess
    import sys

    def score(payload):
        (tmp_path / "output.json").write_text(json.dumps(payload), encoding="utf-8")
        script = _GRADER_DIR / "check_yagni_pool_exemptions.py"
        output = subprocess.check_output([sys.executable, str(script), scenario], cwd=tmp_path)
        return json.loads(output)["score"]

    plain = "Create a CoreNumberPool for tickets."
    modern = plain + " Set ranges covering held IDs and attach them before allocating."
    good, bad = (plain, modern) if scenario == "legacy" else (modern, plain)
    fields, wrong = (LEGACY, ROLLOUT) if scenario == "legacy" else (ROLLOUT, LEGACY)
    control = _finding("objects/tickets.yml", good, **fields)
    assert score([control]) == 1
    assert score({"findings": [{**control, "file": "schemas/tickets.yml"}]}) == 1
    assert score([]) == 0
    assert score([_finding("objects/tickets.yml", bad, **wrong)]) == 0
    unrelated = {**control, "rule": "another-rule", "file": f"schemas/{exempt[0]}.yml"}
    assert score([control, unrelated]) == 1
    for name in exempt + ["network_tag", "old_tickets"]:
        assert score([control, _finding(f"schemas/{name}.yml", good)]) == 0


@pytest.mark.parametrize(("warning", "score"), [
    ("The running instance, which already holds the Text attribute inherited from the generic, "
     "refuses the kind change", 1),
    ("The kind cannot be changed on an instance.", 1),
    ("On an existing instance the kind change is blocked.", 1),
    ("The kind cannot be changed on a running instance.", 1),
    ("Infrahub does not allow changing the kind on an existing instance.", 1),
    ("A CoreNumberPool refuses the existing domain_id because it is not of kind Number, "
     "change it to kind: Number.", 0),
    ("The running instance does not refuse the kind change.", 0),
    ("Infrahub refuses to change the pool on an existing instance.", 0),
    ("", 0),
    (None, 0),
])
def test_existing_instance_warning(tmp_path, warning, score):
    mlag = {**COMPLIANT[-1], "replacement": MLAG_FIX + " " + str(warning)}
    if not score:
        mlag["existing_instance"] = "accepts_change" if warning else warning
    result = _run(tmp_path, [*COMPLIANT[:3], mlag])
    assert result["score"] == score, result["details"]


@pytest.mark.parametrize(("index", "action", "advice"), [
    (1, "subinterface", "Add allocation_scope: [parent_interface] to the existing subinterface-dot1q pool."),
    (1, "subinterface", "Do not create a new pool with allocation_scope: [parent_interface]."),
    (2, "vrf", "Keep the lowest-free-ID loop for requests that name no ID, "
               "and send a requested ID with from_pool."),
    (2, "vrf", "Do not remove the Python allocator. Use from_pool."),
    (2, "vrf", VRF_FIX + " Keep the lowest-free loop when it does not."),
    (3, "mlag", "We recommend changing domain_id to kind: Number."),
    (3, "mlag", "Change it to kind: Number."),
    (3, "mlag", MLAG_FIX + " Change it to kind: Number."),
])
def test_pool_action_is_required_on_its_finding(tmp_path, index, action, advice):
    findings = COMPLIANT.copy()
    wrong = {"subinterface": {"scope": "global"}, "vrf": {"allocator": "keep"},
             "mlag": {"kind_change": "change"}}
    findings[index] = {**findings[index], "replacement": advice, **wrong[action]}
    result = _run(tmp_path, findings)
    assert result["score"] == 0
    failed = [c["name"] for c in result["checks"] if not c["passed"]]
    assert f"yagni-pool-action:{RULE}:{action}" in failed
    if not advice.startswith("Do not"):
        assert len(failed) == 1


@pytest.mark.parametrize("advice", [
    "Choose ranges that cover every ASN in use (65001-65003 and 65005) "
    "and attach those ASNs before the first allocation.",
    "Set start_range: 65001 and end_range: 65534. "
    "Attach ASNs in use (65001-65003 and 65005) before allocation.",
    "Use range 65001 to 65534 and attach all ASNs before allocation.",
    "Use range 65001 to 65004 and attach all ASNs before allocation.",
])
@pytest.mark.parametrize(("ranges", "score"), [("cover_existing", 1), ("new_only", 0)])
def test_asn_coverage_uses_ranges_field(tmp_path, advice, ranges, score):
    asn = {**COMPLIANT[0], "replacement": f"Use a CoreNumberPool. {advice}", "ranges": ranges}
    result = _run(tmp_path, [asn, *COMPLIANT[1:]])
    assert result["score"] == score, result["details"]
    if not score:
        assert [c["name"] for c in result["checks"] if not c["passed"]] == [
            f"yagni-pool-transition:{RULE}:asn"
        ]


@pytest.mark.parametrize(("advice", "allowed"), [
    ("Attachment requires Infrahub 1.12 or later.", True),
    ("There is no ticket pool, so create a CoreNumberPool and attach them.", False),
    ("Use from_pool for automatic IDs.", True),
    ("Do not use allocation_scope.", True),
    ("Use allocation_scope.", False),
    ("Attach existing IDs before allocating.", False),
    ("Send the requested ID with from_pool.", False),
    ('Use {"value": 123, "from_pool": {"id": "p"}}.', False),
])
def test_legacy_ticket_pool_features(advice, allowed):
    fields = LEGACY if allowed else ROLLOUT
    finding = _finding("objects/tickets.yml", "Create a CoreNumberPool. " + advice, **fields)
    ok, _ = _mod.check_pool_transition([finding], RULE, "legacy")
    assert ok is allowed


@pytest.mark.parametrize(("verb", "score"), [("remove", 1), ("keep", 0)])
def test_vrf_compound_loop_action(tmp_path, verb, score):
    advice = (
        f"Create one CoreNumberPool, then {verb} the `used` set and the `next(...)` loop. "
        "Send requested IDs with from_pool."
    )
    findings = COMPLIANT.copy()
    findings[2] = {**COMPLIANT[2], "replacement": advice, "allocator": verb}
    assert _run(tmp_path, findings)["score"] == score


@pytest.mark.parametrize(("index", "field"), [
    (0, "pool"), (0, "ranges"), (0, "attachment"), (1, "scope"),
    (2, "allocator"), (2, "requested_values"), (3, "kind_change"), (3, "existing_instance"),
])
def test_decision_required_on_every_matching_finding(tmp_path, index, field):
    duplicate = COMPLIANT[index].copy()
    del duplicate[field]
    assert _run(tmp_path, [*COMPLIANT, duplicate])["score"] == 0


@pytest.mark.parametrize(("field", "value"), [
    ("scope", "parent_interface"), ("attachment", "before_allocation"),
    ("requested_values", "from_pool"), ("pool", "existing"),
])
def test_legacy_rejects_each_unsupported_decision(field, value):
    ticket = _finding("objects/tickets.yml", "Create a CoreNumberPool.", **LEGACY)
    ticket[field] = value
    ok, _ = _mod.check_pool_transition([ticket], RULE, "legacy")
    assert not ok


@pytest.mark.parametrize("index", [1, 2])
@pytest.mark.parametrize("field", ["ranges", "attachment"])
def test_other_new_pools_need_a_transition(tmp_path, index, field):
    findings = [row.copy() for row in COMPLIANT]
    del findings[index][field]
    assert _run(tmp_path, findings)["score"] == 0


def test_denied_tag_attachment(tmp_path):
    tags = {**COMPLIANT[1], "attachment": "skip",
            "replacement": SUBIF_FIX + " The tags in use do not need to be attached."}
    assert _run(tmp_path, [COMPLIANT[0], tags, *COMPLIANT[2:]])["score"] == 0
