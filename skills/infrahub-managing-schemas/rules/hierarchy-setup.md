---
title: Setting Up Hierarchical Nodes
impact: HIGH
tags: hierarchy, parent, children, generic, location
---

## Setting Up Hierarchical Nodes

Impact: HIGH

Hierarchical nodes require all three pieces wired
together: a generic with `hierarchical: true`,
concrete nodes that `inherit_from` that generic, and
explicit `parent`/`children` kind references on each
level.

### Why it matters

`parent` and `children` are only resolved when the
inheriting node sits under a `hierarchical: true`
generic — without the generic, the fields parse but
the hierarchy machinery stays dormant, so the
location tree UI shows a flat list and `parent`
queries return nothing. The kind references use the
full `Namespace + Name` form for the same reason
`peer` does: short names cause "node not found" at
load. When defining a new kind, set `parent: ""` for a
root or `children: ""` for a leaf. The empty string
allows no node on that side. For a new kind, Infrahub
fills a `null` or omitted field with the hierarchical
generic, which allows any kind of the hierarchy on
that side.

### Changing an existing kind

Setting `parent: ""` or `children: ""` on an existing
kind depends on the Infrahub release.

- On Infrahub 1.12.5 and later, the schema load saves
  the empty string. Infrahub refuses the load if any
  objects of the kind still have a parent or children
  on the side being changed. Remove those links before
  loading the schema again.
- Before 1.12.5, replacing a configured parent or child
  kind with `""` clears the field. Infrahub then allows
  any kind of the hierarchy on that side. An existing
  `""` stays in place. Converting an existing kind to a
  root or leaf with a schema update requires 1.12.5 or later.

### Step 1: Generic with hierarchical: true

```yaml
generics:
  - name: Generic
    namespace: Location
    hierarchical: true            # Enables the parent/children hierarchy
    attributes:
      - name: name
        kind: Text
        unique: true
      - name: shortname
        kind: Text
```

### Step 2: Nodes with parent and children

> `LocationGeneric` here is the generic Step 1 declares
> in this same file, not a platform kind — Infrahub core
> ships no location kind at all. If you meant to reuse
> the location schema published on the marketplace
> rather than declaring your own, confirm its tier and
> record its provenance first, per
> [reuse-verify-kind-availability.md](./reuse-verify-kind-availability.md).

```yaml
nodes:
  - name: Region
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: ""                     # Root of hierarchy: no parent allowed
    children: LocationSite         # Expected child kind

  - name: Site
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRegion         # Expected parent kind
    children: LocationRoom         # Expected child kind

  - name: Room
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationSite
    children: LocationRack

  - name: Rack
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRoom
    children: ""                   # Leaf of hierarchy: no children allowed
```

**Incorrect -- missing any of the three requirements:**

```yaml
# Missing hierarchical: true on generic
generics:
  - name: Generic
    namespace: Location
    # hierarchical: true  <-- MISSING

# Missing inherit_from
nodes:
  - name: Region
    namespace: Location
    parent: ""                     # Will fail without hierarchical generic
```

Reference: [Infrahub Schema Docs](https://docs.infrahub.app)
