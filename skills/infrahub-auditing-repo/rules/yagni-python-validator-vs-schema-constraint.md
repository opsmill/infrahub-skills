---
title: yagni-python-validator-vs-schema-constraint
impact: MEDIUM
ladder_step: 3
tags: audit, yagni, check, schema
---

# Rule: yagni-python-validator-vs-schema-constraint

**Severity**: MEDIUM
**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 3 — Can a schema feature express it?

## What It Checks

Python checks that enforce constraints expressible directly in the
schema: uniqueness (including uniqueness a generic already declares),
optionality, allowed-value sets, regex format (including on each item
of a `List`), the limits of a Number attribute, a peer that must share
the node's parent, a peer that must be of one kind, and the kinds
allowed as a parent in a tree.
A schema constraint runs at load time on every write path; an
equivalent Python check runs only inside the proposed-change pipeline.

## Why it matters

A schema constraint rejects bad data at the source on every write —
proposed changes, API writes, branch merges, ad-hoc SDK calls. The
same constraint as a Python check only fires inside proposed-change
validation, so bad data created via other paths slips in. The check
is also slower to write, slower to run, and silently diverges from the
schema when one is updated without the other. Engineers later have to
guess which one is authoritative.

## Checks

1. Python checks calling `.count()` on a single attribute and raising
   on duplicates → replace with
   `uniqueness_constraints: [["<attr>__value"]]` on the node.
2. Python checks raising on a missing required attribute →
   `optional: false` on the attribute.
3. Python checks validating against a closed set of strings →
   `kind: Dropdown` with `choices`.
4. Python checks running `re.match`/`re.search` on an attribute value →
   `regex: "<pattern>"` on the attribute definition. For a loop over
   the items of a `List` attribute, see check 9.
5. Python checks asserting that a relationship has exactly one peer
   when the schema already declares `cardinality: one`.
6. Python checks that compare a Number attribute, or a number pool
   range for that attribute, against fixed lower and upper limits
   (often a table of limits per kind) →
   `parameters: {min_value: <n>, max_value: <n>}` on the attribute.
   For checks of the configured pool range, see the version limit below.
   Python checks that refuse fixed values or ranges inside those
   limits (reserved IDs, values that are not a multiple of a step) →
   `excluded_values: "<n>,<a>-<b>"` in the same `parameters` block.
   Write `excluded_values` with no spaces and with no overlapping
   ranges; Infrahub refuses both.
7. Python checks that compare the parent of a node (for example its
   device) with the parent of a relationship peer →
   `common_parent: <parent relationship name>` on that relationship.
   Infrahub then refuses, on save, a peer whose parent differs from
   the node's. It reads both parents through the relationship named in
   `common_parent`, so the node and the peer each need a relationship
   of that name with `kind: Parent`; Infrahub refuses the schema or the
   save otherwise. In the finding:
   - Put the `kind: Parent` change on the node's own relationship in
     the proposed schema. A node's relationship to the object that
     owns it (an HSRP group to its device) is that parent, not a
     denormalized copy of the peer's path: keep it.
   - Propose the key only on the relationship whose Python check
     enforces that parent invariant. Each declaration applies only
     to the relationship that defines it.
8. Python checks that report the same value across several kinds
   that inherit one generic, when the generic declares the attribute
   `unique: true` or has a matching uniqueness group from
   `human_friendly_id` or `uniqueness_constraints` → nothing to add.
   The group must match the fields the check compares. A composite
   human-friendly ID enforces uniqueness of the tuple, so it leaves
   a check for duplicates of just one field necessary. Infrahub checks a
   generic's uniqueness across every kind that inherits it, so the
   Python check is dead code; delete it. Flag a schema comment that
   says such uniqueness is per kind: it is wrong.
