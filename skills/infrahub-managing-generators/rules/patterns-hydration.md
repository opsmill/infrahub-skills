---
title: Response-Driven Hydration via InfrahubNode.from_graphql
impact: HIGH
tags: from_graphql, hydration, refactor, detection, round-trips, filters, populate_store, only, peer
---

## Response-Driven Hydration via `InfrahubNode.from_graphql`

Impact: HIGH

`InfrahubNode.from_graphql(client, branch, data)` hydrates a
typed `InfrahubNode` directly from a GraphQL response payload,
avoiding a second `client.get()` round trip per peer. A
generator that iterates `N` peers from the cascade query and
re-fetches each one issues `N + 1` round trips; the same
generator using `from_graphql` issues `1`.

This rule is **detection-focused**: it tells you how to find
generators that should adopt the pattern, what query coverage
is required, and how to apply the refactor mechanically.

Start from where the data comes from. Peers that the query
response already holds are hydrated with `from_graphql`, as
below. Records the query cannot return are read in one batch
per kind, as [Lookups outside the response](#lookups-outside-the-response)
shows.

### Why it matters

Generators run on every proposed change touching the target
group and again after merge. For wide fan-out designs (a
topology with dozens of devices, a segment touching every
leaf), the `N + 1` cost compounds quickly — both in wall-clock
time and in pressure on the GraphQL endpoint. The fetched
payload already contains everything the typed peer needs;
re-fetching is purely wasted work.

The pattern is also clearer at the call site: the loop body
operates on a typed `InfrahubNode`, not on raw
`edge["node"][<attr>]["value"]` dictionary access.

### Decision tree — should this generator use `from_graphql`?

Apply in order:

1. **Does `generate()` iterate `data[<Kind>]["edges"]` or
   nested `…["edges"][0]["node"][<rel>]["edges"]`?**
   - YES → continue to (2)
   - NO → `from_graphql` doesn't apply. The generator likely
     creates new nodes via `client.create()` or fetches via
     `client.filters()`. A `filters()` call is fine once per
     kind; one call per loop item is the same `N + 1` cost.
     Read [Lookups outside the response](#lookups-outside-the-response).

2. **Inside the loop, does the code call
   `self.client.get(kind=…, hfid=…)` or `(kind=…, id=…)` on
   the peer it just iterated?**
   - YES → **strong refactor candidate**. The `client.get` is
     a wasted round trip; the peer's data is already in
     `data`.
   - NO → check (3).

3. **Does the loop body only set 1–2 attributes and call
   `.save()`?**
   - YES → still a candidate, but verify the response payload
     has enough fields for the `from_graphql` constructor
     (must include `__typename` — see "Query coverage" below).
   - NO → if the loop navigates deeper relationships on the
     typed node or computes derived properties, `client.get()`
     gives full hydration that may be required. Refactor with
     caution and verify the deeper rels are present in the
     payload.

### Detection heuristic (grep)

Run from the repo root:

```bash
# Outer loops over response edges
grep -nE 'for [a-z_]+ in data\["[^"]+"\]\["edges"\]' \
  generators/*.py

# Peer re-fetches by hfid/id inside the same files
grep -nE 'self\.client\.get\(kind=["\047][^"\047]+["\047],\s*(hfid|id)=' \
  generators/*.py
```

A file that hits BOTH greps in the same function is a strong
refactor candidate. Cross-check against the decision tree
above.

### Query coverage requirements

For `from_graphql` to construct the typed node correctly, the
GraphQL response for each iterated edge MUST include:

1. **`__typename`** — required to resolve the kind when no
   `schema=` argument is passed. Add it under the inline
   fragment or as a sibling of `id`/`hfid`:

   ```graphql
   bgp_neighbors {
     edges { node {
       id
       hfid
       __typename
       drained { value }
     }}
   }
   ```

2. **`id`** — required for upsert mutations (identifies the
   node).

3. **Every attribute the generator will MUTATE** — the
   attribute-state machinery compares current values to
   classify the save as a no-op vs. a change. A missing
   current value forces every save into the "change" path even
   when the value is identical.

4. **(Recommended)** every attribute the generator READS for
   downstream branching — otherwise the typed node sees
   `value=None` for those fields.

Unfetched optional one-cardinality relationships are preserved
on save by the SDK's partial-hydration handling, but explicit
query coverage is still good practice for clarity and
future-proofing.

### Refactor recipe

**Before** (one `client.get()` round trip per peer):

```python
async def generate(self, data: dict) -> None:
    edges = data[KIND]["edges"][0]["node"][REL]["edges"]
    for edge in edges:
        peer_hfid = edge["node"]["hfid"]
        peer = await self.client.get(
            kind=PEER_KIND, hfid=peer_hfid,
        )
        peer.<attr>.value = <new_value>
        await peer.save(allow_upsert=True)
```

**After** (zero re-fetches; hydrated from response):

```python
from infrahub_sdk.node import InfrahubNode


async def generate(self, data: dict) -> None:
    edges = data[KIND]["edges"][0]["node"][REL]["edges"]
    for edge in edges:
        peer = await InfrahubNode.from_graphql(
            client=self.client,
            branch=self.branch,
            data=edge,
        )
        peer.<attr>.value = <new_value>
        await peer.save(allow_upsert=True)
```

**Query change** — add `__typename` to each iterated peer's
node selection:

```diff
 bgp_neighbors {
   edges { node {
     id
     hfid
+    __typename
     drained { value }
   }}
 }
```

### When NOT to refactor

- **Generator creates new nodes via `client.create()`** —
  `from_graphql` needs an existing node payload, not a
  creation contract.
- **Generator uses `client.filters()` for runtime-discovered
  peers** — `filters()` already returns typed nodes, so
  `from_graphql` adds nothing. Typed nodes say nothing about
  how often the loop runs the query, though: a `filters()`
  call per loop item still needs the batch in
  [Lookups outside the response](#lookups-outside-the-response).
- **Generator navigates deep relationship chains on the typed
  node**. In `peer.local_interface.peer.device.peer.<attr>`,
  each loaded relationship's `.peer` checks the cached peer
  and the client store. On infrahub-sdk 1.24.0, a missing
  peer raises `NodeNotFoundError` without sending a request.
  [Read the peers in bulk](#lookups-outside-the-response)
  if the loop needs their attributes.
- **The query payload is intentionally trimmed for size
  reasons** (large fan-out). The `client.get()` round trip per
  peer may be cheaper than including every attribute on every
  edge in the original query.

### Lookups outside the response

Some records a generator needs are not in its query
response: rows another process created, a shared resource
pool, an allocated prefix. Reading them inside the loop costs
one request per item, and a partial read can break in ways a
mock does not show.

1. **Gather the keys, then read once per kind.** Collect the
   IDs the loop needs, then make one `client.filters()` call
   per kind and common predicate, with a list filter the
   schema supports: `device__ids` plus `name__value`, or
   `name__values`. Check the filter names in the project's
   generated `schema.graphql`. Index the result by the key
   the loop actually uses. If the loop creates a record when
   none exists, keep that path for keys missing from the
   index.

2. **Select only what the comparison needs, and keep partial
   rows out of the store.** On infrahub-sdk 1.24.0 or later,
   pass `only=[...]` with the relationship keys and the
   fields the code reads. On an older SDK, leave `only` out
   and keep the batch. `only` together with `include` or
   `exclude` raises `FieldSelectionConflictError`, even when
   either is an empty list. Pass `populate_store=False`, so
   the partial rows do not replace full nodes that other code
   already loaded into the client store. This flag covers
   the read only. On infrahub-sdk 1.24.0, `save()` puts the
   saved node in the store. If the loop saves a row and
   later code needs the full node there, read that row in
   full before saving it.

3. **Read the relationship ID, not the peer.** A row returned
   with `include=[...]` or `only=[...]` carries the
   relationship's ID. `row.<rel>.peer` (and `row.<rel>.get()`)
   does not use the response: unless an earlier `fetch()`
   cached the peer, it looks the peer up in the client store,
   and with
   `populate_store=False` the SDK does not put it there. When
   the store does not hold that peer, `.peer` raises
   `NodeNotFoundError`. A worker that loaded the peer earlier
   hides the error, and so does a test mock that supplies
   `.peer`. Index and compare with `row.<rel>.id` and the
   attributes loaded on the row. If the task needs fields of
   the peer, read those peers in one bulk query of their own,
   by ID.

4. **Reuse what the SDK returns.** Read a shared pool once,
   outside the loop. Keep one allocation per item, each with
   its own identifier. `allocate_next_ip_prefix()` and
   `allocate_next_ip_address()` already read the allocated
   node back and return it, or `None` when the allocation
   fails, so check for `None` and use that node rather than
   calling `client.get()` again. Compare the values you want
   with the current ones, and save with `allow_upsert=True`
   only when they differ. An unchanged output the generator
   owns is not saved, so keep its ID in the run's group with
   `await self.client.group_context.add_related_nodes(ids=[...])`,
   or the run deletes it. Do not add shared inputs such as
   the pool. For rows the generator does not own, follow
   [the ownership rule](./tracking-idempotent.md#three-ways-to-honour-it).
   Pass `update_group_context=False` on save. Otherwise the
   save claims the row and a later run can delete it when it
   skips the unchanged row. Opting out does not release
   [a row an earlier run claimed](./tracking-idempotent.md#an-object-an-earlier-run-already-claimed).

5. **Measure on the same data, before and after.** Run the
   generator on the same fixture before and after the change,
   and count a first run and a rerun separately. Count each
   outgoing HTTP request at one place, the client transport,
   so that pagination and the SDK's own reads (such as the
   read after an allocation) are included. Do not add up
   calls to SDK methods: one method call can send several
   requests.

**Before** (per item: a deployment read, a store-dependent
peer, the pool again, and a second read of the prefix):

```python
async def generate(self, data: dict) -> None:
    segment = data["ServiceNetworkSegment"]["edges"][0]["node"]
    desired_role = segment["prefix_role"]["value"]
    for edge in segment["leaves"]["edges"]:
        leaf_id = edge["node"]["id"]
        rows = await self.client.filters(
            kind="ServiceSegmentDeployment",
            device__ids=[leaf_id],
            segment__ids=[segment["id"]],
            include=["device"],
            populate_store=False,
        )
        deployment = rows[0]
        if deployment.device.peer.id != leaf_id:  # NodeNotFoundError on a cold store
            raise ValueError(f"wrong deployment for {leaf_id}")
        pool = await self.client.get(kind="CoreIPPrefixPool", name__value="segment-p2p")
        allocated = await self.client.allocate_next_ip_prefix(
            resource_pool=pool, identifier=deployment.id, prefix_length=31
        )
        prefix = await self.client.get(kind="IpamPrefix", id=allocated.id)
        prefix.role.value = desired_role
        await prefix.save(allow_upsert=True)
```

**After** (one deployment read, one pool read, the returned
prefix reused):

```python
from infrahub_sdk.generator import InfrahubGenerator

POOL_NAME = "segment-p2p"


class SegmentRolloutGenerator(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        segment = data["ServiceNetworkSegment"]["edges"][0]["node"]
        segment_id = segment["id"]
        desired_role = segment["prefix_role"]["value"]
        leaf_ids = [edge["node"]["id"] for edge in segment["leaves"]["edges"]]

        # One request for every leaf's deployment. `only` keeps the device ID;
        # populate_store=False keeps these partial rows out of the store.
        deployments = await self.client.filters(
            kind="ServiceSegmentDeployment",
            device__ids=leaf_ids,
            segment__ids=[segment_id],
            only=["device"],
            populate_store=False,
        )
        by_device = {row.device.id: row for row in deployments}

        # The shared pool: read once, outside the loop.
        pool = await self.client.get(kind="CoreIPPrefixPool", name__value=POOL_NAME)

        for leaf_id in leaf_ids:
            deployment = by_device[leaf_id]
            prefix = await self.client.allocate_next_ip_prefix(
                resource_pool=pool,
                identifier=deployment.id,
                prefix_length=31,
            )
            if prefix is None:
                raise RuntimeError(f"{POOL_NAME} has no free prefix for {deployment.id}")
            if prefix.role.value != desired_role:
                prefix.role.value = desired_role
                await prefix.save(allow_upsert=True)
            else:
                await self.client.group_context.add_related_nodes(ids=[prefix.id])
```

Calls inside a loop are still right when each one depends on
the item, such as one allocation per deployment. The batch is
for independent lookups.

### Relationship to `convert_query_response`

When `convert_query_response: true` is set in `.infrahub.yml`,
the SDK pre-hydrates the entire response into `self.nodes` for
the generator's primary kind. That is the right tool when the
generator works with the primary target's typed form. Use
`from_graphql` instead when iterating a *nested relationship*
inside the response — `self.nodes` doesn't cover nested peers
transitively.

### Reference

- SDK source: `infrahub_sdk/node/node.py` —
  `InfrahubNode.from_graphql` (async classmethod;
  `from_graphql(client, branch, data, schema=None, timeout=None)`).
  Accepts either the edge dict (`{"node": {…, "__typename": …}}`)
  or the unwrapped node dict — both are checked for
  `__typename`.
- Canonical example in the OpsMill demos:
  `infrahub-demo-service-catalog/generators/implement_dedicated_internet.py`
  (uses `from_graphql` to hydrate the primary service node from
  the cascade query; demonstrates the same constructor call
  shape as this rule's recipe).
- See [examples.md](../examples.md) §5 for a complete
  before/after refactor with verification steps.
