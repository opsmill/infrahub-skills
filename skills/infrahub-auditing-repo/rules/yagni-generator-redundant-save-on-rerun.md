---
title: yagni-generator-redundant-save-on-rerun
impact: LOW
ladder_step: 4
tags: audit, yagni, generator, save, tracking, add_related_nodes, rerun
---

# Rule: yagni-generator-redundant-save-on-rerun

**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 4, with the other Generator rule about API
calls, [yagni-generator-query-shape-too-broad](./yagni-generator-query-shape-too-broad.md)

## What It Checks

A Generator that fetches an output it owns, sets values on it
that do not change between runs, and then calls `save()` on
every run. On a rerun for an unchanged target the save sends a
write that changes nothing. The run can compare the stored
values first and, when they match, keep the node in its
tracking group without the write.

## Why it matters

`save(allow_upsert=True)` prevents duplicates, but it still
sends one mutation per output on every run. Most Generator
runs are reruns on a target that has not changed, so these
writes are the bulk of the run's API calls and do nothing.

Skipping the save is not free. In infrahub-sdk 1.25.0,
`InfrahubNode.save()` is what adds the node to the run's
tracking group, and cleanup at the end of a successful run
deletes every previous member the run did not add. A run that
skips the save of a node it does not add another way deletes
that node. That is why the finding needs all three pieces of
evidence below, and why the fix always pairs the skipped save
with `add_related_nodes`. See
[tracking-idempotent](../../infrahub-managing-generators/rules/tracking-idempotent.md)
in the Generator skill for how tracking and cleanup work.

## Checks

Flag an unconditional `save()` on a Generator-owned output only
when the audit can show all three, and cite all three in the
finding's evidence:

1. **The lookup.** The Generator fetches the existing node
   before the save (`self.client.get(..., raise_when_missing=False)`
   or an equivalent query), so the node's `id` is known on a
   rerun without the save.
2. **The values are the same on an unchanged rerun.** Every
   value the run sets before the save comes from the target's
   data or from constants, so a rerun for the same target
   writes the values the lookup returned.
3. **The SDK keeps the node tracked without the save.** The
   repository's SDK has `self.client.group_context.add_related_nodes(ids=[node.id])`.
   In infrahub-sdk 1.25.0 it adds the ids to the run's
   tracking group with no write, and cleanup keeps every node
   the run added. Outside a tracking run the call does nothing.

Cite the line of the `save()` call as the finding's `line`.

The fix the finding names: compare the stored values with the
desired ones; when they differ, or the node did not exist, set
them and save as before; when they match, call
`await self.client.group_context.add_related_nodes(ids=[node.id])`
instead of the save.

## What NOT to flag

- A save with no lookup before it, such as
  `self.client.create(...)` followed by `save(allow_upsert=True)`.
  The run has no `id` without the save, so skipping it drops the
  node from the tracking group and cleanup deletes it.
- A save that reserves a resource from a pool: an attribute
  assigned a `CoreNumberPool`, or `from_pool` data. The save is
  the allocation.
- A save that also writes a value that changes between runs
  (a counter, a timestamp, an allocation result).
- A reconciliation or recovery write only when the code or a
  comment explicitly shows that the save repairs manual changes
  or completes a failed run. An unconditional save of a constant
  value alone does not establish recovery intent.
- A node shared between targets and saved with
  `update_group_context=False`. It stays outside the
  Generator's tracking group by design; adding it with
  `add_related_nodes` would make the run own it.
- Any case where one of the three checks above cannot be shown
  on the repository's SDK version.

## Common Issues

- A management interface fetched by name, its description set
  to `f"Management for {site_name}"`, then saved on every run.
  The id is known from the lookup and the description is the
  same on every rerun: flag the save.

Never recommend:

- Skipping the save without `add_related_nodes` for the same
  node.
- Adding every previous member of the group
  (`add_related_nodes(ids=previous.members.peer_ids)`) on a
  normal run. That keeps outputs the design no longer needs.
  It is correct only for the empty-input case in
  [tracking-idempotent](../../infrahub-managing-generators/rules/tracking-idempotent.md#a-run-that-saves-nothing-deletes-the-previous-output).
- Removing a pool reservation, a reconciliation write or a
  recovery write.

Running independent reads together and the order of
allocations are not part of this rule; do not flag them.
