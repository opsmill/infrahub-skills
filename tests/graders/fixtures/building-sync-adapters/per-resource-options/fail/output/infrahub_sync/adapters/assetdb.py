"""infrahub-sync source adapter for the asset inventory API."""

from __future__ import annotations

import os
from typing import Any

import requests
from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin, SchemaMappingModel, SyncAdapter, SyncConfig
from infrahub_sync.adapters.utils import get_value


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
        categories = getattr(element, "categories", None) or []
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
