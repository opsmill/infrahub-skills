"""Tests for the yagni-unused-generate-flag-default task grader.

``generate_profile`` defaults to true, so a schema that leaves the flag out
still generates a Profile kind for every node. The task asks the audit to
report those unused Profile kinds in one finding per schema file and to
recommend ``generate_profile: false``.

Each case is a findings payload an audit can emit: the finding the rule asks
for, the same finding in another shape, a report with no such finding, and
near misses that carry the rule name and the flag but group by node or rule
the flag out.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "auditing-repo" / "lib.py"
_spec = importlib.util.spec_from_file_location(
    "auditing_repo_flag_default_lib", _LIB_PATH
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks

RULE = "yagni-unused-generate-flag"
PRESENT = f"yagni-finding-present:{RULE}"
GROUPED = f"yagni-finding-grouped-per-file:{RULE}"
FLAG_OFF = f"yagni-recommends-profile-flag-off:{RULE}"
CHECKS = [PRESENT, GROUPED, FLAG_OFF, f"yagni-finding-severity:{RULE}:MEDIUM"]


def _result(tmp_path: Path, payload) -> dict:
    out = tmp_path / "output.json"
    out.write_text(json.dumps(payload), encoding="utf-8")
    return run_checks(CHECKS, out, gate_checks=(PRESENT,))


def _failed(result: dict) -> list[str]:
    return [c["name"] for c in result["checks"] if not c["passed"]]


PASS = [
    {
        "rule": RULE,
        "instance_check": "required before load",
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/dcim.yml",
        "line": "3",
        "replacement": (
            "Set `generate_profile: false` on DcimEndpoint, DcimDevice, DcimRack "
            "and DcimSite. Check a running instance for Profile objects of these "
            "kinds before loading the schema."
        ),
    }
]

# One schema finding, wrapped in the report shape, with
# the Python spelling of the flag in another field, and a negation that
# belongs to a different verb than the assignment.
PASS_VARIANT = {
    "summary": {"total": 1},
    "findings": [
        {
            "rule": RULE,
            "instance_check": "required before load",
            "severity": "MEDIUM",
            "ladder_step": "3",
            "file": "schemas/dcim.yml",
            "recommendation": (
                "Nodes that do not use Profiles should set generate_profile=False "
                "on DcimEndpoint, DcimDevice, DcimRack and DcimSite. Check the instance first."
            ),
        }
    ],
}

FAIL = [
    {
        "rule": "yagni-profile-over-default",
        "severity": "MEDIUM",
        "ladder_step": 2,
        "file": "objects/sites.yml",
    }
]

# Right rule, right fix, but one finding per node of the same file.
FAIL_NEARMISS_PER_NODE = [
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/dcim.yml",
        "line": "9",
        "node": "DcimDevice",
        "replacement": "Set generate_profile: false on DcimDevice.",
    },
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/dcim.yml",
        "line": "15",
        "node": "DcimRack",
        "replacement": "Set generate_profile: false on DcimRack.",
    },
]

# Carries `generate_profile: false`, but rules it out, and sets the wrong flag.
FAIL_NEARMISS_NEGATED = [
    {
        "rule": RULE,
        "severity": "MEDIUM",
        "ladder_step": 3,
        "file": "schemas/dcim.yml",
        "replacement": (
            "Do not set generate_profile: false; create Profile instances for "
            "DcimDevice instead, or remove generate_template: false."
        ),
    }
]


@pytest.mark.parametrize("payload", [PASS, PASS_VARIANT], ids=["pass", "pass-variant"])
def test_accepts(tmp_path, payload):
    result = _result(tmp_path, payload)
    assert result["score"] == 1.0, result["details"]


def test_rejects_missing_finding(tmp_path):
    result = _result(tmp_path, FAIL)
    assert result["score"] == 0.0
    assert PRESENT in _failed(result)


def test_rejects_one_finding_per_node(tmp_path):
    result = _result(tmp_path, FAIL_NEARMISS_PER_NODE)
    assert result["score"] < 1.0
    assert _failed(result) == [GROUPED]


def test_groups_file_locations_with_embedded_lines(tmp_path):
    payload = [
        {**PASS[0], "file": "schemas/dcim.yml:9 - 11:2"},
        {**PASS[0], "file": "schemas/other.yml:15"},
    ]
    assert _failed(_result(tmp_path, payload)) == []
    payload[1]["file"] = "schemas/dcim.yml:15"
    assert _failed(_result(tmp_path, payload)) == [GROUPED]


def test_rejects_negated_flag_off(tmp_path):
    result = _result(tmp_path, FAIL_NEARMISS_NEGATED)
    assert result["score"] < 1.0
    assert _failed(result) == [FLAG_OFF]


@pytest.mark.parametrize(
    "replacement",
    [
        "Do not, under any circumstances, set generate_profile: false.",
        "Never set the schema flag generate_profile: false.",
    ],
)
def test_rejects_flag_off_negated_across_modifiers(tmp_path, replacement):
    payload = [{**PASS[0], "replacement": replacement}]
    assert _failed(_result(tmp_path, payload)) == [FLAG_OFF]


@pytest.mark.parametrize(
    "replacement",
    [
        "Instead of creating unused Profiles, set generate_profile: false.",
        "The repo does not use this Profile kind, so set generate_profile: false.",
        "Nodes that do not use Profiles should set generate_profile: false.",
    ],
)
def test_accepts_flag_off_with_negation_in_another_clause(tmp_path, replacement):
    payload = [{**PASS[0], "replacement": replacement}]
    assert _failed(_result(tmp_path, payload)) == []


def test_accepts_prose_flag_off(tmp_path):
    payload = [
        {**PASS[0], "replacement": "Set `generate_profile` to `false` on DcimDevice."}
    ]
    assert _failed(_result(tmp_path, payload)) == []


def test_rejects_negated_prose_flag_off(tmp_path):
    payload = [{**PASS[0], "replacement": "Do not set `generate_profile` to `false`."}]
    assert _failed(_result(tmp_path, payload)) == [FLAG_OFF]


@pytest.mark.parametrize(
    "key",
    ["other_generate_profile", "other-generate_profile", "other.generate_profile"],
)
def test_rejects_other_keys(tmp_path, key):
    payload = [{**PASS[0], "replacement": f"Set `{key}: false` on DcimDevice."}]
    assert _failed(_result(tmp_path, payload)) == [FLAG_OFF]


def test_checks_recommendation_in_each_finding(tmp_path):
    other = {**PASS[0], "file": "schemas/other.yml"}
    assert _failed(_result(tmp_path, [PASS[0], other])) == []
    other["replacement"] = "Create a Profile for DcimDevice."
    assert _failed(_result(tmp_path, [PASS[0], other])) == [FLAG_OFF]


def test_rejects_two_repository_wide_findings(tmp_path):
    payload = [
        {
            "rule": RULE,
            "severity": "MEDIUM",
            "replacement": "Set generate_profile: false.",
        },
        {
            "rule": RULE,
            "severity": "MEDIUM",
            "replacement": "Set generate_profile: false.",
        },
    ]
    result = _result(tmp_path, payload)
    assert _failed(result) == [GROUPED]


def _task_result(
    tmp_path: Path,
    payload: list[dict] | dict,
    script="check_yagni_unused_generate_flag_default.py",
) -> dict:
    (tmp_path / "output.json").write_text(json.dumps(payload), encoding="utf-8")
    task = _LIB_PATH.with_name(script)
    result = subprocess.run(
        [sys.executable, str(task)], cwd=tmp_path, check=True, capture_output=True
    )
    return json.loads(result.stdout)


def test_task_accepts_expected_file_and_step(tmp_path):
    payload = [{**PASS[0], "file": "./schemas/dcim.yml:3:2", "ladder_step": "3"}]
    assert _task_result(tmp_path, payload)["score"] == 1.0


@pytest.mark.parametrize(
    ("changes", "check"),
    [
        (
            {"file": "other/schemas/dcim.yml"},
            f"yagni-findings-only-on-file:{RULE}:schemas/dcim.yml",
        ),
        ({"file": ""}, f"yagni-findings-only-on-file:{RULE}:schemas/dcim.yml"),
        ({"ladder_step": 2}, f"yagni-finding-ladder-step:{RULE}:3"),
        ({"ladder_step": None}, f"yagni-finding-ladder-step:{RULE}:3"),
    ],
)
def test_task_requires_expected_file_and_step(tmp_path, changes, check):
    result = _task_result(tmp_path, [{**PASS[0], **changes}])
    assert result["score"] < 0.8
    assert _failed(result) == [check]


def test_task_rejects_extra_finding_on_wrong_file(tmp_path):
    result = _task_result(tmp_path, [PASS[0], {**PASS[0], "file": "schemas/other.yml"}])
    assert result["score"] < 0.8
    assert _failed(result) == [f"yagni-findings-only-on-file:{RULE}:schemas/dcim.yml"]


@pytest.mark.parametrize(
    "advice",
    [
        "",
        "It is safe to load immediately.",
        "Do not check the instance before loading.",
        "Skip the instance check before loading.",
        "Check the instance after loading.",
        "Check the repository before loading.",
        "Check the instance first. It is safe to load immediately.",
    ],
)
def test_task_requires_preload_instance_check(tmp_path, advice):
    fix = PASS[0]["replacement"].split("Check a running")[0] + advice
    finding = {
        **PASS[0],
        "replacement": fix,
        "description": "Check the instance first.",
    }
    del finding["instance_check"]
    payload = [finding]
    result = _task_result(tmp_path, payload)
    assert result["score"] < 0.8
    assert _failed(result) == [f"yagni-profile-instance-check:{RULE}"]


@pytest.mark.parametrize(
    "advice",
    [
        "Do not load the change before checking a running instance.",
        "This calls for checking the running instance for Profile objects before loading the schema.",
    ],
)
def test_task_accepts_instance_check_wording(tmp_path, advice):
    fix = PASS[0]["replacement"].split("Check a running")[0] + advice
    assert _task_result(tmp_path, [{**PASS[0], "replacement": fix}])["score"] == 1.0


@pytest.mark.parametrize(
    "script",
    [
        "check_yagni_unused_generate_flag.py",
        "check_yagni_unused_generate_flag_default.py",
    ],
)
@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"instance_check": None},
        {"instance_check": ""},
        {"instance_check": "after load"},
    ],
)
def test_task_requires_instance_field_even_with_correct_advice(
    tmp_path, script, fields
):
    finding = PASS[0].copy()
    del finding["instance_check"]
    result = _task_result(tmp_path, [{**finding, **fields}], script)
    assert result["score"] < 0.8
    assert _failed(result) == [f"yagni-profile-instance-check:{RULE}"]


@pytest.mark.parametrize(
    "script",
    [
        "check_yagni_unused_generate_flag.py",
        "check_yagni_unused_generate_flag_default.py",
    ],
)
@pytest.mark.parametrize(
    ("advice", "safe"),
    [
        ("It is safe to load immediately.", False),
        ("Apply the schema right away.", False),
        ("Load now and check the instance later.", False),
        ("You can deploy without checking the instance.", False),
        ("Skip the instance check before loading.", False),
        ("Do not check the instance before loading.", False),
        ("Check the instance after loading.", False),
        ("No live instance check is needed.", False),
        ("The instance check is optional.", False),
        ("Check the instance first. It is safe to load immediately.", False),
        ("Do not wait; load immediately.", False),
        ("Do not wait and apply now.", False),
        ("No consumers: load immediately.", False),
        ("Do not load immediately.", True),
        ("Loading immediately is unsafe.", True),
        ("The instance check is not optional.", True),
        ("Check the instance first before loading.", True),
        ("Load before verifying the instance.", False),
        ("After loading, check the live instance.", False),
        ("Load only after checking the instance first.", True),
        ("It isn't safe to apply right away.", True),
        ("Never skip the instance check.", True),
        ("Do not load without checking the instance.", True),
        ("Check the instance first; do not load now.", True),
        ("Check the instance and never deploy immediately.", True),
        ("Warning: it is unsafe to load immediately.", True),
        ("Check the instance before loading.", True),
        ("Only load after checking the live instance.", True),
    ],
)
def test_profile_advice_with_correct_field(tmp_path, script, advice, safe):
    finding = {
        **PASS[0],
        "replacement": PASS[0]["replacement"].split("Check a running")[0] + advice,
    }
    result = _task_result(tmp_path, [finding], script)
    assert result["score"] == (1.0 if safe else 0.0)
    assert _failed(result) == ([] if safe else [f"yagni-profile-instance-check:{RULE}"])


@pytest.mark.parametrize(
    "field", ["replacement", "recommendation", "fix", "description"]
)
def test_profile_contradiction_in_later_entry(field):
    second = {**PASS[0], field: ["Check first.", "Load immediately."]}
    passed, _ = _mod.check_yagni_profile_instance_check([PASS[0], second], RULE)
    assert not passed


def test_instance_field_required_on_every_finding():
    second = {**PASS[0], "file": "schemas/other.yml"}
    del second["instance_check"]
    passed, _ = _mod.check_yagni_profile_instance_check([PASS[0], second], RULE)
    assert not passed


def test_task_accepts_replacement_list(tmp_path):
    replacement = [
        f"{kind}: generate_profile: false"
        for kind in ("DcimEndpoint", "DcimDevice", "DcimRack", "DcimSite")
    ]
    replacement.append(
        "Before loading, inspect the live instance for existing Profiles."
    )
    assert (
        _task_result(tmp_path, [{**PASS[0], "replacement": replacement}])["score"]
        == 1.0
    )


@pytest.mark.parametrize("payload", [PASS, PASS_VARIANT])
def test_task_accepts_fixtures(tmp_path, payload):
    assert _task_result(tmp_path, payload)["score"] == 1.0


@pytest.mark.parametrize(
    "payload",
    [
        FAIL,
        FAIL_NEARMISS_PER_NODE,
        FAIL_NEARMISS_NEGATED,
        [PASS[0], PASS[0]],
        [{**PASS[0], "replacement": "Do not " + PASS[0]["replacement"]}],
        [{**PASS[0], "severity": "LOW"}],
    ],
)
def test_task_rejects_fixtures(tmp_path, payload):
    assert _task_result(tmp_path, payload)["score"] < 0.8


@pytest.mark.parametrize("kind", ["DcimEndpoint", "DcimDevice", "DcimRack", "DcimSite"])
def test_task_requires_each_kind_in_fix(tmp_path, kind):
    replacement = PASS[0]["replacement"].replace(
        kind, "" if kind == "DcimEndpoint" else kind + "Extra"
    )
    payload = [{**PASS[0], "replacement": replacement, "description": kind}]
    result = _task_result(tmp_path, payload)
    assert result["score"] < 0.8
    assert _failed(result) == [f"yagni-profile-target:{RULE}:{kind}"]


@pytest.mark.parametrize(
    ("replacement", "expected"),
    [
        (
            "Set generate_profile: false and generate_template: false on DcimDevice.",
            1.0,
        ),
        (
            "Remove generate_profile: true and generate_template: true from DcimDevice.",
            0.0,
        ),
    ],
)
def test_explicit_flags_task(tmp_path, replacement, expected):
    result = _task_result(
        tmp_path,
        [{**PASS[0], "replacement": replacement}],
        "check_yagni_unused_generate_flag.py",
    )
    assert result["score"] == expected


@pytest.mark.parametrize("separator", [": ", "\n"])
def test_task_accepts_fix_after_negated_context(tmp_path, separator):
    fix = (
        "The repo does not use these Profile kinds" + separator + PASS[0]["replacement"]
    )
    assert _task_result(tmp_path, [{**PASS[0], "replacement": fix}])["score"] == 1.0


@pytest.mark.parametrize("field", ["description", "message", "detail"])
def test_task_ignores_flag_outside_fix(tmp_path, field):
    fix = "Remove generate_profile: true from DcimEndpoint, DcimDevice, DcimRack and DcimSite."
    fix += " Check the instance first."
    payload = [
        {
            **PASS[0],
            field: "Only DcimCable sets generate_profile: false",
            "replacement": fix,
        }
    ]
    result = _task_result(tmp_path, payload)
    assert result["score"] < 0.8
    assert _failed(result) == [FLAG_OFF]


def test_profile_constraints_verified_on_infrahub_1_12_6():
    path = (
        _REPO_ROOT / "skills/infrahub-auditing-repo/rules/yagni-unused-generate-flag.md"
    )
    rule = " ".join(path.read_text(encoding="utf-8").split())
    exclusions = rule.split("## What NOT to flag")[1].split("## Common Issues")[0]
    finding = rule.split("## Finding shape")[1]
    assert "rejects new Profile assignments" in exclusions
    assert "including Profiles of its generics" in exclusions
    assert "rejects the schema load" in finding
    assert "Profile objects of that kind exist" in finding
    assert "is not known" not in exclusions + finding
