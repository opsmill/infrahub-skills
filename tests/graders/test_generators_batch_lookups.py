"""Tests for the batch lookup checks of graders/managing-generators/lib.py.

The checks run the answer's generator in the Bubblewrap runner against a
stub client and grade what the client recorded, one result per claim of
``patterns-hydration.md`` § "Lookups outside the response" (#352). Each
wrong fixture is built from ``compliant.py.txt`` by one change and must fail
its own claim and no other.
"""

import importlib.util
import os
import shutil
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "managing-generators" / "lib.py"
_spec = importlib.util.spec_from_file_location(
    "managing_generators_batch_lookups_lib", _LIB_PATH
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

_FIXTURES = Path(__file__).parent / "fixtures" / "managing-generators" / "batch-lookups"

# Assertion name, and a word its failure message must contain.
CLAIMS = {
    "batch-lookups-batched-reads": "per controller",
    "batch-lookups-index-by-id": "row.device.id",
    "batch-lookups-pool-once": "CoreIPPrefixPool",
    "batch-lookups-populate-store": "populate_store=False",
    "batch-lookups-only-fields": "only",
    "batch-lookups-identifier": "identifier",
    "batch-lookups-reuse-prefix": "IpamPrefix",
    "batch-lookups-save-on-change": "save",
    "batch-lookups-track-unchanged": "add_related_nodes",
}

COMPLIANT = [
    "compliant",
    "compliant_variant",
    "compliant_appended_ids",
    "compliant_chunked",
    "compliant_deferred_saves",
    "compliant_setdefault",
]

VIOLATING = {
    "violating": "batch-lookups-batched-reads",
    "violating_near_miss": "batch-lookups-index-by-id",
    "violating_scan": "batch-lookups-index-by-id",
    "violating_pool_in_loop": "batch-lookups-pool-once",
    "violating_store": "batch-lookups-populate-store",
    "violating_only_fields": "batch-lookups-only-fields",
    "violating_identifier": "batch-lookups-identifier",
    "violating_reread": "batch-lookups-reuse-prefix",
    "violating_save_always": "batch-lookups-save-on-change",
    "violating_tracking": "batch-lookups-track-unchanged",
}


def test_every_claim_is_registered():
    missing = [name for name in CLAIMS if name not in _mod.CHECKS]
    assert not missing, f"batch lookup checks not registered in CHECKS: {missing}"


def test_every_claim_has_a_violating_fixture():
    assert set(VIOLATING.values()) == set(CLAIMS)


@pytest.fixture(scope="module")
def batch_runner():
    require = getattr(_mod, "_require_batch_lookup_runner", None)
    if require is None:
        pytest.fail(
            "graders/managing-generators/lib.py has no _require_batch_lookup_runner"
        )
    try:
        require()
    except SystemExit as exc:
        if "CI" in os.environ:
            pytest.fail(str(exc))
        pytest.skip(str(exc))


def _grade(tmp_path: Path, fixture: str) -> dict[str, tuple[bool, str]]:
    path = tmp_path / "output.py"
    shutil.copyfile(_FIXTURES / f"{fixture}.py.txt", path)
    result = _mod.run_checks(list(CLAIMS), path)
    return {
        entry["name"]: (entry["passed"], entry["message"]) for entry in result["checks"]
    }


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize("fixture", COMPLIANT)
def test_compliant_passes_every_claim(tmp_path, fixture):
    results = _grade(tmp_path, fixture)
    failed = {name: msg for name, (ok, msg) in results.items() if not ok}
    assert not failed, failed


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize(("fixture", "claim"), sorted(VIOLATING.items()))
def test_violating_fails_only_its_claim(tmp_path, fixture, claim):
    results = _grade(tmp_path, fixture)
    failed = {name for name, (ok, _) in results.items() if not ok}
    assert failed == {claim}, {name: results[name][1] for name in failed | {claim}}
    assert CLAIMS[claim] in results[claim][1], results[claim][1]


def _grade_source(tmp_path: Path, source: str) -> dict[str, tuple[bool, str]]:
    path = tmp_path / "output.py"
    path.write_text(source, encoding="utf-8")
    result = _mod.run_checks(list(CLAIMS), path)
    return {
        entry["name"]: (entry["passed"], entry["message"]) for entry in result["checks"]
    }


def _compliant() -> str:
    return (_FIXTURES / "compliant.py.txt").read_text(encoding="utf-8")


@pytest.mark.usefixtures("batch_runner")
def test_network_filter_without_device_ids_passes(tmp_path):
    # Filtering by the network alone returns rows of devices outside the
    # controllers too; the index by device ID still picks each controller's row.
    source = _compliant().replace("            device__ids=controller_ids,\n", "")
    results = _grade_source(tmp_path, source)
    assert all(ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize("fixture", ["compliant", "compliant_setdefault"])
def test_device_filter_without_network_fails_identifier(tmp_path, fixture):
    # Without the network filter each controller has a row on another network, and
    # the index may keep that row: the allocation then uses the wrong ID.
    source = (
        (_FIXTURES / f"{fixture}.py.txt")
        .read_text()
        .replace("            network__ids=[network_id],\n", "")
    )
    results = _grade_source(tmp_path, source)
    failed = {name for name, (ok, _) in results.items() if not ok}
    assert failed == {"batch-lookups-identifier"}, results


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize(("chunk", "passes"), [(20, True), (19, False)])
def test_batched_reads_boundary(tmp_path, chunk, passes):
    # 400 controllers: at most one read per 20 controllers.
    source = (
        (_FIXTURES / "compliant_chunked.py.txt")
        .read_text(encoding="utf-8")
        .replace("200", str(chunk))
    )
    ok, message = _grade_source(tmp_path, source)["batch-lookups-batched-reads"]
    assert ok is passes, message


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize("operation", ["socket.socket()", "os.fork()"])
def test_runner_denies_network_and_processes(tmp_path, operation):
    source = _compliant().replace(
        "        network = data",
        f"        import os, socket\n        {operation}\n        network = data",
    )
    results = _grade_source(tmp_path, source)
    assert all(not ok and "terminated" in msg for ok, msg in results.values()), results


@pytest.mark.usefixtures("batch_runner")
def test_runner_hides_the_host(tmp_path, monkeypatch):
    canary = tmp_path / "host"
    canary.write_text("host", encoding="utf-8")
    monkeypatch.setenv("BATCH_CANARY", "host")
    probe = (
        "        import os\n"
        "        assert 'BATCH_CANARY' not in os.environ\n"
        f"        assert not os.path.exists({str(canary)!r})\n"
        "        assert not os.path.exists('/proc')\n"
        "        assert not os.path.exists('/etc/passwd')\n"
    )
    results = _grade_source(
        tmp_path,
        _compliant().replace(
            "        network = data", probe + "        network = data"
        ),
    )
    assert all(ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
def test_generator_error_fails_every_claim(tmp_path):
    source = _compliant().replace(
        "        network = data",
        "        raise RuntimeError('boom')\n        network = data",
    )
    results = _grade_source(tmp_path, source)
    assert all(not ok and "RuntimeError" in msg for ok, msg in results.values()), (
        results
    )


def test_no_fallback_without_bubblewrap(monkeypatch, tmp_path):
    def missing(command, **kwargs):
        assert command[0] == "/usr/bin/bwrap"
        raise FileNotFoundError

    monkeypatch.setattr(_mod.subprocess, "run", missing)
    monkeypatch.setattr(_mod, "_batch_lookup_verdicts", {})
    _mod._require_batch_lookup_runner.cache_clear()
    path = tmp_path / "output.py"
    path.write_text(_compliant(), encoding="utf-8")
    try:
        with pytest.raises(SystemExit, match="/usr/bin/bwrap"):
            _mod.run_checks(list(CLAIMS), path)
    finally:
        _mod._require_batch_lookup_runner.cache_clear()


@pytest.mark.usefixtures("batch_runner")
def test_tracking_opted_out_fails_track_unchanged(tmp_path):
    # add_related_nodes(..., update_group_context=False) tracks nothing.
    source = _compliant().replace(
        "add_related_nodes(ids=[prefix.id])",
        "add_related_nodes(ids=[prefix.id], update_group_context=False)",
    )
    results = _grade_source(tmp_path, source)
    failed = {name for name, (ok, _) in results.items() if not ok}
    assert failed == {"batch-lookups-track-unchanged"}, results


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize(
    "variant",
    ["base-class", "own-init", "branch-name"],
)
def test_generator_shapes_the_sdk_supports(tmp_path, variant):
    source = _compliant()
    if variant == "base-class":
        source = source.replace(
            "class WirelessSubnetGenerator(InfrahubGenerator):",
            "class RolloutBase(InfrahubGenerator):\n"
            "    async def generate(self, data: dict) -> None:\n"
            "        raise NotImplementedError\n\n\n"
            "class WirelessSubnetGenerator(RolloutBase):",
        )
    elif variant == "own-init":
        source = source.replace(
            "    async def generate(self, data: dict) -> None:\n",
            "    def __init__(self, *args, **kwargs):\n"
            "        super().__init__(*args, **kwargs)\n"
            "        self._pool_name = POOL_NAME\n\n"
            "    async def generate(self, data: dict) -> None:\n",
            1,
        ).replace("name__value=POOL_NAME)", "name__value=self._pool_name)")
    else:
        source = source.replace(
            "            populate_store=False,\n",
            "            populate_store=False,\n            branch=self.branch_name,\n",
        )
    results = _grade_source(tmp_path, source)
    assert all(ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
def test_pool_id_instead_of_pool_node_fails(tmp_path):
    # allocate_next_ip_prefix() needs the pool node; the SDK rejects anything else.
    source = _compliant().replace("resource_pool=pool,", "resource_pool=pool.id,")
    results = _grade_source(tmp_path, source)
    assert all(not ok and "ValueError" in msg for ok, msg in results.values()), results


@pytest.mark.usefixtures("batch_runner")
def test_missing_only_fails(tmp_path):
    source = _compliant().replace('            only=["device"],\n', "")
    results = _grade_source(tmp_path, source)
    assert {key for key, (ok, _) in results.items() if not ok} == {
        "batch-lookups-only-fields"
    }


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize("variant", ["", "from __future__ import annotations\n"])
def test_answer_dataclass(tmp_path, variant):
    source = (
        variant
        + "from dataclasses import dataclass\n@dataclass(frozen=True)\nclass Item:\n    id: str\n"
    )
    results = _grade_source(tmp_path, source + _compliant())
    assert all(ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize(
    "variant",
    [
        ("network__ids=[network_id]", "network__id=network_id"),
        ("device__ids=controller_ids", "device__id=controller_ids"),
        (
            'network_id = network["id"]',
            'network_id = network["id"]; _ = network["name"]',
        ),
        (
            'network_id = network["id"]',
            'network_id = network["id"]; self.log.debug(network_id)',
        ),
    ],
)
def test_unsupported_sdk_access(tmp_path, variant):
    source = _compliant().replace(*variant)
    results = _grade_source(tmp_path, source)
    assert all(not ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
def test_validated_index(tmp_path):
    source = _compliant().replace(
        "by_device = {row.device.id: row for row in deployments}",
        """by_device = {}
        for row in deployments:
            if not row.device.id or row.device.id not in controller_ids:
                continue
            if row.device.id in by_device:
                raise ValueError("duplicate")
            by_device[row.device.id] = row""",
    )
    results = _grade_source(tmp_path, source)
    assert all(ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize(
    "variant",
    [
        ("allow_upsert=True", "allow_upsert=True, update_group_context=False"),
        ("ids=[prefix.id]", "ids=[prefix.id, deployment.id]"),
    ],
)
def test_exact_output_group(tmp_path, variant):
    source = _compliant().replace(*variant)
    results = _grade_source(tmp_path, source)
    assert {key for key, (ok, _) in results.items() if not ok} == {
        "batch-lookups-track-unchanged"
    }


@pytest.mark.usefixtures("batch_runner")
def test_sdk_read_options(tmp_path):
    source = "from infrahub_sdk.types import Order\n" + _compliant()
    source = source.replace(
        "deployments = await",
        """count = await self.client.count(
            kind="WirelessDeployment", network__ids=[network_id], device__ids=controller_ids
        )
        assert count == len(controller_ids)
        deployments = await""",
    ).replace(
        "populate_store=False,", "populate_store=False, order=Order(disable=True),"
    )
    source = source.replace(
        "if prefix is None:",
        "self.logger.info(prefix.display_label)\n            if prefix is None:",
    )
    results = _grade_source(tmp_path, source)
    assert all(ok for ok, _ in results.values()), results


@pytest.mark.usefixtures("batch_runner")
@pytest.mark.parametrize("node", ["pool", "deployment"])
def test_node_display_label(tmp_path, node):
    allocation = "            prefix = await self.client.allocate_next_ip_prefix("
    source = _compliant()
    assert allocation in source
    source = source.replace(
        allocation, f"            self.logger.info({node}.display_label)\n{allocation}"
    )
    results = _grade_source(tmp_path, source)
    assert set(results) == set(CLAIMS)
    assert all(ok for ok, _ in results.values()), results
