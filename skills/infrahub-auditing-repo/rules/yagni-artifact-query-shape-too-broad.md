---
title: yagni-artifact-query-shape-too-broad
impact: LOW
ladder_step: 4
tags: audit, yagni, transform, artifact, query-shape, target-selection
---

# Rule: yagni-artifact-query-shape-too-broad

**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 4 — Can a relationship traversal answer it?

## What It Checks

An artifact whose stored query reads a shared collection,
such as every VLAN in a site, while its template prints
only the members the rendered target uses, and the
schema already has a narrower path from the target to
those members.

## Why it matters

When a Proposed Change runs artifact checks, Infrahub
picks the targets a change affects from the stored
query, not from the template. A query that reads the
whole collection makes every target depend on every
member, so one VLAN rename checks the startup config of
every switch in the site. The rendered output is right,
so nothing fails: the cost shows up only as extra checks
on every data change. Narrowing the query fixes it
without a schema change.

How to write the narrower query, and how to validate it,
is in
[../../infrahub-managing-transforms/rules/queries-scope-to-artifact-target.md](../../infrahub-managing-transforms/rules/queries-scope-to-artifact-target.md).
Link to it from the finding instead of restating it.

## Checks

Resolve each artifact definition before judging it:

1. In `.infrahub.yml`, read the `artifact_definitions`
   entry: its `parameters` mapping (for example
   `switch: name__value`), its `targets` group and its
   `transformation`.
2. Follow the transformation to its `jinja2_transforms`
   or `python_transforms` entry, then to the query file
   and the template or Python file.
3. In the query, find the collection it reads through a
   shared node (a site's `vlans`, a group's `members`).
4. In the renderer, find how that collection is used.
   Flag only when the renderer prints a subset of it
   chosen by values the target itself holds, such as a
   filter on the VLAN IDs of the target's ports.
5. In the current schema, find the relationship path
   from the target's kind that reaches every member the
   renderer prints, with the fields it prints. The path
   must exist on that kind, not on a sibling kind.

Emit the finding only when all five hold and the fix
changes the query and the renderer alone. The finding
cites all four pieces of evidence together:

- the parameter mapping of the artifact definition
- the broad selection in the query file
- the filter in the renderer, by file
- the narrower schema path, by kind and relationship

Its `replacement` names that path, and advises a
separate validation run: render a target that uses a
member and one that does not, then check which targets
a data-only Proposed Change selects. Do not promise a
target count or a speedup. Both depend on the release,
the data and the worker count, none of which an audit
measures.

## What NOT to flag

- **An inventory.** A report that lists every member of
  the collection needs every member.
- **A renderer that consumes the shared state**, such as
  a distribution switch that declares every site VLAN or
  allows them all on a trunk. Narrowing it changes the
  output.
- **No narrower path on the target's kind.** If the
  members are reachable only through the shared node, or
  only from another kind, the fix is a schema change and
  this rule does not apply.
- **Unclear renderer use.** When the template or Python
  passes the collection on to an include, a macro or a
  helper you cannot resolve, say so instead of flagging.
- **Depth alone.** A deep query, a site relationship or
  a long traversal is not an overfetch. The test is
  whether the renderer prints only part of what the
  query reads.

Generators have their own rule:
[yagni-generator-query-shape-too-broad.md](./yagni-generator-query-shape-too-broad.md).

## Read-only

The audit does not edit the query, open a branch or open
a Proposed Change to measure the effect. The validation
run belongs to whoever applies the fix. See
[audit-is-read-only.md](./audit-is-read-only.md).

## Common Issues

- A switch startup config selects
  `site { node { vlans { ... } } }` and the template
  keeps the VLANs whose `vlan_id` appears on the
  switch's ports, while `ports.access_vlan` and
  `ports.tagged_vlans` already reach the same VLANs.
