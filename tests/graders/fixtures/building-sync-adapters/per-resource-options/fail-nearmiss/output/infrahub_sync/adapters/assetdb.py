"""infrahub-sync source adapter for the asset inventory API."""

from __future__ import annotations

import os
from typing import Any

import requests
from diffsync import Adapter, DiffSyncModel
from pydantic import BaseModel, ConfigDict, Field, field_validator

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.utils import get_value


class AssetResource(BaseModel):
    """Options for one schema mapping, under settings.resources.<mapping name>."""

    model_config = ConfigDict(extra="forbid")
    categories: list[str] = Field(default_factory=list)  # empty: every category

    @field_validator("categories")
    @classmethod
    def no_wildcard(cls, value: list[str]) -> list[str]:
        if "*" in value:
            msg = 'Assetdb: leave categories empty to read every category; "*" matches none'
            raise ValueError(msg)
        return value


class AssetdbSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    token_env: str = "ASSETDB_TOKEN"
    page_size: int = 200
    resources: dict[str, AssetResource] = Field(default_factory=dict)


class AssetdbAdapter(DiffSyncMixin, Adapter):
    type = "Assetdb"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.options = AssetdbSettings.model_validate(adapter.settings or {})
        unknown = self.options.resources.keys() - {e.mapping for e in config.schema_mapping}
        if unknown:
            msg = f"Assetdb: settings.resources keys must name a schema mapping: {sorted(unknown)}"
            raise ValueError(msg)
        self.url = self.options.url.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Token {os.environ[self.options.token_env]}"
        self.page_size = self.options.page_size
        self._cache: dict[tuple[str, ...], list[dict[str, Any]]] = {}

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
        categories = tuple(sorted(self.options.resources.get(model_name, AssetResource()).categories))
        if categories not in self._cache:
            self._cache[categories] = self._assets({"category": ",".join(categories)} if categories else {})
        for record in self._cache[categories]:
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
