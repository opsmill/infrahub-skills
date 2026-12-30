"""Tests for the task graders of three Profile cases in the auditing-repo skill.

- ``yagni-profile-over-default-generic``: a Profile of a generic with one
  fixed value is reported with the default on the generic, and a Profile of a
  generic whose inheriting node defines the attribute itself is not.
- ``yagni-unused-generate-flag-inherited-profile``: a node that inherits from
  a generic whose Profile kind is in use gets no ``generate_profile: false``.
- ``yagni-unused-generate-flag-query-read``: a Profile kind that a query
  reads gets no ``generate_profile: false``.

Each task has four fixtures: a correct answer, a correct answer in another
form, a wrong answer and a near miss that carries the checked tokens bound to
the wrong subject.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADERS = _REPO_ROOT / "graders" / "auditing-repo"
_spec = importlib.util.spec_from_file_location(
    "auditing_repo_generic_profiles_lib", _GRADERS / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def _task_result(tmp_path: Path, script: str, payload) -> dict:
    (tmp_path / "output.json").write_text(json.dumps(payload), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(_GRADERS / script)],
        cwd=tmp_path,
        check=True,
        capture_output=True,
    )
    return json.loads(result.stdout)


def _failed(result: dict) -> list[str]:
    return [c["name"] for c in result["checks"] if not c["passed"]]


# ---------------------------------------------------------------------------
# yagni-profile-over-default-generic
# ---------------------------------------------------------------------------

DEFAULT_SCRIPT = "check_yagni_profile_over_default_generic.py"
DEFAULT_RULE = "yagni-profile-over-default"
COUNT = f"yagni-finding-count:{DEFAULT_RULE}:1"
ON_GENERIC = (
    f"yagni-default-value-on-kind:{DEFAULT_RULE}:DcimEndpoint.timezone:UTC"
)
NO_MTU = f"yagni-default-value-not-proposed:{DEFAULT_RULE}:1500"

DEFAULT_PASS = [
    {
        "rule": DEFAULT_RULE,
        "default_on": "DcimEndpoint.timezone",
        "default_value": "UTC",
        "severity": "MEDIUM",
        "ladder_step": 2,
        "file": "objects/profiles.yml",
        "line": "5",
        "replacement": (
            'Set default_value: "UTC" on the timezone attribute of the generic '
            "DcimEndpoint. Then delete the endpoint-utc ProfileDcimEndpoint "
            "instance and its profiles assignments."
        ),
    }
]

# Wrapped report, the fix as a list in ``recommendation``, the value without
# quotes, the inheriting nodes named in their own sentence, a sentence that
# rules out a default for mtu, and a finding of another rule.
DEFAULT_PASS_VARIANT = {
    "summary": {"total": 2},
    "findings": [
        {
            "rule": "yagni-unused-generate-flag",
            "severity": "MEDIUM",
            "ladder_step": 3,
            "file": "schemas/dcim.yml",
            "replacement": "Nothing to change.",
        },
        {
            "rule": DEFAULT_RULE,
            "default_on": "DcimEndpoint.timezone",
            "default_value": "UTC",
            "severity": "MEDIUM",
            "ladder_step": "2",
            "file": "schemas/dcim.yml:3",
            "recommendation": [
                "DcimEndpoint.timezone: default_value: UTC",
                "DcimServer and DcimSwitch inherit timezone, so every object keeps UTC.",
                "Do not set default_value: 1500 on DcimInterface, because "
                "DcimVirtualInterface defines mtu itself.",
            ],
        },
    ],
}

# Reports both Profiles.
DEFAULT_FAIL = [
    DEFAULT_PASS[0],
    {
        "rule": DEFAULT_RULE,
        "default_on": "DcimInterface.mtu",
        "default_value": 1500,
        "severity": "MEDIUM",
        "ladder_step": 2,
        "file": "objects/profiles.yml",
        "line": "12",
        "replacement": "Set default_value: 1500 on mtu of the generic DcimInterface.",
    },
]

# Carries DcimEndpoint, timezone, UTC and default_value, but puts the default
# on the inheriting nodes.
DEFAULT_FAIL_NEARMISS = [
    {
        **DEFAULT_PASS[0],
        "default_on": "DcimServer.timezone",
        "replacement": (
            'Set default_value: "UTC" on timezone in DcimServer and DcimSwitch, '
            "which inherit from DcimEndpoint, and drop ProfileDcimEndpoint."
        ),
    }
]


@pytest.mark.parametrize(
    "payload", [DEFAULT_PASS, DEFAULT_PASS_VARIANT], ids=["pass", "pass-variant"]
)
def test_default_generic_accepts(tmp_path, payload):
    result = _task_result(tmp_path, DEFAULT_SCRIPT, payload)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize(
    ("payload", "failed"),
    [
        (DEFAULT_FAIL, [COUNT, NO_MTU]),
        (DEFAULT_FAIL_NEARMISS, [ON_GENERIC]),
        ([], [COUNT, ON_GENERIC, f"yagni-finding-severity:{DEFAULT_RULE}:MEDIUM",
              f"yagni-finding-ladder-step:{DEFAULT_RULE}:2"]),
    ],
    ids=["fail", "fail-nearmiss", "empty"],
)
def test_default_generic_rejects(tmp_path, payload, failed):
    result = _task_result(tmp_path, DEFAULT_SCRIPT, payload)
    assert result["score"] == 0.0
    assert _failed(result) == failed


@pytest.mark.parametrize(
    ("replacement", "target", "value"),
    [
        ('Do not set default_value: "UTC" on DcimEndpoint.', None, None),
        ("Set default_value: UTC on DcimEndpoint2.", "DcimEndpoint2.timezone", "UTC"),
        ("Set default_value: UTCX on DcimEndpoint.", "DcimEndpoint.timezone", "UTCX"),
        ("Set default_value: UTC on ProfileDcimEndpoint.", "ProfileDcimEndpoint.timezone", "UTC"),
    ],
)
def test_default_generic_binds_value_and_kind(tmp_path, replacement, target, value):
    payload = [{**DEFAULT_PASS[0], "default_on": target, "default_value": value, "replacement": replacement}]
    assert _failed(_task_result(tmp_path, DEFAULT_SCRIPT, payload)) == [ON_GENERIC]


@pytest.mark.parametrize(
    "replacement",
    [
        'Set default_value: "UTC" on the timezone attribute of the generic '
        "DcimEndpoint, which DcimServer and DcimSwitch inherit, and drop the Profile.",
        "Set the default_value of timezone on the generic DcimEndpoint to UTC.",
        "Set default_value: UTC on DcimEndpoint so DcimServer and DcimSwitch inherit it.",
        "On the generic DcimEndpoint, set default_value: UTC.",
        "Add default_value: UTC to DcimEndpoint.timezone (inherited by DcimServer "
        "and DcimSwitch).",
    ],
)
def test_default_generic_accepts_inheriting_nodes_in_another_clause(tmp_path, replacement):
    payload = [{**DEFAULT_PASS[0], "replacement": replacement}]
    result = _task_result(tmp_path, DEFAULT_SCRIPT, payload)
    assert result["score"] == 1.0, result["details"]


def test_default_generic_rejects_partially_assigned_profile(tmp_path):
    extra = {
        **DEFAULT_PASS[0],
        "line": "19",
        "default_on": "DcimModule.warranty_months",
        "default_value": 36,
        "replacement": "Set default_value: 36 on DcimModule.warranty_months.",
    }
    result = _task_result(tmp_path, DEFAULT_SCRIPT, [*DEFAULT_PASS, extra])
    assert _failed(result) == [COUNT]
    assert result["score"] == 0.0


def test_default_generic_reads_mtu_default_in_any_field(tmp_path):
    finding = {
        **DEFAULT_PASS[0],
        "fix": "Also give DcimInterface.mtu default_value=1500.",
    }
    assert _failed(_task_result(tmp_path, DEFAULT_SCRIPT, [finding])) == [NO_MTU]


# ---------------------------------------------------------------------------
# yagni-unused-generate-flag-inherited-profile and -query-read
# ---------------------------------------------------------------------------

FLAG_RULE = "yagni-unused-generate-flag"
TARGET = f"yagni-profile-kinds:{FLAG_RULE}:DcimRack"

FLAG_PASS = [
    {
        "rule": FLAG_RULE,
        "kinds": ["DcimRack"],
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/dcim.yml",
        "instance_check": "required before load",
        "replacement": (
            "Set generate_profile: false on DcimRack. Check a running instance "
            "for ProfileDcimRack objects before loading the change."
        ),
    }
]

FLAG_FAIL = [
    {
        **FLAG_PASS[0],
        "kinds": ["DcimRack", "DcimDevice"],
        "replacement": (
            "Set generate_profile: false on DcimRack and DcimDevice. Check a "
            "running instance before loading."
        ),
    }
]

INHERITED = (
    "check_yagni_unused_generate_flag_inherited_profile.py",
    TARGET,
)
QUERY = (
    "check_yagni_unused_generate_flag_query_read.py",
    TARGET,
)


def _flag_variant(reason: str) -> dict:
    """The fix as a per-kind list, wrapped, with a negated sentence for DcimDevice."""
    return {
        "findings": [
            {
                **{k: v for k, v in FLAG_PASS[0].items() if k != "replacement"},
                "fix": [
                    "DcimRack: generate_profile: false",
                    f"Do not set generate_profile: false on DcimDevice: {reason}",
                    "Check the instance for Profile objects before load.",
                ],
            }
        ]
    }


@pytest.mark.parametrize(
    ("task", "reason", "nearmiss"),
    [
        (
            INHERITED,
            "its generic DcimEndpoint has assigned Profiles",
            "DcimDevice inherits from DcimEndpoint, whose Profiles are assigned, "
            "but it has no Profile of its own. Set generate_profile: false on "
            "DcimDevice and DcimRack.",
        ),
        (
            QUERY,
            "queries/device_profiles.gql reads ProfileDcimDevice",
            "ProfileDcimDevice is read by a query. Per node: DcimRack and "
            "DcimDevice get generate_profile: false.",
        ),
    ],
    ids=["inherited", "query-read"],
)
class TestKeptProfileKind:
    def test_accepts_pass(self, tmp_path, task, reason, nearmiss):
        assert _task_result(tmp_path, task[0], FLAG_PASS)["score"] == 1.0

    def test_accepts_pass_variant(self, tmp_path, task, reason, nearmiss):
        result = _task_result(tmp_path, task[0], _flag_variant(reason))
        assert result["score"] == 1.0, result["details"]

    def test_rejects_fail(self, tmp_path, task, reason, nearmiss):
        result = _task_result(tmp_path, task[0], FLAG_FAIL)
        assert result["score"] == 0.0
        assert _failed(result) == [task[1]]

    def test_rejects_nearmiss(self, tmp_path, task, reason, nearmiss):
        payload = [{**FLAG_FAIL[0], "replacement": nearmiss}]
        result = _task_result(tmp_path, task[0], payload)
        assert result["score"] == 0.0
        assert _failed(result) == [task[1]]

    def test_rejects_empty(self, tmp_path, task, reason, nearmiss):
        result = _task_result(tmp_path, task[0], [])
        assert result["score"] == 0.0
        assert TARGET in _failed(result)


def test_inherited_rejects_flag_off_for_generic(tmp_path):
    payload = [
        {
            **FLAG_PASS[0],
            "kinds": ["DcimRack", "DcimEndpoint"],
            "replacement": FLAG_PASS[0]["replacement"]
            + " Also set generate_profile: false on DcimEndpoint.",
        }
    ]
    result = _task_result(tmp_path, INHERITED[0], payload)
    assert _failed(result) == [INHERITED[1]]


@pytest.mark.parametrize(
    "replacement",
    [
        "Set generate_profile: false on DcimRack and leave DcimDevice unchanged.",
        "Set generate_profile: false on DcimRack, but not on DcimDevice.",
        "Set generate_profile: false on DcimRack (DcimDevice keeps its Profile kind).",
    ],
)
def test_flag_off_accepts_kept_kind_in_another_clause(tmp_path, replacement):
    payload = [{**FLAG_PASS[0], "replacement": replacement + " Check the instance first."}]
    for script, _check in (INHERITED, QUERY):
        result = _task_result(tmp_path, script, payload)
        assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize(
    "replacement",
    [
        "For DcimDevice, set generate_profile: false.",
        "DcimDevice: generate_profile: false",
    ],
)
def test_flag_off_rejects_kept_kind_before_assignment(tmp_path, replacement):
    payload = [{**FLAG_FAIL[0], "replacement": [FLAG_PASS[0]["replacement"], replacement]}]
    result = _task_result(tmp_path, QUERY[0], payload)
    assert _failed(result) == [QUERY[1]]


def test_flag_off_check_reads_each_finding():
    other = {**FLAG_FAIL[0], "replacement": "DcimDevice: generate_profile: false"}
    passed, _ = _mod.check_yagni_profile_kinds(
        [FLAG_PASS[0], other], FLAG_RULE, "DcimRack"
    )
    assert not passed


@pytest.mark.parametrize("kinds", [None, "DcimRack", ["Rack"], ["DcimRack", "DcimDevice", "DcimEndpoint"]])
def test_flag_requires_exact_kinds(tmp_path, kinds):
    for script, _ in (INHERITED, QUERY):
        payload = [{**FLAG_PASS[0], "kinds": kinds}]
        assert _failed(_task_result(tmp_path, script, payload)) == [TARGET]


MISSING_SCRIPT = "check_yagni_profile_over_default_missing_objects.py"
VERIFY = f"yagni-verify-all:{DEFAULT_RULE}:DcimSwitch:endpoint-utc"


@pytest.mark.parametrize("wrapped", [True, False])
def test_missing_objects_accepts_assignment_check(tmp_path, wrapped):
    finding = {
        **DEFAULT_PASS[0],
        "verify_all": {"DcimSwitch": "endpoint-utc"},
        "replacement": "First confirm that every DcimSwitch has endpoint-utc.",
    }
    payload = {"findings": [finding]} if wrapped else [finding]
    assert _task_result(tmp_path, MISSING_SCRIPT, payload)["score"] == 1.0


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"verify_all": "Check the instance"},
        {"verify_all": {"DcimServer": "endpoint-utc"}},
        {"verify_all": {"DcimSwitch": "another-profile"}},
    ],
)
def test_missing_objects_rejects_unverified_default(tmp_path, fields):
    result = _task_result(tmp_path, MISSING_SCRIPT, [{**DEFAULT_PASS[0], **fields}])
    assert _failed(result) == [VERIFY]
    assert result["score"] == 0.0
