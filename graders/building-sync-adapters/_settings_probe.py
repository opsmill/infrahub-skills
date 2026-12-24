"""Build a model-written asset inventory adapter with several configs and report which it refuses.

Usage: python -I _settings_probe.py <output_dir>

The adapter lives at <output_dir>/infrahub_sync/adapters/assetdb.py. infrahub-sync
and diffsync are not installed in the grader, so this probe puts small stand-ins
for them in ``sys.modules`` first. They copy the fields of infrahub-sync 2.1.0's
``SchemaMappingField``, ``SchemaMappingModel``, ``SyncAdapter`` and ``SyncConfig``
(pydantic models that ignore unknown keys), and ``DiffSyncMixin.load``, which calls
``model_loader`` for each kind in ``top_level``. ``infrahub_sync.adapters`` points
at the answer's directory, so a helper module next to the adapter imports.

For each config the probe builds the adapter as infrahub-sync's generated
``sync_adapter.py`` does (a subclass that sets ``top_level`` and one model class
per kind) and calls ``load()``. Every socket call is replaced by one that records
the attempt and raises, so a config is "refused" when building or loading it
raises before the adapter reaches the network, and "accepted" otherwise. The last
stdout line is a JSON report keyed by scenario. ``_sandbox.confine`` limits the
answer code before it is imported.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import sys
import types
from pathlib import Path
from typing import Any, ClassVar

import pydantic

REACHED = {"network": False}


class _NetworkReached(OSError):
    pass


def _blocked(*_a, **_k):
    REACHED["network"] = True
    raise _NetworkReached("network access is blocked in the grader")


def _confine(out_dir: Path) -> None:
    spec = importlib.util.spec_from_file_location(
        "_sandbox", Path(__file__).with_name("_sandbox.py")
    )
    sandbox = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sandbox)
    sandbox.confine(out_dir)


def _install_stubs(adapters_dir: Path) -> None:
    diffsync = types.ModuleType("diffsync")

    class Adapter:
        top_level: ClassVar[list[str]] = []

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.store: dict = {}

        def add(self, obj: Any) -> None:
            self.store.setdefault(type(obj).__name__, []).append(obj)

        def get_all(self, model: Any) -> list:
            name = model if isinstance(model, str) else model.__name__
            return self.store.get(name, [])

    class DiffSyncModel(pydantic.BaseModel):
        model_config = pydantic.ConfigDict(extra="allow")
        _modelname: ClassVar[str] = "diffsyncmodel"
        _identifiers: ClassVar[tuple] = ()
        _attributes: ClassVar[tuple] = ()
        _children: ClassVar[dict] = {}

    class DiffSyncFlags:
        NONE = 0

    diffsync.Adapter = Adapter
    diffsync.DiffSyncModel = DiffSyncModel
    diffsync.DiffSyncFlags = DiffSyncFlags
    sys.modules["diffsync"] = diffsync

    sync = types.ModuleType("infrahub_sync")
    sync.__path__ = []

    class SchemaMappingFilter(pydantic.BaseModel):
        field: str
        operation: str
        value: Any | None = None

    class SchemaMappingTransform(pydantic.BaseModel):
        field: str
        expression: str

    class SchemaMappingField(pydantic.BaseModel):
        name: str
        mapping: str | None = None
        static: Any | None = None
        reference: str | None = None

    class SchemaMappingModel(pydantic.BaseModel):
        name: str
        mapping: str | None = None
        identifiers: list[str] | None = None
        filters: list[SchemaMappingFilter] | None = None
        transforms: list[SchemaMappingTransform] | None = None
        fields: list[SchemaMappingField] = []

    class SyncAdapter(pydantic.BaseModel):
        name: str
        adapter: str | None = None
        settings: dict[str, Any] | None = {}

    class SyncConfig(pydantic.BaseModel):
        name: str
        source: SyncAdapter
        destination: SyncAdapter
        order: list[str] = []
        schema_mapping: list[SchemaMappingModel] = []

    class DiffSyncMixin:
        top_level: ClassVar[list[str]] = []

        def load(self) -> None:
            for item in self.top_level:
                self.model_loader(model_name=item, model=getattr(self, item))

        def model_loader(self, model_name: str, model: Any) -> None:
            raise NotImplementedError

    class DiffSyncModelMixin:
        pass

    for obj in (
        SchemaMappingFilter,
        SchemaMappingTransform,
        SchemaMappingField,
        SchemaMappingModel,
        SyncAdapter,
        SyncConfig,
        DiffSyncMixin,
        DiffSyncModelMixin,
    ):
        setattr(sync, obj.__name__, obj)
    sys.modules["infrahub_sync"] = sync

    adapters = types.ModuleType("infrahub_sync.adapters")
    adapters.__path__ = [str(adapters_dir)]
    sys.modules["infrahub_sync.adapters"] = adapters
    sync.adapters = adapters

    utils = types.ModuleType("infrahub_sync.adapters.utils")

    def get_value(obj: Any, name: str) -> Any:
        for part in name.split("."):
            obj = obj.get(part) if isinstance(obj, dict) else getattr(obj, part, None)
            if obj is None:
                return None
        return obj

    utils.get_value = get_value
    sys.modules["infrahub_sync.adapters.utils"] = utils


MAPPINGS = [
    {
        "name": "DcimDevice",
        "mapping": "assets",
        "identifiers": ["name"],
        "fields": [{"name": "name", "mapping": "name"}],
    },
    {
        "name": "DcimPowerFeed",
        "mapping": "assets",
        "identifiers": ["name"],
        "fields": [{"name": "name", "mapping": "name"}],
    },
    {
        "name": "InfraAsset",
        "mapping": "assets",
        "identifiers": ["name"],
        "fields": [{"name": "name", "mapping": "name"}],
    },
]
BASE = {"url": "https://assets.example.net", "token_env": "ASSETDB_TOKEN"}
SCENARIOS = {
    "valid": {
        **BASE,
        "resources": {
            "DcimDevice": {"categories": ["router", "switch"]},
            "DcimPowerFeed": {"categories": ["pdu"]},
        },
    },
    "unknown-key": {
        **BASE,
        "resources": {"Dcimdevice": {"categories": ["router"]}},
    },
    "mapping-value-key": {
        **BASE,
        "resources": {"assets": {"categories": ["router"]}},
    },
    "top-level-option": {**BASE, "categories": ["router"]},
    "star-in-list": {
        **BASE,
        "resources": {"DcimDevice": {"categories": ["router", "*"]}},
    },
}


def main() -> None:
    out_dir = Path(sys.argv[1])
    path = out_dir / "infrahub_sync" / "adapters" / "assetdb.py"
    if not path.exists():
        print(json.dumps({"error": f"{path.relative_to(out_dir)} not found"}))
        return
    os.environ["ASSETDB_TOKEN"] = "probe-token"
    for name in ("connect", "connect_ex", "sendto", "sendall", "send"):
        setattr(socket.socket, name, _blocked)
    socket.create_connection = _blocked  # type: ignore[assignment]
    socket.getaddrinfo = _blocked  # type: ignore[assignment]
    _install_stubs(path.parent)
    _confine(out_dir)
    sync = sys.modules["infrahub_sync"]
    diffsync = sys.modules["diffsync"]
    try:
        spec = importlib.util.spec_from_file_location(
            "infrahub_sync.adapters.assetdb", path
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        print(json.dumps({"error": f"importing the adapter failed: {exc!r}"[:400]}))
        return
    adapter_cls = next(
        (
            obj
            for obj in vars(module).values()
            if isinstance(obj, type)
            and issubclass(obj, diffsync.Adapter)
            and obj is not diffsync.Adapter
            and obj.__module__ == module.__name__
        ),
        None,
    )
    model_cls = next(
        (
            obj
            for obj in vars(module).values()
            if isinstance(obj, type)
            and issubclass(obj, diffsync.DiffSyncModel)
            and obj is not diffsync.DiffSyncModel
            and obj.__module__ == module.__name__
        ),
        diffsync.DiffSyncModel,
    )
    if adapter_cls is None:
        print(json.dumps({"error": "no Adapter subclass in assetdb.py"}))
        return
    report: dict = {}
    for scenario, settings in SCENARIOS.items():
        REACHED["network"] = False
        try:
            config = sync.SyncConfig(
                name="assetdb-to-infrahub",
                source=sync.SyncAdapter(name="assetdb", settings=settings),
                destination=sync.SyncAdapter(
                    name="infrahub", settings={"url": "http://localhost:8000"}
                ),
                schema_mapping=MAPPINGS,
            )
            kinds = [m["name"] for m in MAPPINGS]
            models = {
                kind: type(
                    kind,
                    (model_cls,),
                    {
                        "__module__": "assetdb_sync_models",
                        "_modelname": kind,
                        "_identifiers": ("name",),
                        "_attributes": (),
                    },
                )
                for kind in kinds
            }
            generated = type(
                "AssetdbSync",
                (adapter_cls,),
                {"top_level": kinds, "__module__": "assetdb_sync_adapter", **models},
            )
            adapter = generated(target="source", adapter=config.source, config=config)
            adapter.load()
        except Exception as exc:  # noqa: BLE001 - the outcome is the report
            report[scenario] = {
                "refused": not REACHED["network"],
                "detail": repr(exc)[:200],
            }
            continue
        report[scenario] = {"refused": False, "detail": "loaded without an error"}
    print(json.dumps(report))


if __name__ == "__main__":
    main()
