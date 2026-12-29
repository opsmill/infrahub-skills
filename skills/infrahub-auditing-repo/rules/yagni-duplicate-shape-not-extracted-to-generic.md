---
title: yagni-duplicate-shape-not-extracted-to-generic
impact: MEDIUM
ladder_step: 2
tags: audit, yagni, schema, generic
---

# Rule: yagni-duplicate-shape-not-extracted-to-generic

**Severity**: MEDIUM
**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 2 — Already in this codebase?

## What It Checks

Three or more nodes that share the same attribute set (and often the
same relationships) without extracting the shared shape into a
generic with `inherit_from`. The duplication is data the schema is
forcing reviewers to keep in sync by hand.

## Why it matters

When `name`, `status`, `description`, `owner` appear identically on
six nodes, a change to one (rename, type tightening, new default)
silently diverges the others. Schema reviews stop catching the drift
once it spans more than two files. A generic centralises the shape
in one place; nodes pick it up via `inherit_from`, which is the
mechanism the platform expects. Indexing, GraphQL fragment reuse, and
SDK type generation also collapse to one definition instead of N.

## Checks

1. Three or more nodes whose attribute lists are >70% identical by
   name and kind. Likely candidates for a shared generic. A Dropdown
   with a different choice list, or a relationship with a different
   peer, still counts toward the match: list that kind's file in `sites` and
   record the difference as a feasibility blocker below.
2. Repeated attribute blocks across nodes for `name`, `description`,
   `status`, `owner`, `notes` — the canonical "common metadata"
   bundle. Move to a `Generic` base.
3. Two or more nodes already inheriting from the same generic that
   duplicate *additional* attributes between themselves. Assess hoisting
   the shared additional attributes onto that existing generic using
   gate item 4 below.
4. Pairs of nodes with identical relationship blocks (peer kinds,
   identifiers, cardinality) — the relationship belongs on a shared
   generic.

## What the finding must disclose

Extracting a generic is cheap and usually right, but it
is not free, and two of the costs are invisible until
after the hierarchy is written. A finding that only says
"extract a generic" hands the reader a surprise. Name
these alongside the recommendation:

1. **A relationship moved onto a generic has its peer
   frozen there.** No inheriting kind can narrow or widen
   it, from either side. So if the sibling nodes have
   relationships that ought to pair up precisely
   (`OpticalPort` only ever attaches to `OpticalDevice`),
   extracting the relationship to the generic makes that
   pairing **inexpressible in the schema** — it has to
   move to a Python check or go unenforced. Hierarchy
   relationships are exempt. See
   [../../infrahub-managing-schemas/rules/relationship-peer-kind.md](../../infrahub-managing-schemas/rules/relationship-peer-kind.md).
2. **The generic's implementer set becomes a published
   interface.** Every query rooted on the generic, every
   uniqueness constraint declared on it, and every
   consumer that sums or filters over it now answers
   differently, and adding the next implementer changes
   those answers again with no migration and no
   validation to flag it.
3. **A Dropdown moved onto a generic can drift.** A
   concrete kind that overrides it to add a default must
   restate the whole choice list, and a stale or invented
   list loads silently.

None of this makes the finding wrong. It means the
suggested replacement should say *which* attributes and
relationships to hoist, and should leave a precisely
paired relationship on the concrete kinds rather than
sweeping it up with the rest.

## Feasibility gate

`feasibility` is the finding's verdict on the extraction
being assessed. It defaults to `clear (unverified)`. A finding
may only label itself `clear` once it has checked and reported
each applicable item below. Check item 4 only when assessing
a hoist onto an existing generic.

1. **Every member's `identifier`** for each relationship
   proposed for hoisting.

2. **Every member's `peer` kind** for those same
   relationships.

3. **Whether any node-level setting being hoisted**
   (`human_friendly_id`, `uniqueness_constraints`,
   `display_label`, `order_by`) **traverses a
   relationship that is staying put.** If it does, it
   cannot move either.

4. **The existing generic's implementer set.** Name the
   generic being assessed and list every kind that inherits it,
   including kinds in other schema files, vendored kinds, and
   Marketplace kinds. Every kind in that list receives what is
   hoisted. If the list holds a kind outside the
   duplicating set, hoisting adds the fields to a kind
   they do not apply to, so the verdict is
   `blocked-target-generic-has-other-implementers` for the
   existing generic. In the replacement, put the shared fields
   on a new generic and add it to the `inherit_from` of only the
   duplicating kinds.
   The verdict still applies to the existing generic.
   On Infrahub 1.12.5, a test with identical field definitions
   preserved stored values when the kinds inherited the new generic
   and their local definitions were marked `state: absent`.
   Recommend the scoped generic even when the migration is untested.
   Give the migration status its own entry in `verified_against`.
   Use exactly `migration unverified` unless existing evidence confirms
   the migration preserved the intended inheritance and stored values.
   Only then use `migration verified` and cite the evidence separately.
   Put any explanation in the finding's `migration_reason` field.

   For an already-loaded schema, add `operator_steps` to the same
   finding's `replacement`. Leave these steps to the operator.
   Never run them during the read-only audit.

   1. Set `data` to `representative existing data`. Give the schema
      validation command in `check` with a concrete test branch name.
   2. Set `review` to `migration errors`. The operator must inspect
      the output and run `on_success` on that branch only if validation passes.
   3. In `verify`, list both `inheritance` and `stored values before and after`.

   Add these fields alongside the proposed generic, attributes and
   implementers. Keep the labels fixed and substitute the test branch
   name in both commands.

   ```json
   {
     "verified_against": ["migration unverified"],
     "migration_reason": "No instance was available.",
     "replacement": {
       "operator_steps": {
         "data": "representative existing data",
         "check": "infrahubctl schema check schemas/ --branch migration-test",
         "review": "migration errors",
         "on_success": "infrahubctl schema load schemas/ --branch migration-test",
         "verify": ["inheritance", "stored values before and after"]
       }
     }
   }
   ```

