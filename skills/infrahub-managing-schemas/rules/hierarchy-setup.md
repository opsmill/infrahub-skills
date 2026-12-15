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
load. A root sets `parent: ""` and a leaf sets
`children: ""`. That empty string is the only value
that allows no node on that side. A `parent` or
`children` that is `null` or left out does not end
the chain: Infrahub fills it with the hierarchical
generic, so a root then accepts a parent of any kind
of the hierarchy, and a leaf accepts children of any
kind. Nothing raises an error. This applies to every
Infrahub release.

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

**Key rules:**

- Root nodes: `parent: ""`. Not `null`, and not left
  out: both allow any kind of the hierarchy as parent.
- Leaf nodes: `children: ""`. Not `null`, and not left
  out: both allow any kind of the hierarchy as children.
- Use full kind for `parent` and `children` values: `LocationSite` not `Site`

### Changing an existing kind to `""`

Setting `parent: ""` or `children: ""` on a kind that
is already loaded with another value behaves
differently by release:

- Infrahub 1.12.5 and later saves the empty value. The
  schema load is refused when objects of that kind
  already have a parent (for `parent`) or children
  (for `children`). Move or delete those objects
  first, then load the schema again.
- Before 1.12.5, the empty value removes the old value
  instead of saving `""`. The kind then accepts any
  kind of its hierarchy on that side, the same as
  `null`. On those releases, a schema load cannot turn
  a kind that is already loaded without `""` on that
  side into a root or a leaf.

Reference: [Infrahub Schema Docs](https://docs.infrahub.app)
