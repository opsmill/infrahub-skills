objects/generate_fabric_events.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRelationshipMatch
  data:
    - trigger: ["device-interfaces-changed"]
      relationship_name: interfaces
      modification_type: updated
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
    - name: device-interfaces-changed
      node_kind: DcimDevice
      mutation_action: updated
      action:
        kind: CoreGeneratorAction
        data:
          name: run-generate-fabric
          generator: generate_fabric
    - name: device-role-leaf
      node_kind: DcimDevice
      mutation_action: updated
      action: run-generate-fabric
      matches:
        kind: CoreNodeTriggerAttributeMatch
        data:
          - attribute_name: role
            value: leaf
    - name: device-role-spine
      node_kind: DcimDevice
      mutation_action: updated
      action: run-generate-fabric
      matches:
        - kind: CoreNodeTriggerAttributeMatch
          data:
            attribute_name: role
            value: spine
    - name: device-audit-on-any-update
      node_kind: DcimDevice
      mutation_action: updated
      action: add-to-audit-group
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreGroupAction
  data:
    - name: add-to-audit-group
      group: devices_to_audit
```