9. Python loops that run a pattern or a closed set on each item of a
   `List` attribute → `parameters: {regex: "<pattern>"}` on the `List`
   attribute. Infrahub applies the pattern to every item with
   `re.match`, which anchors only at the start, so end the pattern
   with `$` (`^(bgp|ospf)$`, not `^(bgp|ospf)`). Adding a regex to an
   attribute that already holds data can be refused by the
   schema-change validator
   ([opsmill/infrahub#11952](https://github.com/opsmill/infrahub/issues/11952));
   say so in the finding.
10. **Model change.** Python checks that a peer is of one kind, or
    that it has a mode or role value a separate kind could carry →
    a relationship whose `peer` is that concrete kind. Infrahub
    refuses a peer of another kind on save. Declare the relationship
    on the concrete node: a concrete kind cannot narrow the peer of a
    relationship it inherits from a generic, see
    [../../infrahub-managing-schemas/rules/relationship-peer-kind.md](../../infrahub-managing-schemas/rules/relationship-peer-kind.md).
    While the mode is an attribute, the check stays (see "What NOT to
    flag").
11. **Model change.** Python checks that a node in a tree (a location,
    for example) has a parent of an allowed "type" → a
    `hierarchical: true` generic with one kind per level and `parent`
    / `children` on each, as in
    [../../infrahub-managing-schemas/rules/hierarchy-setup.md](../../infrahub-managing-schemas/rules/hierarchy-setup.md).
    If a kind declares its own `parent` or `children` relationship,
    remove it with `state: absent` in a separate load before adding the
    hierarchy. Show each load as a separate YAML document in
    `schema_change`. If narrowing the peer suffices, use check 10.
    Set `parent: ""` on the root. With `parent: null`, Infrahub defaults
    to the hierarchy generic and allows a parent. The empty string works
    for new kinds throughout 1.12. Updating an existing kind requires
    Infrahub 1.12.5 or later. On 1.12.0 through 1.12.4, narrow the
    concrete relationship's `peer` instead if that enforces the check.
    Existing links to other kinds can block the update.
    For other levels, Infrahub makes
    `parent` refuse other kinds and makes it mandatory unless it
    names the node's own kind or a generic. Two limits:
    - `children` restricts nothing, so only `parent` replaces the
      check.
    - A level that may contain itself (a region inside a region) names
      the generic as `parent`, because naming its own kind stopped the
      web UI list page of that kind from rendering
      ([opsmill/infrahub#11953](https://github.com/opsmill/infrahub/issues/11953)).
      Its parent's kind then still needs a Python check.

Checks 10 and 11 need a schema migration, not one key. Say so in the
finding, so the reader can weigh them against the one-key fixes.

## Finding fields

List the affected attributes by qualified name, such as
`SecurityZone.zone_id`, and show the proposed schema edit as YAML.
For a table of Python limits, identify separately the entries whose
limits the schema already enforces.

When emitting JSON findings, use these fields:

- `schema_change` holds the YAML to add or change. Leave it empty
  when the existing schema already enforces the rule.
- `existing_schema` holds the YAML showing the existing constraint
  that makes the Python check redundant, such as a generic's
  uniqueness declaration. Leave it empty when no such constraint applies.
- `attributes` lists the affected attributes as `Kind.attribute` names.
- `covered_attributes` lists the `Kind.attribute` names whose Python
  table entries can be removed because the schema covers them.
- `migration` records a caveat alongside the schema change. Use
  `existing-data-may-block-regex` when adding a List regex to an
  attribute that already holds data, or `schema-migration-required`
  for the peer-kind and hierarchy model changes. Explain the caveat
  in the recommendation.

## Number limits: report each limit against the schema

Infrahub checks `min_value`, `max_value` and `excluded_values` on
every save, as long as `schema_strict_mode` is on (the default). From
Infrahub 1.12 it also refuses a configured `CoreNumberPool` range
outside the attribute's `min_value` or `max_value`. On earlier
versions, an allocation can stay within the attribute bounds even
when the configured range extends past them.

A Python table of limits and the schema drift apart, so the finding
compares them, attribute by attribute:

- **The schema sets the same limits**: the Python entry can be
  deleted when the schema enforces the same checks. Before Infrahub
  1.12, retain the Python pool-range check if it enforces bounds on
  the configured range, including the lower bound. On 1.12 and later,
  the schema also covers those pool bounds.
- **The schema sets no limits**: add `min_value` and `max_value`
  first, then delete the Python entry where the schema covers it.
  The same version distinction applies to pool bounds. Until the
  limits are added, a save through the API or a branch merge accepts
  any value.
- **The schema sets limits that the table leaves out**, such as an
  attribute a number pool allocates: list that attribute in the
  finding too. It shows the table and the schema have already
  diverged, so the table is not the authority it looks like.

Look at every Number attribute with `parameters` in the schema, and
at every attribute a number pool allocates, not only the attributes
the Python table names. The third case is invisible from the table
alone.

## Naming the replacement precisely

The suggested replacement has to say **which kind** the
constraint goes on, because the layer changes the
semantics:

- **On a concrete kind**, the constraint is scoped to
  that kind.
- **On a generic**, it is enforced across *every* kind
  that inherits it, and a concrete kind cannot narrow
  it back. Two objects of different implementers then
  cannot share the constrained values.

So "move this uniqueness check into the schema" is an
incomplete finding if the check only ever ran against
one kind and the obvious home looks like a shared
generic. Say the concrete kind unless the intent really
is estate-wide uniqueness. When the generic already
declares the uniqueness and the check looks across its
kinds, there is nothing to move: see check 8.

The same applies to the relationship form: a
relationship is only usable in a constraint if it is
cardinality one, mandatory, and referenced bare. If the
check guards an *optional* relationship, the schema
cannot express it and the finding does not apply. See
[../../infrahub-managing-schemas/rules/uniqueness-constraints.md](../../infrahub-managing-schemas/rules/uniqueness-constraints.md).

## What NOT to flag

- Cross-node business rules ("device count per location equals
  rack-unit total"). These require relationship traversal and cannot
  be expressed as single-attribute schema constraints. Traversal that
  only compares the parents of two nodes, checks the kind of a peer,
  or compares a value across the kinds of one generic is not in this
  group: checks 7, 10 and 8 cover it.
- Uniqueness checks over an **optional** relationship, or over a
  `cardinality: many` relationship. The schema rejects both at load,
  so there is no cheaper layer to move to.
- Uniqueness checks over an **optional attribute** where more than one
  row legitimately leaves it unset. An unset value is compared as the
  literal `"NULL"`, so the constraint would permit only one such row.
- Stateful checks that depend on prior-branch data or out-of-band
  state.
- Checks that emit warnings via `level: WARN` rather than errors —
  schema-level rejection has no warning mode.
- Checks whose validation depends on the value of *another* attribute
  on the same node (conditional regex, conditional optional, a maximum
  that depends on a type attribute). For example, keep a check that
  sets an MTU limit based on interface type. Check 10 restricts which
  kind a relationship can point to.

## Common Issues

- A node ships with `uniqueness_constraints` *and* a Python check
  doing the same uniqueness assertion. The Python check is dead code;
  delete it and the matching `.gql` query.
- A Python check importing `re` to validate a fixed pattern that
  could live on the attribute as `regex: "..."`.
- A check raising on `value not in {"active", "draft", "retired"}`
  when the schema field could be `kind: Dropdown` with the same
  choices.
- A table such as `{"IpamVlan": ("vlan_id", 1, 4094)}` checked
  against values and pool ranges, while `vlan_id` has no `min_value`
  or `max_value` in the schema.
