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

  - A `CoreNodeTriggerRule` on `updated` with no match
    accepts every update event of that kind, including
    the update the Generator itself writes, so the
    Generator can start itself again. To run only on
    some changes, give the rule a match. A match links
    to its rule through `trigger`, or sits in the rule's
    `matches`. All matches of one rule must hold, and
    the schema allows one match per attribute or
    relationship on a rule. For "role becomes `leaf` or
    `spine`", write one rule per value, each pointing at
    the same Generator action:

    ```yaml
    ---
    apiVersion: infrahub.app/v1
    kind: Object
    spec:
      kind: CoreNodeTriggerRule
      data:
        - name: fabric-role-leaf
          node_kind: DcimDevice
          mutation_action: updated
          branch_scope: default_branch  # the default
          active: false
          action: run-generate-fabric
          matches:
            kind: CoreNodeTriggerAttributeMatch
            data:
              - attribute_name: role
                value: leaf
                # value_match: value (default) tests the new value
        - name: fabric-interfaces
          active: false
          node_kind: DcimDevice
          mutation_action: updated
          action: run-generate-fabric
          matches:
            kind: CoreNodeTriggerRelationshipMatch
            data:
              - relationship_name: interfaces
                modification_type: updated  # default is added
    ```

    Check that each rule has its intended match on the default
    branch. Then load this separate file to activate both rules.
    Repeat the two steps for `fabric-role-spine` with `value: spine`.

    ```yaml
    ---
    apiVersion: infrahub.app/v1
    kind: Object
    spec:
      kind: CoreNodeTriggerRule
      data:
        - name: fabric-role-leaf
          node_kind: DcimDevice
          mutation_action: updated
          action: run-generate-fabric
          active: true
        - name: fabric-interfaces
          node_kind: DcimDevice
          mutation_action: updated
          action: run-generate-fabric
          active: true
    ```

    `CoreNodeTriggerAttributeMatch` takes
    `attribute_name` and a `value_match` mode. The default
    mode reads `value` (new). To match a role leaving
    leaf, set `value_match: value_previous` and
    `value_previous: leaf`. The `value_full` mode checks
    both `value_previous` and `value`. Use `any` for
    any change to the attribute.
    `CoreNodeTriggerRelationshipMatch` takes
    `relationship_name`, `modification_type` and an
    optional `peer` (a node ID). Its default
    `modification_type: added` misses removals, so use
    `updated` for both directions, or one `added` and
    one `removed` rule. Leave `peer` empty to match any
    peer. Remove or deactivate any unfiltered update
    rule that already runs the same action; loading new
    rules does not delete it.

  - Create rules, matches and actions on the default
    branch alongside the Generator definition. Infrahub
    reads rules there. A rule created on another branch
    can load without error and never fire. Use
    `branch_scope` to select which branches trigger it.
    Keep each rule inactive (`active: false`) until
    its matches are in place. Then set `active: true`.

  - If `infrahubctl object load` returns a server error
    for a match that names its rule by human-friendly
    ID, as reported on Infrahub 1.12.6, load the rules
    with `active: false`. Create the matches with the SDK, with
    `trigger` set to each rule's ID. Before you create a
    match, look for an existing one with the same
    trigger and field and update it instead, so a rerun
    adds no duplicate. Verify the matches, then set
    `active: true` on each rule. This is a workaround for that
    error only. It is not known to happen on every
    installation.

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
