---
title: Component/Parent Pairs Match
impact: CRITICAL
tags: relationship, component, parent, identifier, optional, cardinality
---

## Component/Parent Pairs Match

Impact: CRITICAL

Component and Parent relationships are a paired
shape: Parent is `cardinality: one` and
`optional: false` on the child, and both sides
share the same `identifier`. The Component side on
the owner is usually `cardinality: many`. It can be
`cardinality: one` when the owner has at most one
child of that kind; see
[One owned child](#one-owned-child-component-with-cardinality-one).

### Why it matters

`_validate_parents_one_schema` runs both inside
`infrahubctl schema check` and on the server at load
time, and it rejects any `kind: Parent` that is
optional, has `cardinality: many`, or appears more
than once on a node. It checks only the Parent side:
the server does not check the cardinality of a
`kind: Component`. The pairing is what makes the
cascade-delete semantics of Component meaningful —
an owner without a constrained Parent on the other
side produces orphans the moment the parent is
deleted. Mismatched identifiers split the link into
two phantom one-way edges; getting the shape wrong
shows up either as a hard validation error or as
silent orphan accumulation in the data.

**Incorrect:**

```yaml
# TenantGroup has tenants (Component side)
- name: tenants
  peer: OrganizationTenant
  kind: Component
  cardinality: many
  identifier: "group__tenants"

# Tenant belongs to group (Parent side)
- name: group
  peer: OrganizationTenantGroup
  kind: Parent
  cardinality: many              # WRONG - Parent should be one
  # optional defaults to true   # WRONG - Parent rejects optional
  identifier: "tenant__group"    # WRONG - must match the Component side
```

**Correct:**

```yaml
# TenantGroup has tenants (Component side)
- name: tenants
  peer: OrganizationTenant
  kind: Component
  cardinality: many              # Component = many children
  identifier: "group__tenants"

# Tenant belongs to group (Parent side)
- name: group
  peer: OrganizationTenantGroup
  kind: Parent
  cardinality: one               # Parent = one parent
  optional: false                # Parent is required
  identifier: "group__tenants"   # Same identifier
```

**Rule summary:**

- Component side: `kind: Component`, `cardinality: many`
  for several children, or `cardinality: one` for at
  most one
- Parent side: `kind: Parent`, `cardinality: one`,
  `optional: false`
- At most one `kind: Parent` relationship per node
- Both sides: same `identifier`

### One owned child: Component with `cardinality: one`

Use `kind: Component` with `cardinality: one` when the
owner has at most one child of that kind and the child
is deleted with the owner, such as one management
settings object per device. The server accepts it: verified against
the Infrahub 1.12.6 source, where no check reads the
cardinality of a Component. The Parent side keeps the
same constraints as in any other pair.

```yaml
# Device owns at most one settings object (Component side)
- name: management_settings
  peer: DcimManagementSettings
  kind: Component
  cardinality: one
  optional: true                 # a device can have none
  identifier: "device__management_settings"

# Settings object belongs to its device (Parent side)
- name: device
  peer: DcimDevice
  kind: Parent
  cardinality: one
  optional: false
  identifier: "device__management_settings"
```

Trade-offs to state when you choose it:

- A second child of that kind for the same owner is
  rejected: `cardinality: one` sets a maximum of one
  peer, and the server checks that count when a child
  is added.
- Changing the Component to `cardinality: many` later
  changes the GraphQL shape of the relationship for
  every query, transform, and generator that reads
  it; see
  [relationship-cardinality-consequences](./relationship-cardinality-consequences.md).

### Parent-Side Constraints (enforced server-side)

`infrahubctl schema check` and the server both run
`_validate_parents_one_schema`, which raises on:

| Violation | Error message |
| --------- | ------------- |
| Two or more `kind: Parent` rels on a node | `Only one relationship of type parent is allowed, but all the following are of type parent: [...]` |
| Parent rel with `cardinality: many` | `Relationship of type parent must be cardinality=one` |
| Parent rel with `optional: true` (or unset — relationships default to optional) | `Relationship of type parent must not be optional` |

Why required: a node whose `kind` is structurally a
child (Component on the parent side) is meaningless
without its owner. Allowing the parent link to be
unset would let orphaned children exist, which would
also break cascade-delete semantics on the Component
side. Marking it `optional: false` is what enforces
"every child has a parent" at validation time.

**Common gotcha:** relationships default to
`optional: true` (unlike attributes, which default to
mandatory). For `kind: Parent` you have to set
`optional: false` explicitly — leaving it unset
triggers the error above.

### A clean `schema check` does not prove the pairing

The Parent-side validation above only fires on
relationships declared `kind: Parent`. Model the child
side as a plain `kind: Attribute` (many ↔ one) instead,
and a fresh load passes `schema check` with no
complaint — nothing asserts the child side *must* be
`Parent`. A green check therefore confirms the YAML is
well-formed, not that the ownership shape is right. Use
this as a diagnosis aid, never as permission: when a
check passes, still verify the Component side has a
real `kind: Parent` inverse rather than assuming the
shape is correct.

Reference: [Infrahub Schema Docs](https://docs.infrahub.app)
