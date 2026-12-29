The rule fires when a site joins `new_sites`, and declares its action inline.

objects/site_peers_trigger.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreGroupTriggerRule
  data:
    - name:
        value: new-site-run-site-peers
      group: ["new_sites"]
      branch_scope:
        value: all_branches
      action:
        kind: CoreGeneratorAction
        data:
          name: run-site-peers
          generator:
            hfid: ["site_peers"]
```
