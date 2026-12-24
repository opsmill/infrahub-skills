"""Four-fixture runs for every task grader of infrahub-managing-sync-configs.

Each task has a compliant answer, a compliant variant written the way the
check's traversal is most likely to miss, an obvious violation, and a near
miss that keeps the rule's vocabulary while breaking it. The task scripts run
as skillgrade runs them, from the fixture directory, so the test covers the
script and the library together.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADERS = _REPO_ROOT / "graders" / "managing-sync-configs"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "managing-sync-configs"

TASKS = {
    "identifiers-hfid": "check_identifiers_hfid.py",
    "rekey-review-fix": "check_rekey_review_fix.py",
}
CASES = [
    (task, fixture)
    for task in TASKS
    for fixture in ("pass", "pass-variant", "fail", "fail-nearmiss")
]


def _load_lib():
    spec = importlib.util.spec_from_file_location(
        "managing_sync_configs_lib", _GRADERS / "lib.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lib = _load_lib()


def _score(task: str, fixture: str) -> dict:
    proc = subprocess.run(
        [sys.executable, str(_GRADERS / TASKS[task])],
        cwd=_FIXTURES / task / fixture,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(proc.stdout)


@pytest.mark.parametrize(("task", "fixture"), CASES)
def test_fixture_scores(task: str, fixture: str) -> None:
    result = _score(task, fixture)
    if fixture.startswith("pass"):
        assert result["score"] == 1.0, result["details"]
    else:
        assert result["score"] < 1.0, (
            f"{task}/{fixture} passed: the check does not discriminate"
        )


def test_identifiers_duplicate_mapping_does_not_hide_a_missing_kind() -> None:
    schema = {
        "nodes": [
            {
                "namespace": "Location",
                "name": "Site",
                "human_friendly_id": ["name__value"],
            },
            {
                "namespace": "Network",
                "name": "Device",
                "human_friendly_id": ["name__value"],
            },
        ]
    }
    config = {
        "schema_mapping": [
            {"name": "LocationSite", "identifiers": ["name"]},
            {"name": "LocationSite", "identifiers": ["name"]},
        ]
    }
    ok, details = lib.check_identifiers_match_hfid({"config": config, "schema": schema})
    assert not ok
    assert "NetworkDevice" in details


def test_identifiers_hfid_inherited_from_first_generic_that_declares_one() -> None:
    hfids = lib.schema_hfids(
        lib.yaml.safe_load((_GRADERS / "data" / "netbox_schema.yml").read_text())
    )
    assert hfids == {"LocationSite": ["name"], "NetworkDevice": ["name", "location"]}


_PASS = _FIXTURES / "identifiers-hfid" / "pass" / "config.yml"
_SCHEMA = lib.yaml.safe_load((_GRADERS / "data" / "netbox_schema.yml").read_text())


def _checks(config: dict) -> dict[str, bool]:
    ctx = {"config": config, "schema": _SCHEMA}
    names = ("identifiers-match-hfid", "stable-id-is-a-field")
    return {name: lib.CHECKS[name](ctx)[0] for name in names}


def _device(config: dict) -> dict:
    return next(m for m in config["schema_mapping"] if m["name"] == "NetworkDevice")


def test_nearmiss_fails_only_on_the_unmapped_identifier() -> None:
    config, _ = lib.load_yaml_file(
        _FIXTURES / "identifiers-hfid" / "fail-nearmiss" / "config.yml"
    )
    assert _checks(config) == {
        "identifiers-match-hfid": False,
        "stable-id-is-a-field": True,
    }


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda d: d.pop("fields"), id="no fields at all"),
        pytest.param(
            lambda d: d["identifiers"].append("name"), id="duplicate identifier"
        ),
    ],
)
def test_identifiers_must_be_unique_and_mapped(mutate) -> None:
    config, _ = lib.load_yaml_file(_PASS)
    mutate(_device(config))
    assert _checks(config)["identifiers-match-hfid"] is False


def test_stable_id_check_fails_when_netbox_id_is_dropped_or_used_as_key() -> None:
    config, _ = lib.load_yaml_file(_PASS)
    site = next(m for m in config["schema_mapping"] if m["name"] == "LocationSite")
    site["fields"] = [f for f in site["fields"] if f["name"] != "netbox_id"]
    assert _checks(config)["stable-id-is-a-field"] is False

    config, _ = lib.load_yaml_file(_PASS)
    _device(config)["identifiers"].append("netbox_id")
    assert _checks(config)["stable-id-is-a-field"] is False


def _field(mapping: dict, name: str) -> dict:
    return next(f for f in mapping["fields"] if f["name"] == name)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            lambda f: (f.pop("mapping"), f.update(static=1)), id="static only"
        ),
        pytest.param(lambda f: f.update(static=1), id="static next to mapping"),
        pytest.param(lambda f: f.update(mapping=" "), id="blank mapping"),
    ],
)
def test_a_constant_is_not_a_field_mapped_from_the_source(change) -> None:
    """A static value replaces the source value, so it keeps no NetBox id and no key."""
    config, _ = lib.load_yaml_file(_PASS)
    change(_field(_device(config), "netbox_id"))
    assert _checks(config)["stable-id-is-a-field"] is False

    config, _ = lib.load_yaml_file(_PASS)
    change(_field(_device(config), "name"))
    assert _checks(config)["identifiers-match-hfid"] is False


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        pytest.param(
            "schema_mapping: [\n  - name: x\n", "does not parse", id="invalid YAML"
        ),
        pytest.param(b"\xff\xfe name: x", "cannot be read", id="not UTF-8"),
    ],
)
def test_an_unreadable_config_fails_every_check_with_the_reason(
    tmp_path: Path, content, reason: str
) -> None:
    path = tmp_path / "config.yml"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)
    proc = subprocess.run(
        [sys.executable, str(_GRADERS / TASKS["identifiers-hfid"])],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    result = json.loads(proc.stdout)
    assert result["score"] == 0.0
    assert all(reason in check["message"] for check in result["checks"]), result


# --------------------------------------------------------------------------
# Data check report
# --------------------------------------------------------------------------

# The data check has no eval task: see "When no task can score the rule" in
# dev/guidelines/rule-equals-test.md. These tests guard the check, not the prose.
_DATA_PASS = _FIXTURES / "data-check" / "pass" / "precheck.yml"


@pytest.mark.parametrize("fixture", ["pass", "pass-variant", "fail", "fail-nearmiss"])
def test_data_check_fixture_scores(fixture: str) -> None:
    result = lib.run_checks(["data-check"], _FIXTURES / "data-check" / fixture)
    assert (result["score"] == 1.0) is fixture.startswith("pass"), result["details"]


def _data_check(items) -> tuple[bool, str]:
    return lib.check_data_check_reports_every_problem(
        {"problems": items, "problems_error": ""}
    )


def test_data_check_nearmiss_fails_only_on_the_filtered_duplicate() -> None:
    items, _ = lib.load_problem_list(
        _FIXTURES / "data-check" / "fail-nearmiss" / "precheck.yml"
    )
    ok, msg = _data_check(items)
    assert not ok
    assert "reported although" in msg
    assert "ber1" in msg
    assert "not reported" not in msg


def test_data_check_obvious_fail_names_the_missing_problems() -> None:
    items, _ = lib.load_problem_list(_FIXTURES / "data-check" / "fail" / "precheck.yml")
    ok, msg = _data_check(items)
    assert not ok
    assert "not reported" in msg
    assert "RoleGeneric" in msg


@pytest.mark.parametrize("dropped", range(5))
def test_data_check_fails_when_any_problem_is_left_out(dropped: int) -> None:
    items, _ = lib.load_problem_list(_DATA_PASS)
    del items[dropped]
    ok, msg = _data_check(items)
    assert not ok
    assert "not reported" in msg


def test_data_check_fails_a_site_the_filter_drops() -> None:
    items, _ = lib.load_problem_list(_DATA_PASS)
    items.append({"kind": "LocationSite", "key": ["fra1"], "problem": "retired"})
    ok, msg = _data_check(items)
    assert not ok
    assert "'fra1'" in msg


def test_data_check_fails_a_key_of_the_device_name_alone() -> None:
    items, _ = lib.load_problem_list(_DATA_PASS)
    items.append({"kind": "InfraDevice", "key": ["core1", "par1"], "problem": "dup"})
    ok, msg = _data_check(items)
    assert not ok
    assert "'core1', 'par1'" in msg


def test_data_check_needs_the_destination_kind_not_the_source_resource() -> None:
    items, _ = lib.load_problem_list(_DATA_PASS)
    items[0]["kind"] = "ipam.roles"
    ok, msg = _data_check(items)
    assert not ok
    assert "RoleGeneric" in msg


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        pytest.param(None, "not found", id="no file"),
        pytest.param("", "does not parse", id="empty file"),
        pytest.param("[]\n", "lists no problem", id="empty list"),
        pytest.param(
            "- {kind: RoleGeneric, problem: duplicate}\n",
            "lists no problem",
            id="no key",
        ),
    ],
)
def test_data_check_fails_an_empty_or_missing_report(
    tmp_path: Path, content, reason: str
) -> None:
    if content is not None:
        (tmp_path / "precheck.yml").write_text(content)
    result = lib.run_checks(["data-check"], tmp_path)
    assert result["score"] == 0.0
    assert reason in result["checks"][0]["message"], result


# --------------------------------------------------------------------------
# The snippets the skill ships, run as a reader would copy them
# --------------------------------------------------------------------------

_SKILL = _REPO_ROOT / "skills" / "infrahub-managing-sync-configs"


def _fence_after(path: Path, heading: str, lang: str) -> str:
    """The first ```<lang> block after `heading` in `path`."""
    text = path.read_text()
    after = text[text.index(heading) :]
    start = after.index(f"```{lang}\n") + len(f"```{lang}\n")
    return after[start : after.index("\n```", start)]


