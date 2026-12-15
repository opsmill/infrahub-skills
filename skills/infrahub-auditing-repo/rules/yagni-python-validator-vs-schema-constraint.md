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
schema: uniqueness, optionality, allowed-value sets, regex format, and
the limits of a Number attribute.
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
   `regex: "<pattern>"` on the attribute definition.
5. Python checks asserting that a relationship has exactly one peer
   when the schema already declares `cardinality: one`.
6. Python checks that compare a Number attribute, or a number pool
   range for that attribute, against fixed lower and upper limits
   (often a table of limits per kind) →
   `parameters: {min_value: <n>, max_value: <n>}` on the attribute.
   Python checks that refuse fixed values or ranges inside those
   limits (reserved IDs, values that are not a multiple of a step) →
   `excluded_values: "<n>,<a>-<b>"` in the same `parameters` block.
   Write `excluded_values` with no spaces and with no overlapping
   ranges; Infrahub refuses both.

## Number limits: report each limit against the schema

Infrahub checks `min_value`, `max_value` and `excluded_values` on
every save, as long as `schema_strict_mode` is on (the default). From
Infrahub 1.12 it also refuses a `CoreNumberPool` range outside the
attribute's `min_value` or `max_value`; before 1.12, a pool only stops
allocating at `max_value`.

A Python table of limits and the schema drift apart, so the finding
compares them, attribute by attribute:

- **The schema sets the same limits**: the Python entry can be
  deleted. Say so; there is no schema change.
- **The schema sets no limits**: add `min_value` and `max_value`
  first, then delete the Python entry. Until then, a save through the
  API or a branch merge accepts any value.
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
is estate-wide uniqueness.

The same applies to the relationship form: a
relationship is only usable in a constraint if it is
cardinality one, mandatory, and referenced bare. If the
check guards an *optional* relationship, the schema
cannot express it and the finding does not apply. See
[../../infrahub-managing-schemas/rules/uniqueness-constraints.md](../../infrahub-managing-schemas/rules/uniqueness-constraints.md).

## What NOT to flag

- Cross-node business rules ("device count per location equals
  rack-unit total"). These require relationship traversal and cannot
  be expressed as single-attribute schema constraints.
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
  that depends on a type attribute).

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
