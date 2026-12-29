---
title: Require a shared parent on a peer relationship
impact: CRITICAL
tags: relationship, common_parent, Parent, inheritance
---

## Require a shared parent on a peer relationship

Set `common_parent` on both sides of the link between the children.
Otherwise, a write from the unconstrained side skips the check.
Use the name of the peer's `Parent` relationship.
Both children need that same name for a required,
single `Parent` pointing to the same kind.

### Why the name matters

An HSRP group and an interface can both belong to
`DcimDevice` while one belongs to router A and the other
to router B. The two ownership links alone allow that
assignment. Check the third link before writing a Python Check.

- **At schema load**, Infrahub looks for any Parent on
  the source. It then checks that the named relationship
  exists on the peer and has `kind: Parent`.
- **When a save includes the link**, Infrahub compares the
  parent IDs of both children. Changing only a child's
  `Parent` skips existing links. If children can move,
  use a Python Check to recheck those links after a move.

If two generics supply the same relationship, both must
agree on `common_parent`. Setting it on just one fails
even if the concrete node redeclares the link.

### Correct

Both children call their Parent `device`. Each ownership
pair has its own matching identifier. The group and the
interface use a third identifier for their link. This
example checks assignments through the group's `interface`.

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"
nodes:
  - name: Device
    namespace: Dcim
    human_friendly_id: [name__value]
    attributes:
      - name: name
        kind: Text
        unique: true
    relationships:
      - name: interfaces
        peer: DcimInterface
        kind: Component
        cardinality: many
        identifier: device__interfaces
      - name: hsrp_groups
        peer: DcimHsrpGroup
        kind: Component
        cardinality: many
        identifier: device__hsrp_groups
  - name: Interface
    namespace: Dcim
    human_friendly_id: [device__name__value, name__value]
    attributes:
      - name: name
        kind: Text
    relationships:
      - name: device
        peer: DcimDevice
        kind: Parent
        cardinality: one
        optional: false
        identifier: device__interfaces
      - name: hsrp_groups
        peer: DcimHsrpGroup
        cardinality: many
        identifier: interface__hsrp_groups
        common_parent: device
  - name: HsrpGroup
    namespace: Dcim
    human_friendly_id: [device__name__value, group_id__value]
    attributes:
      - name: group_id
        kind: Number
    relationships:
      - name: device
        peer: DcimDevice
        kind: Parent
        cardinality: one
        optional: false
        identifier: device__hsrp_groups
      - name: interface
        peer: DcimInterface
        cardinality: one
        identifier: interface__hsrp_groups
        common_parent: device
```

### Incorrect

Rename the group's Parent to `owner` as below and update
its ID path to `owner__name__value`. Remove `common_parent`
from the interface’s `hsrp_groups` link and leave
`common_parent: device` on the group's interface link.
The group still has a Parent and the interface still has
`device`, so the schema check can pass. Saving the link
fails when Infrahub looks up `DcimHsrpGroup.device`.

```yaml
- name: owner
  peer: DcimDevice
  kind: Parent
  cardinality: one
  optional: false
  identifier: device__hsrp_groups
```

### Diagnostics

Check the source Parent, then the peer's relationship
name and kind. The first three errors occur at schema
load. The last reports different parent IDs on save.

```text
<kind>: Relationship '<rel>' defines 'common_parent' but node does not have a parent relationship
<kind>: Relationship '<rel>' defines 'common_parent' but '<peer>.<name>' does not exist
<kind>: Relationship '<rel>' defines 'common_parent' but '<peer>.<name> is not of kind 'parent'
All the elements of the '<rel>' relationship on node <id> (<kind>) must have the same parent as the node
```

For an existing link, check the
[migration constraints](./relationship-identifiers.md) before changing it.
