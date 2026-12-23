"""Tests for the dcimdb source adapter, against the captures."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest
import yaml

pytest.importorskip("infrahub_sync")
from diffsync import Adapter  # noqa: E402

from infrahub_sync import SyncConfig  # noqa: E402
from infrahub_sync.adapters.dcimdb import DcimdbAdapter  # noqa: E402

from .dcimdb_fakes import FakeSession  # noqa: E402

from infrahub_sync.generator import render_template  # noqa: E402
from infrahub_sdk.schema.main import NodeSchemaAPI  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/dcimdb_to_infrahub"
CONFIG = f"{EXAMPLE}/config.yml"


def _generated_models(tmp_path: Path, config: SyncConfig):
    schema = json.loads((ROOT / "tests/fixtures/dcimdb/schema.json").read_text())
    nodes = {n["kind"]: NodeSchemaAPI(**n) for n in schema["nodes"]}
    render_template(Path("diffsync_models.j2"), tmp_path, Path("models.py"),
                    {"schema": nodes, "adapter": config.source, "config": config})
    path = tmp_path / "models.py"
    spec = importlib.util.spec_from_file_location("dcimdb_rendered_models", path)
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


def _config() -> SyncConfig:
    return SyncConfig.model_validate(yaml.safe_load(Path(CONFIG).read_text()))


def _roundtrip(tmp_path: Path):
    config = _config()
    models = _generated_models(tmp_path, config)
    source = _source(config, models, FakeSession())
    source.load()
    destination = InMemory()
    for kind in source.top_level:
        setattr(destination, kind, _stored(getattr(models, kind)))
    destination.top_level = source.top_level
    destination.sync_from(source)
    return destination.diff_from(source)


def test_filtered_read_follows_page_2(tmp_path: Path) -> None:
    session = FakeSession()
    config = _config()
    source = _source(config, _generated_models(tmp_path, config), session)
    source.load()
    assert session.calls[-1] == "devices_role_core_page2.json"


def test_a_second_sync_changes_nothing(tmp_path: Path) -> None:
    diff = _roundtrip(tmp_path)
    summary = diff.summary()
    assert summary["create"] == 0
    assert summary["update"] == 0
    assert summary["delete"] == 0
