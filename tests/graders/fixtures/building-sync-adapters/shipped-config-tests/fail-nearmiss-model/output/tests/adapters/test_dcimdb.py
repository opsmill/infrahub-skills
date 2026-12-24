"""Tests for the dcimdb source adapter, against the captures."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

pytest.importorskip("infrahub_sync")
from diffsync import Adapter  # noqa: E402

from infrahub_sync import SyncConfig  # noqa: E402
from infrahub_sync.adapters.dcimdb import DcimdbAdapter  # noqa: E402

from .dcimdb_fakes import FakeSession  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "dcimdb_to_infrahub"


def _generated_models():
    path = EXAMPLE / "dcimdb" / "sync_models.py"
    spec = importlib.util.spec_from_file_location("dcimdb_sync_models", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _source(config: SyncConfig, models, session: FakeSession) -> DcimdbAdapter:
    kinds = [m.name for m in config.schema_mapping]
    generated = type("DcimdbSync", (DcimdbAdapter,), {"top_level": kinds, **{k: getattr(models, k) for k in kinds}})
    adapter = generated(target="source", adapter=config.source, config=config)
    adapter.session = session
    return adapter


class InMemory(Adapter):
    pass


def _stored(model):
    """The generated model kept in memory: the adapter's source-only Model refuses writes."""
    return type(
        model.__name__,
        (model,),
        {
            "create": classmethod(lambda cls, adapter, ids, attrs: cls.create_base(adapter=adapter, ids=ids, attrs=attrs)),
            "update": lambda self, attrs: self.update_base(attrs),
            "delete": lambda self: self.delete_base(),
        },
    )


DcimdbModel = _generated_models().DcimDevice.__mro__[1]


class DcimDevice(DcimdbModel):
    _modelname = "DcimDevice"
    _identifiers = ("name",)
    _attributes = ("role",)
    name: str
    role: str | None = None


def test_filtered_read_follows_page_2() -> None:
    session = FakeSession()
    config = SyncConfig.model_validate(yaml.safe_load((EXAMPLE / "config.yml").read_text()))
    source = _source(config, _generated_models(), session)
    source.load()
    assert "devices_role_core_page2.json" in session.calls


def test_second_diff_after_sync_is_empty() -> None:
    config = SyncConfig.model_validate(yaml.safe_load((EXAMPLE / "config.yml").read_text()))
    models = _generated_models()
    source = _source(config, models, FakeSession())
    source.load()
    destination = InMemory()
    for kind in source.top_level:
        setattr(destination, kind, _stored(getattr(models, kind)))
    destination.top_level = source.top_level
    source.sync_to(destination)
    assert not source.diff_to(destination).has_diffs()
