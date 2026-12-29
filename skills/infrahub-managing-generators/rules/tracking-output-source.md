---
title: Record the Design Object in the Output's Attribute Source
impact: HIGH
tags: tracking, source, lineage, LineageSource, metadata, teardown
---

## Record the Design Object in the Output's Attribute Source

When a later run, or a teardown script, must find what
one design object produced outside the tracking group,
record the design object as the `source` of an attribute
the generator writes. Make the design kind inherit
`LineageSource`, and find the outputs by reading that
`source` back.

### Why it matters

Cleanup only sees members of the run's tracking group
(see
[tracking-idempotent.md](tracking-idempotent.md#what-cleanup-actually-deletes)).
An object saved by a run that failed before the group
was updated is in no group, so nothing links it to the
design object that produced it. A marker such as
`[office <name>]` in `description` does not fix this:
users edit and copy descriptions, a marker can match
another object by accident, and nothing ties the text to
the design node. An extra key attribute on the output
kinds needs a schema change on kinds another team may
own. The attribute `source` is a reference to the design
node itself, set in the same mutation that creates the
object.

### What to write

1. **Schema.** Add `LineageSource` to the design kind's
   `inherit_from`. A node extension
   (`extensions.nodes`) cannot carry `inherit_from`, so
   change the node definition. The `LineageSource`
   generic sets no `restricted_namespaces`, so a node in
   any user namespace can inherit it. Infrahub's own
   `CoreAccount`, `CoreAccountGroup`, the repository
   kinds, the resource pools, and every generated
   profile and template kind inherit it too.
2. **Create.** Write the attribute as a mapping with
   `value` and `source` inside the `data` of
   `client.create()`: `{"value": <value>, "source":
   {"id": <design object id>}}`. infrahub-sdk 1.25.0
   also accepts the ID as a plain string. `source`
   belongs to the attribute, not to the node: a
   `"source"` key at the top level of `data` records
   nothing.
3. **Lookup.** Filter each kind on the server with
   `client.filters(kind=kind, name__source__id=office_id)`
   when the generator sets the source on `name`. This
   returns only that office’s outputs. To inspect the
   metadata locally instead, read the candidate kind with
   `client.filters(...)` or `client.all(...)` and
   `property=True`, then keep the nodes whose
   `<attribute>.source.id` equals the design object's
   ID. Without `property=True` the SDK does not request
   `source`, and `<attribute>.source` is `None`.
4. **Choose the attribute.** Put `source` on an
   attribute whose value the generator sets itself. A
   value allocated from a resource pool carries the
   pool as its `source`, and a value from a profile
   carries the profile.

**Do not save a node read with `property=True`** on
infrahub-sdk 1.25.0 with Infrahub 1.12.6 or 1.12.7. The
SDK then sends every relationship property it read,
including `_relation__updated_at`, and the API does not
accept that field, so the mutation is rejected. Use those nodes only to collect IDs: delete by
ID, or read the node again without `property=True`
before you change and save it.

### What `source` does not do

Use this teardown only for outputs dedicated to one
design object. Each attribute has one source. A second
writer can replace it, so deleting by that source can
remove a shared output another office still uses.

Run teardown before deleting the design object. If the
referenced node no longer exists, the API returns
`None` when you read the attribute’s `source`.

`source` is metadata. Infrahub does not enforce it, does
not make it unique, and deletes nothing because of it.
It does not replace the tracking group: cleanup still
runs from the group. It does not replace a uniqueness
constraint either.

**Incorrect:**

```python
# A marker in a text attribute: users edit and copy it,
# and nothing links it to the office node.
switch = await self.client.create(
    kind="DcimDevice",
    data={"name": f"{office_name}-sw1", "description": f"[office {office_name}]"},
)
nodes = await client.filters(kind="DcimDevice", description__value__contains=marker)
```

**Correct:**

```yaml
---
version: "1.0"
nodes:
  - name: BranchOffice
    namespace: Design
    inherit_from: [LineageSource]
    attributes:
      - name: name
        kind: Text
        unique: true
```

```python
from infrahub_sdk.generator import InfrahubGenerator


class BranchOfficeGenerator(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        office = data["DesignBranchOffice"]["edges"][0]["node"]
        office_id = office["id"]
        office_name = office["name"]["value"]
        for suffix in ("sw1", "sw2"):
            switch = await self.client.create(
                kind="DcimDevice",
                data={"name": {"value": f"{office_name}-{suffix}", "source": {"id": office_id}}},
            )
            await switch.save(allow_upsert=True)
            uplink = await self.client.create(
                kind="DcimInterface",
                data={
                    "name": {"value": "uplink", "source": {"id": office_id}},
                    "device": switch.id,
                },
            )
            await uplink.save(allow_upsert=True)
```

The `only` argument requires infrahub-sdk 1.24.0 or
later. On earlier versions, omit `only=["name"]` and
keep the source ID filter.

```python
async def teardown_office(client, office_id: str) -> None:
    for kind in ("DcimInterface", "DcimDevice"):
        nodes = await client.filters(
            kind=kind, name__source__id=office_id, only=["name"], populate_store=False
        )
        for node in nodes:
            await client.delete(kind=kind, id=node.id)
```

Verified against the source of Infrahub 1.12.6 and
infrahub-sdk 1.25.0, and the save warning also against
Infrahub 1.12.7. Not verified: whether the API rejects a
`source` that points to a node of a kind that does not
inherit `LineageSource`.

Reference:
[tracking-idempotent.md](tracking-idempotent.md),
[../../infrahub-common/metadata-lineage.md](../../infrahub-common/metadata-lineage.md),
[Infrahub metadata docs](https://docs.infrahub.app/objects/metadata)
