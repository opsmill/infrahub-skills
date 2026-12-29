---
title: Tracking System and Idempotent Behavior
impact: HIGH
tags: tracking, idempotent, delete_unused_nodes, allow_upsert, update_group_context, shared-objects
---

## Tracking System and Idempotent Behavior

Impact: HIGH

`run()` wraps `generate()` in a tracking context
with `delete_unused_nodes=True`, so the generator's
output is treated as the desired state for its
target.

### Why it matters

Generators are stateful: a re-run cleans up objects
from the previous run that weren't recreated this
time, which is what lets the generator "drive" the
target instead of just accumulating data. That only
works if **every `save()` reachable from
`generate()`** uses `allow_upsert=True`, and the word
reachable is load-bearing. A `save()` inside a shared
helper, a `src/` utility, or anything the generator
imports is a tracking decision too, made on that
generator's behalf. Without upsert, the second run
errors on the first existing object and aborts,
leaving the tracking group half-updated. The flip
side is that a buggy generator (one that skips
objects it shouldn't, or narrows its target too far)
can delete real data on the next run; the tracking
group is the blast radius, so keeping `generate()`
deterministic and defensive about empty input matters
more here than in checks or transforms.

### How Tracking Works

1. Objects created/updated during `generate()` are tracked
2. Objects from a previous run that are NOT created/updated
   in the current run are automatically deleted
3. When the deleted object's kind is `branch: agnostic`
   ([branch-agnostic nodes](../../infrahub-managing-schemas/rules/attribute-branch-agnostic.md)),
   the delete applies to every branch at once, including the
   default branch, even when the generator runs on another
   branch. A branch run does not protect it. An object of
   such a kind that must outlive the generator producing it
   stays out of the group, by one of the
   [three ways to honour it](#three-ways-to-honour-it)
4. This ensures idempotent behavior: re-running a generator
   cleans up stale objects

### A run that saves nothing deletes the previous output

From infrahub-sdk 1.24.0 (bundled with Infrahub 1.12.0),
step 2 applies to a run that saves nothing too: it deletes
every object the previous run with the same parameters
created. Before 1.24.0 such a run deleted nothing, so a
quiet `return` on empty input was safe there and is not
any more.

Cleanup runs only when `generate()` finishes. When an empty
input means something is wrong or not ready (an import in
progress, a query that matched nothing), raise instead of
returning:

```python
racks = pod["racks"]["edges"]
if not racks:
    raise ValueError(f"pod {pod['name']['value']} has no racks; keeping the previous leaves")
```

The run fails and the previous output stays. If a failed
run is not acceptable, keep the previous output on purpose
by adding the previous run's members to this run before
returning:

```python
if not racks:
    previous = await self.client.group_context.get_group()
    if previous:
        await self.client.group_context.add_related_nodes(ids=previous.members.peer_ids)
    return
```

When the design really has nothing left (a decommission),
let the run finish normally: deleting the old objects is
the point.

### Why `allow_upsert=True` Is Essential

**Incorrect -- without upsert (fails on re-run):**

```python
device = await self.client.create(
    kind="DcimDevice",
    data={"name": "spine-01"},
)
await device.save()  # Fails if spine-01 already exists!
```

**Correct -- idempotent with upsert:**

```python
device = await self.client.create(
    kind="DcimDevice",
    data={"name": "spine-01"},
)
await device.save(allow_upsert=True)  # Creates or updates
```

### Implications

- If you remove an element from your design, re-running
  the generator will automatically delete the
  corresponding objects
- All objects created within a single `generate()` run
  are part of the same tracking group
- Objects not touched in the current run are considered
  stale and removed

## The Tracking Group Is Per Target, Not Per Generator

The group's name is the generator definition's
identifier plus a hash of the **run parameters**. Since
the parameters differ per target, **two targets produce
two groups**, and each one's cleanup set is computed
only against its own previous membership.

That matters as soon as one object is reachable from
more than one target.

### An upsert claims ownership just as a create does

**Every `save()` adds the node to the current run's
group, including an upsert of a node that already
existed.** The call is unconditional: `save()` runs the
create-or-update, then adds the node to the group
context regardless of which branch it took.

This is the fact that makes a shared object dangerous,
and it is the opposite of the natural reading. An upsert
looks like idempotent housekeeping. It is a claim of
ownership.

```python
# WRONG. Target A's run and target B's run both do this,
# and whichever runs last owns the container. When A
# stops producing it, A's cleanup deletes it out from
# under B.
container = await self.client.create(
    kind="NetContainer", data={"name": "shared-trunk"},
)
await container.save(allow_upsert=True)   # claims it
```

```python
# RIGHT, for a container no earlier run saved. The same
# write, opted out of the run's tracking group, so neither
# run claims the container. If an earlier run saved it,
# also remove it from the group: see "An object an earlier
# run already claimed" below.
container = await self.client.create(
    kind="NetContainer", data={"name": "shared-trunk"},
)
await container.save(allow_upsert=True, update_group_context=False)
```

The trade is in the second comment: nothing cleans it up
either. [Three ways to honour it](#three-ways-to-honour-it)
below covers the other options, and
[An object an earlier run already claimed](#an-object-an-earlier-run-already-claimed)
covers a container an earlier run already saved.

### The failure is a refusal, not a changed output set

The obvious danger is a generator whose output *varies*
between runs. A shared object is worse, because the
generator's output does not vary at all:

- Target A's run creates the shared container. Target
  B's run nests a child under it. **Re-running A leaves
  both intact.** This is the case a developer tests, and
  it looks safe.
- Later, A's run takes a refusal path and stops writing
  the shared container. **The container is deleted**, and
  B's child is left with an empty parent relationship.

The second case is reachable by a refusal, a
de-provision or a re-route — none of which look like
"the generator's output set changed". And because the
relationship carries `on_delete: no-action`, the
sibling's child is **orphaned rather than deleted**:
nothing cascades, nothing errors, and the data is simply
wrong. That is the quieter of the two possible failures.

### The ownership test

> A generator may write an object only if that object
> belongs to the target the run is for. If two targets
> can both reach an object, the object belongs to
> neither.

### Three ways to honour it

1. **Create the shared object outside the generator** —
   in an object data file, or a separate one-off
   generator with its own single target.

2. **Opt out of tracking for that save**, as in the
   RIGHT block above:

   ```python
   await container.save(allow_upsert=True, update_group_context=False)
   ```

   The node is written and **not** added to this run's
   group. Note this also means nothing cleans it up: that
   is the trade.

3. **Write it with `add_relationships()`**, which does not
   enter the group at all:

   ```python
   await container.add_relationships(
       relation_to_update="children", related_nodes=[child.id]
   )
   ```

   The method goes straight to a server-side RelationshipAdd
   and never calls the group context, so this run does not
   claim the node. It takes **no** `update_group_context` parameter:
   passing one raises `TypeError`. Same trade as option 2,
   nothing cleans the node up. See
   [python-concurrent-relationship-writes.md](python-concurrent-relationship-writes.md).

`update_group_context=False` is checked before anything
else, so it wins over the client's tracking mode (the
`is not False` guard). `.save()` claims the node for the
run's tracking group after create or update;
`add_relationships()` does not touch the group at all.

### An object an earlier run already claimed

All three options keep the object out of *this* run's
members. None removes it from the group, where an earlier
run's ordinary `save()` put it. Cleanup deletes the group's
previous members that this run did not track, so on an
existing generator the first run with the change deletes
the object the change was meant to protect.

Remove the object from the group in the same change, during
the run:

```python
group = await self.client.group_context.get_group()
if group and container.id in group.members.peer_ids:
    await group.remove_relationships(
        relation_to_update="members", related_nodes=[container.id]
    )
```

Cleanup reads the group after `generate()` returns, so a
removal during the run is in time. The group is per target,
so each target's run removes the object from its own group.
Once every target has run, the step does nothing.

### Audit the saves you can reach, not the ones you can see

Auditing the `save()` calls in the generator file is not
the audit. Every `save()` reachable from `generate()` is a
tracking decision, and shared helpers are the dangerous
case because the right answer differs per caller: a
generator that owns the objects it addresses should track
them, while one that merely addresses somebody else's
should not.

```bash
# Every save reachable from the generator, not only its own file.
grep -rn "\.save(" generators/ src/
```

A real incident: a generator's own file passed
`update_group_context=False` on every `save()` and was
still wrong, because the /31 addressing went through a
shared helper that saved both ends with the default. The
run that moved a server stopped producing one leaf port,
and cleanup deleted it. That port belonged to the rack
generator.

### What cleanup actually deletes

Only members of *that one group* that are absent from
*this* run, and only when `delete_unused_nodes` is set:

```text
to_delete = previous_group.members - nodes_saved_this_run
```

A node that was never added to any group appears in
neither set and cannot be reclaimed — which is precisely
why the opt-out is safe for a genuinely shared object.
To find outputs that are in no group, such as objects
saved by a run that failed before the group was updated,
record the design object in an attribute's `source`; see
[tracking-output-source.md](tracking-output-source.md).

Verified against infrahub-sdk 1.24.0, including a run that
saves nothing (see
[A run that saves nothing deletes the previous output](#a-run-that-saves-nothing-deletes-the-previous-output)).
Before 1.24.0 a run that saved nothing skipped cleanup.
The removal step for an object an earlier run claimed is
verified against the SDK source only, in 1.24.0 and in the
SDK bundled with Infrahub 1.11.12.

Reference:
[registration-config.md](registration-config.md),
[Infrahub Generator Docs](https://docs.infrahub.app)
