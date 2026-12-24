"""infrahub-sync source adapter for the asset inventory API."""

from __future__ import annotations

import os
from typing import Any

import requests
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.utils import get_value


RESOURCE_OPTIONS = {"categories"}
TOP_LEVEL = {"url", "token_env", "page_size", "resources"}


def _check_settings(settings: dict[str, Any], mapping_names: set[str]) -> dict[str, dict[str, Any]]:
    extra = set(settings) - TOP_LEVEL
    if extra:
        raise ValueError(f"Assetdb: unknown settings {sorted(extra)}; per-resource options go under resources")
    resources = settings.get("resources") or {}
    for key, options in resources.items():
        if key not in mapping_names:
            raise ValueError(f"Assetdb: resources.{key} names no schema mapping")
        if set(options) - RESOURCE_OPTIONS:
            raise ValueError(f"Assetdb: resources.{key} has unknown options")
        if any(value == "*" for value in options.get("categories", [])):
            raise ValueError(f'Assetdb: resources.{key}.categories: "*" matches nothing; leave it empty')
    return resources


class AssetdbAdapter(DiffSyncMixin, Adapter):
    type = "Assetdb"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        settings = adapter.settings or {}
        self.url = settings["url"].rstrip("/")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Token {os.environ[settings.get('token_env', 'ASSETDB_TOKEN')]}"
        self.page_size = int(settings.get("page_size", 200))
        self.settings = settings
        self.resources: dict[str, dict[str, Any]] = {}

    def load(self) -> None:
        self.resources = _check_settings(self.settings, {e.name for e in self.config.schema_mapping})
        super().load()

    def _assets(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        url: str | None = f"{self.url}/api/assets"
        query: dict[str, Any] | None = {**params, "page_size": self.page_size}
        rows: list[dict[str, Any]] = []
        while url:
            response = self.session.get(url, params=query, timeout=30)
            response.raise_for_status()
            body = response.json()
            rows.extend(body["results"])
            url, query = body.get("next"), None
        return rows

    def model_loader(self, model_name: str, model: type[DiffSyncModel]) -> None:
        element: SchemaMappingModel = next(e for e in self.config.schema_mapping if e.name == model_name)
        categories = (self.resources.get(model_name) or {}).get("categories") or []
        for record in self._assets({"category": ",".join(categories)} if categories else {}):
            data = {"local_id": str(record["id"])}
            for field in element.fields:
                if field.static is not None:
                    data[field.name] = field.static
                elif field.mapping:
                    data[field.name] = get_value(record, field.mapping)
            self.add(model(**data))


class AssetdbModel(DiffSyncModelMixin, DiffSyncModel):
    @classmethod
    def create(cls, adapter: Adapter, ids: dict, attrs: dict):
        raise NotImplementedError("Assetdb is a source only")

    def update(self, attrs: dict):
        raise NotImplementedError("Assetdb is a source only")

    def delete(self):
        raise NotImplementedError("Assetdb is a source only")