def test_reference_example_maps_every_referenced_kind() -> None:
    """The source adapter resolves a reference among the records it loaded."""
    config = lib.yaml.safe_load(
        _fence_after(_SKILL / "reference.md", "## Config keys on main", "yaml")
    )
    mapped = {entry["name"] for entry in config["schema_mapping"]}
    referenced = {
        field["reference"]
        for entry in config["schema_mapping"]
        for field in entry.get("fields", [])
        if field.get("reference")
    }
    assert referenced, "the example shows no reference"
    assert referenced <= mapped, (
        f"referenced kinds with no entry: {referenced - mapped}"
    )


def _check_target_script() -> str:
    block = _fence_after(_SKILL / "reference.md", "## Live validation commands", "bash")
    start = block.index("<<'EOF'\n") + len("<<'EOF'\n")
    return block[start : block.index("\nEOF", start)]


def _run_check_target(
    tmp_path: Path, destination: dict, address: str | None = None
) -> subprocess.CompletedProcess:
    run = tmp_path / "config.run.yml"
    run.write_text(lib.yaml.safe_dump({"name": "p", "destination": destination}))
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("INFRAHUB_ADDRESS", "INFRAHUB_URL")
    }
    if address is not None:
        env["INFRAHUB_ADDRESS"] = address
    return subprocess.run(
        [sys.executable, "-", str(run)],
        input=_check_target_script(),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_check_target_passes_an_infrahub_destination_with_a_branch(
    tmp_path: Path,
) -> None:
    proc = _run_check_target(
        tmp_path,
        {
            "name": "infrahub",
            "settings": {"url": "http://localhost:8000", "branch": "test"},
        },
    )
    assert proc.returncode == 0, proc.stderr


def test_check_target_stops_on_a_destination_other_than_infrahub(
    tmp_path: Path,
) -> None:
    """examples/infrahub_to_peering-manager: sync would PATCH Peering Manager."""
    proc = _run_check_target(
        tmp_path,
        {
            "name": "peeringmanager",
            "settings": {"url": "https://demo.peering-manager.net", "branch": "test"},
        },
    )
    assert proc.returncode != 0
    assert "not infrahub" in proc.stderr


_REMOTE = {"name": "infrahub", "settings": {"url": "https://infrahub.example.net", "branch": "test"}}


def test_check_target_stops_when_infrahubctl_would_use_its_default_address(
    tmp_path: Path,
) -> None:
    """With INFRAHUB_ADDRESS unset, infrahubctl creates the branch on
    http://localhost:8000 (the SDK default) while sync uses the config url."""
    proc = _run_check_target(tmp_path, _REMOTE)
    assert proc.returncode != 0
    assert "INFRAHUB_ADDRESS is not set" in proc.stderr


def test_check_target_passes_a_remote_url_with_the_address_set(tmp_path: Path) -> None:
    proc = _run_check_target(tmp_path, _REMOTE, address="https://infrahub.example.net/")
    assert proc.returncode == 0, proc.stderr


def _precheck():
    code = _fence_after(
        _SKILL / "rules" / "mapping-identifiers-match-hfid.md",
        "### Data check before the first run",
        "python",
    )
    namespace: dict = {}
    exec(compile(code, "precheck", "exec"), namespace)  # noqa: S102
    return namespace["precheck"]


def _role_entry(mapping: list[str], kind: str = "RoleGeneric") -> dict:
    return {
        "kind": kind,
        "identifiers": ["name"],
        "records": [{"name": name} for name in mapping],
    }


def test_precheck_pools_keys_of_entries_that_map_to_one_kind() -> None:
    """Nautobot v1: device roles and rack roles both map to RoleGeneric."""
    report = _precheck()(
        [_role_entry(["Device", "Edge"]), _role_entry(["Device", "Rack"])], {}
    )
    assert report["duplicate_identifiers"] == [("RoleGeneric", "Device")]


def test_precheck_keeps_keys_of_different_kinds_apart() -> None:
    report = _precheck()(
        [_role_entry(["Device"]), _role_entry(["Device"], kind="BuiltinTag")], {}
    )
    assert report["duplicate_identifiers"] == []


def test_precheck_on_the_export_finds_the_problems_the_data_check_grades() -> None:
    """The rule's snippet and the data check agree on the Nautobot export."""
    export = json.loads((_GRADERS / "data" / "nautobot_export.json").read_text())
    sites = [s for s in export["dcim.sites"] if s["status"] == "active"]
    roles = ("dcim.device_roles", "dcim.rack_roles", "ipam.roles")
    entries = [
        {"kind": "RoleGeneric", "identifiers": ["name"], "records": export[r]}
        for r in roles
    ]
    entries.append({"kind": "LocationSite", "identifiers": ["name"], "records": sites})
    entries.append(
        {
            "kind": "InfraDevice",
            "identifiers": ["name", "location"],
            "records": [
                {"name": d["name"], "location": d["site"]}
                for d in export["dcim.devices"]
            ],
            "references": {"location": ("LocationSite", True)},
        }
    )
    report = _precheck()(entries, {"LocationSite": {s["name"] for s in sites}})
    found = {(k, tuple(sorted(j.split("__")))) for k, j in report["duplicate_identifiers"]}
    found |= {(k, ("",)) for k, _ in report["empty_identifiers"]}
    found |= {(k, tuple(sorted(key))) for k, key, *_ in report["missing_peers"]}
    assert found == lib._DATA_PROBLEMS


def test_precheck_checks_each_peer_of_a_many_valued_relationship() -> None:
    """Peering Manager routing policies: bgp_communities holds a list."""
    entry = {
        "kind": "InfraRoutingPolicy",
        "identifiers": ["name"],
        "records": [
            {"name": "export-a", "bgp_communities": ["blue", "missing"]},
            {"name": "export-b", "bgp_communities": []},
        ],
        "references": {"bgp_communities": ("InfraBGPCommunity", False)},
    }
    report = _precheck()([entry], {"InfraBGPCommunity": {"blue"}})
    assert report["missing_peers"] == [
        ("InfraRoutingPolicy", ("export-a",), "bgp_communities", "missing")
    ]
    assert report["empty_references"] == []


def test_precheck_reports_a_required_peer_that_is_empty_or_missing() -> None:
    entry = {
        "kind": "LocationRoom",
        "identifiers": ["name"],
        "records": [
            {"name": "r1", "parent": "s1"},
            {"name": "r2", "parent": " "},
            {"name": "r3", "parent": "s9"},
        ],
        "references": {"parent": ("LocationSite", True)},
    }
    report = _precheck()([entry], {"LocationSite": {"s1"}})
    assert report["empty_references"] == [("LocationRoom", ("r2",), "parent")]
    assert report["missing_peers"] == [("LocationRoom", ("r3",), "parent", "s9")]


# Each rekey-review-fix violation fails the check named for it, and only that one.
REKEY_FAILS = {
    "fail": {"rekey-identifiers-match-hfid", "rekey-stable-key-required"},
    "fail-nearmiss": {"rekey-stable-key-required"},
    "fail-nearmiss-identifiers": {"rekey-identifiers-match-hfid"},
}


@pytest.mark.parametrize("fixture", list(REKEY_FAILS))
def test_rekey_fails_only_its_checks(fixture: str) -> None:
    result = _score("rekey-review-fix", fixture)
    failed = {c["name"] for c in result["checks"] if not c["passed"]}
    assert failed == REKEY_FAILS[fixture], result["details"]


def test_overlay_keeps_unlisted_attributes_and_drops_absent_ones() -> None:
    base = {
        "nodes": [
            {
                "namespace": "Itam",
                "name": "Application",
                "attributes": [
                    {"name": "app_id", "kind": "Text"},
                    {"name": "lifecycle", "kind": "Text"},
                ],
            }
        ]
    }
    change = {
        "nodes": [
            {
                "namespace": "Itam",
                "name": "Application",
                "attributes": [{"name": "lifecycle", "state": "absent"}],
            }
        ]
    }
    merged = lib.overlay_schema(base, change)
    names = [a["name"] for a in merged["nodes"][0]["attributes"]]
    assert names == ["app_id"]
