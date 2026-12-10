---
title: Generator Architecture and Components
impact: CRITICAL
tags: architecture, components, target-group, triggers
---

## Generator Architecture and Components

Impact: CRITICAL

Generators consist of three components that work
together for design-driven automation: a target
group, a GraphQL query, and a Python class.

### Why it matters

The dispatcher links these three by name: the target
group's members trigger the run, the named query
fetches the design payload, and the Python class
processes it. If the target group is missing or
empty, the generator silently never fires, and the
proposed change appears to "do nothing". The query and class are decoupled
on purpose so the same design data can feed multiple
generators, but each piece has to be present and
named correctly for the chain to resolve.

### Three Components

1. **Target group** -- a group, of any kind, containing
   objects that trigger generation (reuse the existing
   group; create a `CoreStandardGroup` only when none
   exists; see [registration-config.md](registration-config.md))
2. **GraphQL query** (`.gql` file) -- fetches the
   design/template data
3. **Python class** -- inherits from `InfrahubGenerator`,
   implements `generate()`

### Execution Triggers

A Generator runs automatically in three cases:

- Target objects change in proposed changes
  (`execute_in_proposed_change=True`, default)

- After branch merges
  (`execute_after_merge=True`, default)

- An event rule fires a Generator action. Infrahub 1.3.0
  and later. Use it when the Generator has to run as soon
  as a node is created or changed, with no proposed
  change. Before 1.3.0, only the two cases above exist.
  - The action is a `CoreGeneratorAction` whose
    `generator` names the Generator definition. It runs
    the definition against the node that caused the
    event.
  - The rule is a `CoreNodeTriggerRule` (a `node_kind`
    and a `mutation_action` of `created` or `updated`) or
    a `CoreGroupTriggerRule` (a `group` and
    a `member_update` of `added` or `removed`). Its
    `action` names the Generator action.
  - The node must already be a member of the
    definition's target group, or the run fails with
    "is not part of the group". A node created outside
    the group needs two rules: a `CoreNodeTriggerRule` on
    `created` whose action is a `CoreGroupAction`
    (`member_action: add_member`) that adds the node to
    the target group, and a
    `CoreGroupTriggerRule` on that group, member `added`,
    whose action is the Generator action.
  - `execute_in_proposed_change` and
    `execute_after_merge` do not apply to this trigger.
    Setting both to `false` keeps the Generator out of
    proposed changes and merges, and the event rule still
    runs it.
  - Each event starts its own run, so a bulk
    load starts many runs at once. See
    [python-concurrent-relationship-writes.md](python-concurrent-relationship-writes.md)
    before those runs write the same relationship.

  Reference: [Event rules](https://docs.infrahub.app/events/event-rules.md)
  and [Event actions](https://docs.infrahub.app/events/event-actions.md).

### Example Query

```graphql
query topology($name: String!) {
  TopologyDataCenter(name__value: $name) {
    edges {
      node {
        id
        name { value }
        design {
          node {
            elements {
              edges {
                node {
                  ... on DesignElement {
                    quantity { value }
                    role { value }
                    device_type { node { id } }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
```

### File Organization

```text
generators/
  __init__.py              # Optional: package init
  common.py                # Shared utilities
  generate_dc.py           # DC topology generator
  generate_pop.py          # POP topology generator

queries/
  topology/
    dc.gql                 # Query for DC topology data
    pop.gql                # Query for POP topology data
```

Reference: [examples.md](../examples.md) for complete
generator examples.
