---
title: yagni-imperative-allocation-vs-resource-pool
impact: MEDIUM
ladder_step: 2
tags: audit, yagni, generator, schema, resource-pool, ipam
---

# Rule: yagni-imperative-allocation-vs-resource-pool

**Severity**: MEDIUM
**Category**: YAGNI / Cost-to-Fix
**Ladder step**: 2 — Is there a built-in primitive (resource pool)?

## What It Checks

Scarce values that a resource pool should hand out and track, but that
the repository manages outside a pool:

- Generators that allocate a scarce resource — a subnet, an IP, a VLAN
  ID, an interface, a port number — with imperative Python (`ipaddress`
  subnet math, `random` selection, or a hand-written
  "scan-for-the-first-free-one" loop).
- Schema attributes whose values nobody allocates: people pick the next
  free number and type it into the object files. Read the schema and
  object files for these, not only `generators/`.

Infrahub's built-in resource pools already hand out the next free value
declaratively. Pools are a
built-in primitive: `CoreIPPrefixPool`, `CoreIPAddressPool`,
`CoreNumberPool`, and the SDK's `allocate_next_ip_prefix` /
`allocate_next_ip_address`. Reinventing the allocator in Python is the
same shape as reinventing an IPAM node — see
[yagni-custom-domain-primitives-instead-of-builtin](./yagni-custom-domain-primitives-instead-of-builtin.md).

## Why it matters

A resource pool is the platform's source of truth for "what's still
free." When a generator computes the next subnet with
`ip_network(...).subnets(prefixlen_diff=1)` or picks a port with
`random.randint(...)` plus a Python filter loop, the allocation logic
lives outside the pool — so two concurrent runs can hand out the same
value, the UI shows no utilization, and nothing reserves what the
generator just consumed. Pools give you atomic next-free allocation,
visible utilization, idempotent reservation tied to the allocating
object, and exhaustion errors instead of silent collisions. The Python
form re-implements all of that, worse, and is invisible to operators.

The tell is almost always self-evident in the same file: the generator
*already* allocates some resources from a pool and then drops to
imperative math for one more. If the pool was right for VLANs and
prefixes, it's right for the port too.

A next-free number typed by hand has the same problem with a person in place of
the Python loop: two people on two branches pick the same next number,
and nothing shows how much of the range is in use.

