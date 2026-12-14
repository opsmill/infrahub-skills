"""Tests for the legacy runner's generic location assertion."""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_evals.py"
spec = importlib.util.spec_from_file_location("run_evals", SCRIPT)
run_evals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_evals)


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ({"kind": "LocationSite", "data": {"name": "Acacias"}}, True),
        ({"kind": "LocationSite", "data": [{"name": "Acacias"}]}, False),
        ({"kind": "LocationSite", "hfid": "Acacias"}, True),
        ({"kind": "LocationSite", "hfid": ["Madrid", "Acacias"]}, True),
        ({"kind": "LocationSite", "hfid": 0}, False),
        ({"kind": "LocationSite", "hfid": ""}, False),
        ({"kind": "LocationSite", "hfid": None}, False),
        ({"kind": "LocationSite", "hfid": []}, False),
        ({"kind": "LocationSite", "hfid": ["Acacias", " "]}, False),
        ({"data": {"name": "Acacias"}}, False),
        ({"kind": "", "hfid": "Acacias"}, False),
        ({"kind": "LocationGeneric", "hfid": "Acacias"}, False),
    ],
)
def test_generic_rel_inline_data(location: dict, expected: bool) -> None:
    doc = {"spec": {"data": [{"location": location}]}}
    passed, evidence = run_evals.ASSERTION_CHECKS["generic-rel-inline-data"](doc)
    assert passed is expected, evidence
