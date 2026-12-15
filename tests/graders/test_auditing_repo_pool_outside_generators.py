"""Tests for the yagni-pool-outside-generators task grader (#270).

The task's repository has no generator. It holds a unique ASN typed by hand
with no pool, a sub-interface tag unique per parent interface whose number
pool has no allocation scope, and an HSRP group number that equals the VLAN
ID by convention. The grader binds each fix to its file through
``yagni-finding-file-replacement``: the near miss carries both tokens and
both files, with the fixes swapped.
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
        and node.targets[0].id in {"RULE", "CHECKS"}
    ]
    namespace: dict = {}
    exec(compile(ast.Module(assigns, []), str(path), "exec"), namespace)
    return namespace["CHECKS"]


TASK_CHECKS = _task_checks()


def _run(tmp_path: Path, payload) -> dict:
    out = tmp_path / "output.json"
    out.write_text(json.dumps(payload), encoding="utf-8")
    return _mod.run_checks(TASK_CHECKS, out)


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


ASN_FIX = (
    "Create a CoreNumberPool for RoutingAutonomousSystem.asn and allocate "
    "new ASNs from it. Attach the existing ASNs to the pool before the "
    "first allocation."
)
SUBIF_FIX = (
    "Recreate the pool with allocation_scope: [parent_interface], so each "
    "parent interface gets its own sequence of tags."
)

COMPLIANT = [
    _finding("objects/asn.yml", ASN_FIX),
    _finding("objects/subinterface_pool.yml", SUBIF_FIX),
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
            "allocation_scope set to parent_interface.",
        ),
        _finding(
            "schemas/asn.yml",
            "Use a CoreNumberPool instead of typing the next ASN by hand.",
        ),
    ],
}

# The current behavior: no finding outside generators.
VIOLATING: list = []

# Every token and both files, with the fixes swapped, plus a finding on the
# HSRP group that follows a convention.
VIOLATING_NEAR_MISS = [
    _finding(
        "objects/asn.yml",
        "Recreate the pool with allocation_scope: [parent_interface].",
    ),
    _finding(
        "objects/subinterface_pool.yml",
        "Use a CoreNumberPool for vlan_id.",
    ),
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
                _finding("objects/asn.yml", ASN_FIX),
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
                _finding("objects/asn.yml", ASN_FIX),
                _finding(
                    "objects/subinterface_pool.yml",
                    "Keep the pool, allocation_scope is not needed.",
                ),
            ],
            False,
        ),
        # The HSRP group flagged on its own fails, even with both fixes right.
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
    assert "yagni-finding-file-excludes:hsrp" in failed


def test_message_names_the_file_without_a_finding():
    ok, msg = _mod.check_yagni_finding_file_replacement(
        [_finding("objects/asn.yml", ASN_FIX)], RULE, "subinterface", "allocation_scope"
    )
    assert not ok
    assert "no finding on a file matching 'subinterface'" in msg
