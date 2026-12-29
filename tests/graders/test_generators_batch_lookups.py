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
_spec = importlib.util.spec_from_file_location("managing_generators_batch_lookups_lib", _LIB_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

_FIXTURES = Path(__file__).parent / "fixtures" / "managing-generators" / "batch-lookups"

# Assertion name, and a word its failure message must contain.
CLAIMS = {
    "batch-lookups-batched-reads": "per leaf",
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
        pytest.fail("graders/managing-generators/lib.py has no _require_batch_lookup_runner")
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
    return {entry["name"]: (entry["passed"], entry["message"]) for entry in result["checks"]}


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
