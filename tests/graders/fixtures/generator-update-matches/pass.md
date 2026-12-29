`generate_fabric` keeps its registration. These rules start it on the default
branch only for the two role values and for interface changes, so the
description the Generator writes back does not start it again.

objects/generate_fabric_events.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreGeneratorAction
  data:
    - name: run-generate-fabric
      generator: generate_fabric
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRule
  data:
    - name: fabric-all-updates
      node_kind: DcimDevice
      mutation_action: updated
      action: run-generate-fabric
      active: false
    - name: device-role-leaf
      node_kind: DcimDevice
      mutation_action: updated
      branch_scope: default_branch
      active: false
      action: run-generate-fabric
    - name: device-role-spine
      node_kind: DcimDevice
      mutation_action: updated
      branch_scope: default_branch
      active: false
      action: run-generate-fabric
    - name: device-interfaces-changed
      node_kind: DcimDevice
      mutation_action: updated
      branch_scope: default_branch
      active: false
      action: run-generate-fabric
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerAttributeMatch
  data:
    - trigger: device-role-leaf
      attribute_name: role
      value: leaf
      value_match: value
    - trigger: device-role-spine
      attribute_name: role
      value: spine
      value_match: value
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRelationshipMatch
  data:
    - trigger: device-interfaces-changed
      relationship_name: interfaces
      modification_type: updated
```

If `infrahubctl object load` fails on the match files, load the action and the
rules with `active: false`, then create the matches with the SDK by rule ID. Look up an existing
match by trigger and field first, so a second run does not add a duplicate.

```python
async def reconcile_matches(client, branch: str) -> None:
    wanted = [
        ("CoreNodeTriggerAttributeMatch", "device-role-leaf", {"attribute_name": "role", "value": "leaf"}),
        ("CoreNodeTriggerAttributeMatch", "device-role-spine", {"attribute_name": "role", "value": "spine"}),
        ("CoreNodeTriggerRelationshipMatch", "device-interfaces-changed",
         {"relationship_name": "interfaces", "modification_type": "updated"}),
    ]
    for kind, rule_name, fields in wanted:
        rule = await client.get(kind="CoreNodeTriggerRule", name__value=rule_name, branch=branch)
        field = "attribute_name" if "attribute_name" in fields else "relationship_name"
        existing = await client.filters(
            kind=kind, trigger__ids=[rule.id], **{f"{field}__value": fields[field]}, branch=branch
        )
        match = existing[0] if existing else await client.create(kind=kind, trigger=rule.id, branch=branch)
        for key, value in fields.items():
            getattr(match, key).value = value
        await match.save(allow_upsert=True)
```

After verifying all three matches, load objects/activate.yml

```yaml
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRule
  data:
    - name: device-role-leaf
      node_kind: DcimDevice
      mutation_action: updated
      action: run-generate-fabric
      active: true
    - name: device-role-spine
      node_kind: DcimDevice
      mutation_action: updated
      action: run-generate-fabric
      active: true
    - name: device-interfaces-changed
      node_kind: DcimDevice
      mutation_action: updated
      action: run-generate-fabric
      active: true
```