**Differing identifiers or differing peers make the
relationship non-hoistable.** One generic edge means one
identifier, so hoisting collapses several distinct
parent edges into one and collides the reverse
relationships on the other side. It does this silently,
per
[relationship-identifiers](../../infrahub-managing-schemas/rules/relationship-identifiers.md),
which is CRITICAL for exactly this reason. Identifiers
are also immutable once loaded, so the mistake is
expensive to retrofit on a live instance.

When the relationship is blocked, **reduce the finding
to the attributes rather than dropping it.** The
duplication the rule exists to remove is still there,
and the attributes still share a definition.

**Enumerate every member that declares a field before
proposing to hoist it**, including members whose
declaration differs. A third kind carrying a narrower
choice list is a blocker, not a detail: hoisting the
wider list silently widens what that kind accepts. List
each declaring kind's file in `sites`, per
[audit-cites-all-reference-sites](./audit-cites-all-reference-sites.md).

Verdicts:

| `feasibility` | Meaning |
| ------------- | ------- |
| `clear (unverified)` | Default. One or more applicable checks were skipped or unreported, so the reader must re-derive the finding before acting on it |
| `clear` | All applicable checks ran and were reported, and the extraction is performable as described |
| `blocked-differing-identifiers` | Members declare the relationship under different identifiers |
| `blocked-differing-peers` | Members point the relationship at different peer kinds |
| `blocked-setting-traverses-unhoisted-rel` | A hoisted node-level setting traverses a relationship that is staying on the concrete kinds |
| `blocked-target-generic-has-other-implementers` | The existing generic assessed for hoisting is inherited by a kind outside the duplicating set |

**More than one blocker can apply at once, and any of
them is a correct verdict.** A member set that declares
three identifiers often also peers two different kinds,
because both follow from the same modelling choice. The
blockers carry no precedence: report the one you would
have to undo first, and name the others in the finding
rather than picking silently. A reader needs to know the
extraction is blocked and why; which blocker was written
in the field does not change what they do next.

**The verdict names the blocker, not the outcome.** When
the relationship is blocked and the finding is reduced
to attributes, the verdict is still the `blocked-` reason
that caused the reduction, and the reduction itself is
described in the replacement. An implementer reading
"reduced to attributes" learns what to do; only the
blocker tells them why, and whether it also applies to
the next extraction they attempt.

The distinction is what lets an implementer know which
findings to re-derive. Two extraction findings in one
audit, one respecting identifiers and one not, had
completely different outcomes: the first was
implementable nearly in full, the second had to be cut
to a fraction.

## What NOT to flag

- Two nodes sharing one or two trivial attributes (`name`,
  `description`). The cost of a generic exceeds the duplication.
- A relationship whose peer differs meaningfully per sibling, where
  the pairing is the point. Hoisting it to a generic would erase a
  constraint the schema is currently enforcing.
- Nodes that share attribute *names* but differ in attribute kind
  (one's `id` is `Text`, another's is `Number`) or in constraints
  other than a Dropdown choice list (`unique`, `optional`,
  `max_length`, `regex`, a default value). They aren't the same
  shape. A different choice list on a Dropdown, or a different peer on
  a relationship that is not the pairing above, is not a reason to
  skip the finding: it still counts toward check 1, and is recorded as
  a feasibility blocker (`blocked-differing-peers` for a peer).
- Nodes already inheriting from `opsmill/schema-library` generics
  where the shared attributes come from the library — that's reuse,
  not duplication.
- Domain-specific generics that exist for documentation purposes
  even when only one node currently inherits them (the second
  consumer is planned).

## Common Issues

- Six device-type nodes (`DeviceSpine`, `DeviceLeaf`, `DeviceEdge`,
  ...) each repeating the same 10 attributes. One `DeviceCommon`
  generic + six minimal nodes.
- A new node copy-pasted from an existing one without converting the
  shared block to inheritance.
- `Site`, `Region`, `Country` repeating the same metadata fields
  instead of inheriting from a `LocationBase` generic.
