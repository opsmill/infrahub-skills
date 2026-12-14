---
title: Generic Relationship References
impact: CRITICAL
tags: values, relationships, generics, human_friendly_id, LocationGeneric
---

## Generic Relationship References

Impact: CRITICAL

A relationship whose `peer` is a generic without a
`human_friendly_id` cannot be set with a plain HFID
value. infrahub-sdk 1.24.0 and later: reference the
node with `kind:` and `hfid:`. Before 1.24.0: write an
inline data block naming a concrete kind, shaped for
the relationship's cardinality and carrying every
mandatory field of that kind.

### Why it matters

The loader resolves an HFID reference against the
schema named on the relationship's `peer`. Generics
like `LocationGeneric` or `GenericInterfaceL3`
typically don't carry their own `human_friendly_id`
— the HFID is defined on each concrete kind that
inherits from them. Passing a scalar to that
relationship therefore fails fast:

> Unable to lookup node by HFID, schema
> 'LocationGeneric' does not have a HFID defined.

Both forms below name the concrete kind, so the
lookup runs against a schema that has an HFID,
without a schema change on the generic.

### Problem: Direct Reference to Generic

```yaml
# FAILS — LocationGeneric has no HFID
data:
  - prefix: "10.0.0.0/24"
    location: "Acacias"
```

### Solution on infrahub-sdk 1.24.0 and later: kind and hfid

Requires infrahub-sdk >= 1.24.0. Give the node's
concrete `kind` and its `hfid`, and nothing else in
the block. The loader checks that the kind inherits
from the peer and that the hfid has as many values as
that kind's `human_friendly_id`, then the server looks
the node up. No field of the node is repeated and
nothing is written to it.

```yaml
# WORKS on infrahub-sdk 1.24.0 and later
data:
  - prefix: "10.0.0.0/24"
    location:
      kind: LocationSite
      hfid: "Acacias"
```

A bare value (`location: "Acacias"`) also works on
1.24.0 and later when exactly one node, among the
kinds that inherit from the generic, carries that
HFID; the load fails when none or more than one
matches. Add `kind:` to make the reference
unambiguous.

Before 1.24.0, the loader rejects this form with
`Relationship location must be a dict with 'data'`:
use the inline data block below.

### Solution before infrahub-sdk 1.24.0: Inline Data with Concrete Kind

The block names the concrete kind and carries the
node's data under `data:`. The loader validates the
block as a complete object of that kind before it
loads anything, then upserts it
(`allow_upsert=True`): the existing node is matched
by its HFID and every listed field is written. So the
block needs:

- `data` shaped for the relationship's cardinality:
  a mapping for cardinality one, a list of mappings
  for cardinality many. A list under a
  cardinality-one relationship crashes the loader
  with `AttributeError: 'list' object has no
  attribute 'items'`.
- every mandatory attribute and relationship of the
  concrete kind, not only its `human_friendly_id`
  fields: each attribute with `optional: false` and
  no `default_value`, and each relationship with
  `optional: false`. A missing one fails validation
  with `<field> is mandatory`.
- values equal to the existing node's. A different
  value is written to that node when the file loads.
  Fields left out of the block keep their current
  values.

Cardinality one, a mapping:

```yaml
# WORKS — LocationSite here has human_friendly_id
# [name__value] and mandatory name, shortname, parent
# and organization; every value matches the site
data:
  - prefix: "10.0.0.0/24"
    location:
      kind: LocationSite
      data:
        name: "Acacias"
        shortname: "acac"
        parent: "Madrid"
        organization: "Duff"
```

Cardinality many, a list of mappings:

```yaml
# WORKS — DcimDevice here has human_friendly_id
# [name__value] and mandatory name, site and status
data:
  - name: "nat-pool-east"
    devices:
      kind: DcimDevice
      data:
        - name: "atl1-edge1"
          site: "Atlanta"
          status: "active"
        - name: "atl1-edge2"
          site: "Atlanta"
          status: "active"
```

#### Keep the cost down

Each reference repeats the target's mandatory data.
When the concrete kind has many mandatory fields,
prefer one of these:

- Set the relationship from the concrete side, when
  that peer kind has an HFID: list the prefixes under
  the site's own relationship instead of the site
  under each prefix.
- Give the generic a `human_friendly_id` that every
  kind inheriting from it can satisfy, so a plain
  value resolves.
- Write the block once as a YAML anchor and reference
  it with an alias on every repeat, within one file.

On infrahub-sdk 1.24.0 and later, the `kind:` and
`hfid:` reference removes the repetition entirely.

### Multiple Concrete Types

Different objects can reference different concrete
types through the same generic relationship:

```yaml
# infrahub-sdk 1.24.0 and later; before 1.24.0, each
# block carries data: with the kind's mandatory fields
data:
  # This prefix is at a site
  - prefix: "10.0.0.0/24"
    location:
      kind: LocationSite
      hfid: "Acacias"
  # This prefix is at a building
  - prefix: "10.1.0.0/24"
    location:
      kind: LocationBuilding
      hfid: "Building H"
```

### When to Use This Pattern

- Relationship `peer` is a generic (e.g.,
  `LocationGeneric`, `GenericInterfaceL3`)
- The generic does not define `human_friendly_id`
- The concrete type you want to reference **does**
  have `human_friendly_id`
- The target object already exists (or, with the
  inline data block, should be created if missing)

### Common Mistakes

- A list under `data:` on a cardinality-one
  relationship: the loader crashes before validating
  anything.
- Only the HFID attribute in an inline data block:
  validation fails with one `is mandatory` line per
  missing field.
- Values typed from memory that differ from the
  node's: the upsert writes them.
- `kind:` naming the generic instead of a concrete
  kind: the lookup still runs against a schema with
  no HFID.
- `hfid:` on infrahub-sdk before 1.24.0: rejected as
  `must be a dict with 'data'`.

**Key rule**: when the relationship peer is a generic
without an HFID, name the concrete `kind:` inline.
On infrahub-sdk 1.24.0 and later, give `hfid:` and
nothing else. Before 1.24.0, give `data:` shaped for
the cardinality and complete: every mandatory field
of the concrete kind, with the existing node's
values.
