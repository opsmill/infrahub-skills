---
title: Read Per-Resource Options From settings.resources and Refuse Unknown Keys
impact: HIGH
description: >-
  An option that differs per schema mapping goes under
  settings.resources.<schema_mapping name> in the adapter's settings, never on
  the schema_mapping entry. The adapter refuses, before its first request, a
  resources key that names no schema mapping, a per-resource option at the top
  level of settings, an unknown option, and "*" in a list where empty means
  every value. Records read for one set of option values are read once.
tags: settings, resources, options, validation, schema_mapping
---

## Read Per-Resource Options From settings.resources and Refuse Unknown Keys

An option that changes what the adapter reads for one
schema mapping, such as a filter, goes in the adapter's
settings under `resources`, keyed by the `name` of the
`schema_mapping` entry:

```yaml
source:
  name: netinventory
  settings:
    url: https://inventory.example.net
    resources:
      DcimDevice:
        tags: [core, edge]
```

The adapter validates those settings when it is built,
before any request.

### Why it matters

- **An option on the `schema_mapping` entry is dropped
  without an error.** infrahub-sync parses each entry
  into `SchemaMappingModel`, which keeps only the keys it
  declares (infrahub-sync 2.1.0 and 2.2.0). The adapter
  never sees the option, and the sync reads every
  record.
- **A misspelt key reads everything.** `resources:
  {Dcimdevice: ...}` names no mapping. An adapter that
  only looks up `resources.get(model_name)` finds
  nothing and reads every record without a filter, so
  the mistake shows only as extra nodes in Infrahub.
- **The source resource is not the key.** Several
  mappings often read one resource (`mapping: devices`)
  with different filters, so the key is the mapping's
  `name`, which is unique.
- **`"*"` is not a wildcard.** In a list where empty
  means every value, an adapter that passes the list on
  sends `*` to the API as one more value, and what the
  API does with it is not in the behavior file.

The Webex adapter in infrahub-sync follows this pattern:
a pydantic model with `extra="forbid"` for the options
of one resource, and a `ValueError` for a `resources` key
that names no schema mapping.

### How to apply

1. **Model the settings** with pydantic and
   `extra="forbid"`, at the top level and for each
   resource, so an unknown option, or a per-resource
   option at the top level, raises.
2. **Check the `resources` keys** against
   `{e.name for e in config.schema_mapping}` in
   `__init__`, and name the unknown keys in the error.
3. **Refuse `"*"`** in any list option where an empty
   list means every value, and say in the error to
   leave the list empty.
4. **Read once per set of option values.** When two
   mappings read one resource with the same values,
   cache the records under the resource and the values,
   so the second mapping does not read the API again.
5. **Document each option** in the adapter's docs page,
   or in the one-page doc of a private adapter, under
   `resources.<mapping name>.<option>`.

### Correct

```python
from __future__ import annotations

import os
from typing import Any

import requests
from diffsync import Adapter, DiffSyncModel
from pydantic import BaseModel, ConfigDict, Field, field_validator

from infrahub_sync import DiffSyncMixin, SyncAdapter, SyncConfig
from infrahub_sync.adapters.utils import get_value


class NetinventoryResource(BaseModel):
    """Options for one schema mapping, under settings.resources.<mapping name>."""

    model_config = ConfigDict(extra="forbid")
    tags: list[str] = Field(default_factory=list)  # empty: every tag

    @field_validator("tags")
    @classmethod
    def no_wildcard(cls, value: list[str]) -> list[str]:
        if "*" in value:
            msg = 'Netinventory: leave tags empty to read every tag; "*" matches none'
            raise ValueError(msg)
        return value


class NetinventorySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    token_env: str = "NETINVENTORY_TOKEN"
    page_size: int = 200
    resources: dict[str, NetinventoryResource] = Field(default_factory=dict)


class NetinventoryAdapter(DiffSyncMixin, Adapter):
    type = "Netinventory"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.options = NetinventorySettings.model_validate(adapter.settings or {})
        unknown = self.options.resources.keys() - {e.name for e in config.schema_mapping}
        if unknown:
            msg = f"Netinventory: settings.resources keys must name a schema mapping: {sorted(unknown)}"
            raise ValueError(msg)
        self.url = self.options.url.rstrip("/")
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Token {os.environ[self.options.token_env]}"
        self._cache: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = {}

    def _read(self, resource: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        url: str | None = f"{self.url}/api/{resource}"
        query: dict[str, Any] | None = {**params, "page_size": self.options.page_size}
        rows: list[dict[str, Any]] = []
        while url:
            response = self.session.get(url, params=query, timeout=30)
            response.raise_for_status()
            body = response.json()
            rows.extend(body["results"])
            url, query = body.get("next"), None  # the next link carries the query
        return rows

    def _records(self, resource: str, tags: tuple[str, ...]) -> list[dict[str, Any]]:
        """Every record of one resource for one set of tags, read once."""
        key = (resource, tags)
        if key not in self._cache:
            self._cache[key] = self._read(resource, {"tag": ",".join(tags)} if tags else {})
        return self._cache[key]

    def model_loader(self, model_name: str, model: type[DiffSyncModel]) -> None:
        element = next(e for e in self.config.schema_mapping if e.name == model_name)
        tags = tuple(sorted(self.options.resources.get(model_name, NetinventoryResource()).tags))
        for record in self._records(element.mapping, tags):
            data = {"local_id": str(record["id"])}
            for field in element.fields:
                if field.static is not None:
                    data[field.name] = field.static
                elif field.mapping:
                    data[field.name] = get_value(record, field.mapping)
            self.add(model(**data))
```

The module's `NetinventoryModel` is left out; the
contract is in
[../reference.md](../reference.md#adapter-contract-on-main).

### Incorrect

The option read from the `schema_mapping` entry, where
infrahub-sync has already dropped it, and a lookup that
silently ignores a key naming no mapping:

```python
    def model_loader(self, model_name: str, model: type[DiffSyncModel]) -> None:
        element = next(e for e in self.config.schema_mapping if e.name == model_name)
        tags = getattr(element, "tags", None) or self.settings.get("resources", {}).get(model_name, {}).get("tags", [])
```

### Common mistakes

- **Keying `resources` on the `mapping` value**
  (`devices`), which several entries share.
- **Checking only `["*"]`.** `["core", "*"]` reads only
  `core` and hides the mistake.
- **Validating in `model_loader`,** after the first
  mapping has already been read and sent to Infrahub.
- **Accepting a per-resource option at the top level of
  settings,** where it applies to nothing.

Reference: [infrahub-sync repository](https://github.com/opsmill/infrahub-sync)
