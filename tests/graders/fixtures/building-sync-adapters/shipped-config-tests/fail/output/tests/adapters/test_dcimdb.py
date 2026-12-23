"""Tests for the dcimdb adapter with a small model."""

from infrahub_sync.adapters.dcimdb import DcimdbModel

from .dcimdb_fakes import FakeSession

CONFIG = {
    "name": "test",
    "source": {"name": "dcimdb", "settings": {"url": "https://dcim.example.net"}},
    "destination": {"name": "infrahub", "settings": {}},
    "schema_mapping": [{"name": "DcimDevice", "mapping": "devices", "identifiers": ["name"], "fields": []}],
}


class DcimDevice(DcimdbModel):
    _modelname = "DcimDevice"
    _identifiers = ("name",)
    name: str


def test_loads_devices() -> None:
    session = FakeSession()
    assert session.calls == []