"A request may name its own value" is no reason to keep a Python
allocator on Infrahub 1.12 or later. Send the requested value together
with the pool (`{value: 150, from_pool: {id: "<pool>"}}` in GraphQL, or
`attach_to_pool()` on the attribute in the Python SDK), and the pool
records it as a number a user provided and never allocates it to
another object. Requests that name no value take the next free number
from the same pool. See
[Track existing numbers in a number pool](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/docs/docs/resource-manager/track-existing-numbers.mdx)
and the SDK's
[`attach_to_pool()`](https://github.com/opsmill/infrahub-sdk-python/blob/v1.24.0/infrahub_sdk/node/attribute.py#L185-L211).

## Checks

1. Generator that imports `ipaddress` and calls `.subnets(...)`,
   `.hosts(...)`, or arithmetic on `network_address` to carve a child
   prefix/IP, then `client.create(kind="IpamIPPrefix" / "IpamIPAddress")`
   with the computed value — instead of `allocate_next_ip_prefix` /
   `allocate_next_ip_address` against a pool.

2. Generator that picks a resource with `random.choice` /
   `random.randint` and a `next((x for x in peers if ...free...))`
   scan loop, rather than allocating from a `CoreNumberPool` or
   filtering server-side and reserving.

3. Generator that maintains its own "used set" / counter to avoid
   collisions (`used_ids = set(); while candidate in used_ids: ...`)
   — that bookkeeping is exactly what a pool does.

4. Strong corroborating signal: the **same generator** already uses a
   pool (`allocate_next_ip_*`, a `CoreIPPrefixPool` / `CoreNumberPool`
   reference) for a different resource, and only one allocation path
   was left imperative.

5. A generator that keeps a Python allocator only for requests that
   name no value, because "a request may name its own value". Flag it
   and recommend sending a requested value with `from_pool` or
   `attach_to_pool()` (Infrahub 1.12 or later).

6. A `kind: Number` attribute with `unique: true`, or in a
   `uniqueness_constraints` entry, whose next free value people pick
   by hand in object files, with no applicable `CoreNumberPool`. Before recommending
   one, check for a pool whose `node_attribute` matches the attribute
   and whose `node` names the concrete kind or a generic it inherits
   from. See the [generic pool test on a concrete interface](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/tests/e2e/resource-manager/test_number_pool.py#L263-L293).

7. A number that only has to be unique within a parent (a
   `uniqueness_constraints` entry such as
   `[parent_interface, vlan_id__value]`), allocated from
   one `CoreNumberPool` shared across parents with no `allocation_scope`.
   Automatic allocations draw from one pool-wide sequence. Once a pool gives tag 100 to one
   parent, it skips 100 when allocating for another parent. Both parents
   can still use an explicitly provided tag 100 when the schema's
   uniqueness constraints allow it. On Infrahub 1.12 or later, recommend a pool
   with `allocation_scope` set to the parent attributes or
   relationships, when each of them meets the limits of a scope
   element:
   - it is declared on the pool's kind itself (on the generic, for a
     pool on a generic);
   - it is required;
   - it is not a relationship of cardinality `many`, nor an attribute
     of kind `List`, `JSON` or `Any`;
   - it is not the attribute the pool allocates.

   The allocated attribute must not be `unique`: Infrahub refuses a
   scope on a pool for a unique attribute. A pool's scope cannot change
   after it is created, so the fix is a new pool. See
   [Allocate numbers per site with allocation scopes](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/docs/docs/resource-manager/allocate-numbers-per-scope.mdx).
   The same check applies to a number unique per parent when people
   pick the next free value by hand without a pool.

## Before allocating from a new number pool

For every new number pool on Infrahub 1.12 or later, including a
replacement scoped pool or a generator migration, tell the author to choose
ranges that cover every existing number, then attach those numbers
before the first allocation. Infrahub refuses to attach a number
outside the ranges. Until a held number is attached, the pool can
offer it again and the object's uniqueness constraint can reject the
write. See [Track existing numbers in a number pool](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/docs/docs/resource-manager/track-existing-numbers.mdx#attach-a-number-to-a-pool).

## Attributes a pool cannot allocate yet

A `CoreNumberPool` allocates only a `kind: Number` attribute. Infrahub
refuses a pool on any other kind with "The selected attribute is not of
the kind Number". For an identifier of `kind: Text` that people assign
by picking the next free value, still emit the finding, and make it say:

- that a pool needs the attribute to change to `kind: Number`, and that
  the change is the author's choice. Do not recommend making it.
- when the attribute is inherited from a generic, that Infrahub refuses
  the kind change on an instance that already holds the attribute.
  For JSON reports, set `existing_instance: refuses_change` and explain
  the refusal in `replacement`. A reporter saw Infrahub 1.12.5 refuse it with "MlagDomain.domain_id
  inherited from GenericMlagDomain must be the same kind", while a fresh
  load accepted it. The generic often comes from a vendored Marketplace
  schema, so the change also makes the local copy differ from the
  published one.

## Version gate

`allocation_scope`, attaching numbers to a pool, and sending a value
with `from_pool` need Infrahub 1.12 or later (the
[1.12.0 release notes](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/CHANGELOG.md)).
Use the server version from a deployed image tag or a version the
user names. An `infrahub-sdk` pin identifies the client only. Treat
the server version as unknown when that pin is the only evidence.
Before 1.12, recommend a plain `CoreNumberPool` only for a number that
is unique across all objects and that no request names itself, and
leave the other cases as they are. When the version is not known, give
the 1.12 recommendation and state that it needs Infrahub 1.12 or
later.

## What NOT to flag

- Separate unscoped pools per parent with distinct ranges. A single
  scoped pool would lose those range differences.
- Pure reporting/derivation that computes an address for *display or
  config rendering* without persisting an allocation (no `create` of an
  IPAM object follows the math).
- Algorithms that need a deterministic, position-derived value rather
  than "next free" — e.g. a router-id that must equal the loopback,
  a broadcast/network address derived from a known prefix, subnet math
  used only to validate that a given address falls in range.
- One-time bootstrap/seed generators (under `bootstrap/`, `seed/`,
  `demo/`) that lay down the pools themselves or seed fixed initial
  ranges.
- Cases where no suitable pool kind exists for the resource and a pool
  cannot model it (rare — verify before assuming). A `kind: Text`
  identifier is not one of them: see
  [Attributes a pool cannot allocate yet](#attributes-a-pool-cannot-allocate-yet).
- Require evidence of next-free selection for manual allocations.
  Do not infer it from uniqueness or consecutive values. Exclude
  ordering indices and externally assigned ASNs.
- A number that follows a convention instead of "next free", such as
  an HSRP or VRRP group number equal to the VLAN ID. A pool would hand
  out the lowest free number and break the convention. This holds
  whether the number is typed by hand or computed.

## Common Issues

- A generator that does `prefix.subnets(prefixlen_diff=1)` to split a
  block into underlay/VTEP halves and `client.create` each — replace
  with two `allocate_next_ip_prefix` calls against an
  `CoreIPPrefixPool` so utilization is tracked and re-runs are
  idempotent.
- `self.index = random.randint(1, 2)` followed by a Python loop over
  interface peers looking for `status == "free"` — the free-port
  selection is a `CoreNumberPool` (or a server-side
  `status__value: "free"` filter plus a reservation), not a dice roll.
- A file that allocates VLANs and prefixes from pools correctly, then
  hand-rolls port assignment. The inconsistency is the finding: lift
  the last allocation onto the same pool mechanism.
- An ASN attribute with `unique: true` whose object file lists each ASN
  picked as the next free value by hand. Recommend a `CoreNumberPool` on that attribute. On
  Infrahub 1.12 or later, choose ranges covering every ASN in use and
  attach those ASNs before the first allocation.
- A sub-interface dot1q tag constrained by
  `[parent_interface, vlan_id__value]`, with one unscoped pool shared across parents.
  On Infrahub 1.12 or later, create a pool with
  `allocation_scope: [parent_interface]`, cover the tags in use and
  attach them before allocating.
