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

Inherit from a `hierarchical: true` generic. Without
a hierarchy, naming a kind in `parent` or `children`
fails schema load. Empty strings alone do not create
a hierarchy. The kind references use the
full `Namespace + Name` form for the same reason
`peer` does: short names cause "node not found" at
load.

### Which field controls a write

When saving a node, Infrahub checks the field you set.
Use `parent: ""` on a root and `children: ""` on a leaf
to block direct assignments to those fields. On a new
kind, a null or omitted field defaults to the hierarchy
generic. A named kind restricts direct assignments to
that kind or, for a generic, its implementers.

When saving a child's `parent`, Infrahub checks the
child's parent kind without consulting the proposed
parent's `children`. Give each non-root kind its immediate
parent in a fixed tree. When a kind and its hierarchical
generic first load together, naming a different concrete
parent makes it mandatory. A generic or the node's own
kind leaves it optional.

If Rack explicitly inherits from an already loaded
hierarchical generic, it inherits an optional `parent`.
Setting `parent: LocationRoom` changes the peer to Room
but leaves the relationship optional.

Check every `parent` in the tree, including the leaf's own.
For example, omitting `parent` on a new Room lets it
select a Rack, even with `children: ""` on Rack.

The separate GraphQL `RelationshipAdd` mutation rejects
nodes outside the named peer kind. An empty string
leaves the relationship peer set to the hierarchy
generic, so this mutation can still add a link on that side.

### Changing an existing kind

On a schema update, null or omission keeps the existing value.
Setting `parent: ""` or `children: ""` on an existing
kind depends on the Infrahub release.

- On Infrahub 1.12.5 and later, the schema load saves
  the empty string. Infrahub refuses the load if any
  objects of the kind still have a parent or children
  on the side being changed. Remove those links before
  loading the schema again.
- Before 1.12.5, replacing a configured parent or child
  kind with `""` clears the field. Infrahub then allows
  any kind of the hierarchy for that field. An existing
  `""` stays in place.

Even on 1.12.5 and later, changing the peer keeps the
existing relationship's optionality. If Site first required
a Region parent, setting `parent: ""` blocks direct parent
assignment while the relationship remains mandatory.
Do not rely on this change to make Site a root. Creating
a Site with an explicit `parent: null` is unverified.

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
    parent: ""                     # Block direct parent assignment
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
    children: ""                   # Block direct children assignment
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
    parent: ""                     # No hierarchy to make Region a root
```

Reference: [Infrahub Schema Docs](https://docs.infrahub.app)
