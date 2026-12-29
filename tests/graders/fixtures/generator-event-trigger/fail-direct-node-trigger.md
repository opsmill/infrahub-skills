objects/site_peers_trigger.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreGeneratorAction
  data:
    - name: run-site-peers
      generator: site_peers
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRule
  data:
    - name: site-created-run-site-peers
      node_kind: LocationSite
      mutation_action: created
      branch_scope: all_branches
      active: true
      action: run-site-peers
```
