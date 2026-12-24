---
title: Test the Shipped Config With the Generated Models, Through a Second Diff
impact: HIGH
description: >-
  One test loads the config the adapter ships with and the sync_models.py
  that infrahub-sync generate wrote for it, never a model class written in
  the test, loads the source from the captures, syncs into an in-memory
  destination and asserts that a second diff is empty.
tags: tests, config, generated-models, diff, roundtrip
---

## Test the Shipped Config With the Generated Models, Through a Second Diff

The fake API tests in
[test-fakes-from-captures.md](./test-fakes-from-captures.md)
prove the adapter reads the API. One more test proves
that the files a user runs work together: the config the
adapter ships with, the models `infrahub-sync generate`
wrote from it, and the adapter, loaded from the
captures.

That test:

1. Reads the shipped config: the example under
   `examples/<name>_to_infrahub/config.yml` in
   infrahub-sync, or the customer's config for a private
   adapter. Never a copy under `tests/`.
2. Imports the generated `sync_models.py` next to it.
   No test module declares its own model class with
   fields or `_identifiers`.
3. Loads the adapter through those models, with the fake
   session serving the captures.
4. Syncs into an in-memory destination built from the
   same models, then computes the diff again and asserts
   it is empty.

### Why it matters

A model class written in a test holds what the author
expects `generate` to write, not what it wrote. In a
private adapter for an enterprise-architecture tool, the
tests used a hand-written copy of the model, so they
never ran the models a user runs. The generated models
typed the key attribute `str | None`, because the schema
left it optional.

A second diff that is not empty means the sync never
settles: every run reports the same changes again. Only
the shipped config with the generated models shows it,
because the identifiers, the field mappings and the
model's attributes all come from those files.

### How to apply

- **Commit the generated models** with the config, so the
  test reads what a user runs. Run `infrahub-sync
  generate` again after a config change and commit the
  result with it.
- **Build the destination from the generated models.**
  The adapter's own `Model` is source only, so its
  `create` raises. Give the destination subclasses that
  store records in memory through diffsync's
  `create_base`, `update_base` and `delete_base`, and add
  nothing else to them.
- **Assert on the second diff,** not on the first: the
  first shows every record as a create.
- **Optional, and useful:** assert that each generated
  model's `_identifiers` equal the config entry's
  `identifiers`, and that no identifier field is typed
  with `None`. A key typed with `None` comes from an
  optional attribute in the schema: see
  [../../infrahub-managing-sync-configs/rules/mapping-identifiers-match-hfid.md](../../infrahub-managing-sync-configs/rules/mapping-identifiers-match-hfid.md).

### Correct

For an invented inventory adapter, `netinventory`, with
its example config and generated models under
`examples/netinventory_to_infrahub/` and the fake from
[test-fakes-from-captures.md](./test-fakes-from-captures.md)
in `tests/adapters/netinventory_fakes.py`. Run on
infrahub-sync 2.1.0 with diffsync 2.2.3:

```python
"""Round trip of the shipped netinventory config with its generated models."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

pytest.importorskip("infrahub_sync")
from diffsync import Adapter  # noqa: E402

from infrahub_sync import SyncConfig  # noqa: E402
from infrahub_sync.adapters.netinventory import NetinventoryAdapter  # noqa: E402

from .netinventory_fakes import make_fake_session  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "netinventory_to_infrahub"


def _generated_models():
    path = EXAMPLE / "netinventory" / "sync_models.py"
    spec = importlib.util.spec_from_file_location("netinventory_sync_models", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _source(config: SyncConfig, models) -> NetinventoryAdapter:
    kinds = [m.name for m in config.schema_mapping]
    generated = type("NetinventorySync", (NetinventoryAdapter,), {"top_level": kinds, **{k: getattr(models, k) for k in kinds}})
    adapter = generated(target="source", adapter=config.source, config=config)
    adapter.session = make_fake_session()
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


def test_second_diff_after_sync_is_empty() -> None:
    config = SyncConfig.model_validate(yaml.safe_load((EXAMPLE / "config.yml").read_text()))
    models = _generated_models()
    source = _source(config, models)
    source.load()
    destination = InMemory()
    for kind in source.top_level:
        setattr(destination, kind, _stored(getattr(models, kind)))
    destination.top_level = source.top_level
    source.sync_to(destination)
    assert not source.diff_to(destination).has_diffs()
```

The test sets `session` after the adapter is built, so
the adapter must create its HTTP session in `__init__`
without sending a request.

### Incorrect

A copy of the model and a config written in the test.
Both pass while the shipped files are wrong:

```python
class NetworkDevice(NetinventoryModel):
    _modelname = "NetworkDevice"
    _identifiers = ("name",)
    _attributes = ("site",)
    name: str
    site: str | None = None


CONFIG = {"name": "test", "source": {"name": "netinventory", "settings": {}}, "schema_mapping": []}
```

### Common mistakes

- **A config fixture under `tests/`** that drifts from the
  example a user copies.
- **Asserting that the first diff has changes.** It always
  does; it says nothing about the next run.
- **Syncing into the adapter's own models,** whose
  `create` raises because the adapter is source only.

Reference: [infrahub-sync repository](https://github.com/opsmill/infrahub-sync)
