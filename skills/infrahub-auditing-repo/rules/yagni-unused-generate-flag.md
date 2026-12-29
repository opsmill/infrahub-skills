---
title: yagni-unused-generate-flag
impact: MEDIUM
ladder_step: 3
tags: audit, yagni, profile, object-template, dead-feature
---

# Rule: yagni-unused-generate-flag

**Severity**: MEDIUM
**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 3 — capability enabled with no consumer

## What It Checks

A node or generic that generates a Profile kind or a template
kind for which the repo contains **no consumer**.

- **Profile kind:** `generate_profile` defaults to `true` on
  nodes and generics. A node or generic that leaves the key out
  generates a `Profile<Kind>` exactly as one that sets
  `generate_profile: true` does. Only `generate_profile: false`
  turns it off.
  The [generic schema model][generic-profile-default] defines
  the default, and [Profile generation][profile-generation]
  includes generics.
- **Template kind:** `generate_template` defaults to `false`.
  Only a node that sets `generate_template: true` generates a
  `Template<Kind>`.

The generated kind advertises a feature nobody uses.

[generic-profile-default]: https://github.com/opsmill/infrahub/blob/834a993ac853a4c80d0d74bd35b18c6f4a8fdfa7/backend/infrahub/core/schema/generated/genericnode_schema.py#L16-L20
[profile-generation]: https://github.com/opsmill/infrahub/blob/834a993ac853a4c80d0d74bd35b18c6f4a8fdfa7/backend/infrahub/core/schema/schema_branch.py#L2649-L2663

## Why it matters

A generated `Profile<Kind>` / `Template<Kind>` kind is a promise:
it invites users toward a workflow. When nothing in the repo
creates, assigns or reads those instances, the capability is
speculative, the classic YAGNI smell of building for a use that
has not arrived. It clutters the schema surface and misleads
readers into thinking a Profile/template workflow exists.

This is advisory (MEDIUM): the schema still loads and nothing
breaks. Flag it so the author either wires up the workflow or
turns the kind off until it is needed.

## Checks

1. List the nodes and generics that generate a Profile kind:
   every one whose `generate_profile` is `true` **or missing**.
   List the nodes that set `generate_template: true`.
2. For each Profile kind, search `objects/` (and any other data
   directories) for a Profile instance of that kind or a
   `profiles:` assignment that references it, and search
   queries, Transforms and Checks for a read of it. None found
   means the Profile kind is unused. Recommend
   `generate_profile: false` on that node or generic.
3. For each `generate_template: true`, search for a template
   instance of the generated kind or an `object_template`
   reference. None found means the flag is unused. Recommend
   removing `generate_template: true`.
4. Decide each kind on its own: a node can have its Profile kind
   in use and its template kind unused.

## What NOT to flag

- Kinds with **any** consumer in the repo (a Profile instance,
  a `profiles:` assignment, a query, Transform or Check reading
  the Profile kind, a template, or an `object_template`
  reference): the feature is in use.
- A node that inherits from a generic whose Profile kind the
  repo uses. A node's object template receives a `profiles`
  relationship when the node or one of its generics generates a
  Profile kind, so the flags on the node and on its generics are
  linked. On Infrahub 1.12.6, a node with
  `generate_profile: false` rejects new Profile assignments,
  including Profiles of its generics. Existing assignments
  were not tested. Do not recommend the flag for that node.
  Ask the author to check its assignments.
- The Profile kind of a node for which
  [`yagni-template-profile-confusion`](yagni-template-profile-confusion.md)
  recommends moving shared values to a Profile. That fix needs
  the Profile kind, so that rule wins: do not recommend
  `generate_profile: false` on the node. An unused
  `generate_template: true` on the same node can still be
  reported.
- A schema file that the repo shows was pulled from the
  Marketplace, for example with a
  `# Pulled with: infrahubctl marketplace get ...` comment.
  `yagni-reuse-existing-marketplace-schema` treats that file as
  the reuse it asks for. A local schema file that only inherits
  from a Marketplace generic is not excluded.
- An entry under `extensions.nodes`. In Infrahub 1.12.7 the
  [extension schema model][extension-schema] accepts only
  `kind`, `attributes` and `relationships` and
  [forbids other fields][extension-forbid], so never recommend
  adding `generate_profile` there. When the repo also defines
  that node or generic itself, decide on that definition.
- Nodes in a schema-only / library package whose data lives in a
  separate repo (state this assumption in the finding if the
  repo is clearly a shared schema library).

[extension-schema]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/core/schema/__init__.py#L37-L44
[extension-forbid]: https://github.com/opsmill/infrahub/blob/infrahub-v1.12.7/backend/infrahub/core/models.py#L411-L415

## Common Issues

- A schema that never sets `generate_profile`, so every node
  generates a Profile kind, with no Profile ever created. Set
  `generate_profile: false` on those nodes until a Profile is
  actually needed.
- `generate_profile: true` added while designing the schema
  "in case we need per-fleet defaults later," with no Profile
  ever created.
- `generate_template: true` left enabled after a prototype
  Object Template was deleted during cleanup, with the flag
  never removed alongside it.

## Finding shape

Emit **one finding per schema file**, not one per node: every
unused kind in a file has the same fix, and a repo with a
hundred nodes would otherwise produce a hundred identical
findings. The `replacement` names each node or generic and the
change for it (`generate_profile: false`, or removing
`generate_template: true`).

When the finding recommends `generate_profile: false`, include
`"instance_check": "required before load"` in that finding.
The `replacement` also says:

- the fix changes the schema in the repo only;
- `generate_profile` has the update mode `validate_constraint`,
  and Infrahub 1.12.6 rejects the schema load if the flag
  changes to false while Profile objects of that kind exist.
  Check a running instance for Profile objects of each kind
  before loading the change.

`{ "rule": "yagni-unused-generate-flag", "severity": "MEDIUM", "ladder_step": 3, "file": "<schema file>", "line": "<n>", "instance_check": "required before load", "replacement": "<per-node change and the instance check>" }`
