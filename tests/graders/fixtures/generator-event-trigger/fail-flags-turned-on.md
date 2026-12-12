objects/site_peers_events.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreGroupAction
  data:
    - name: add-site-to-new-sites
      member_action: add_member
      group: new_sites
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRule
  data:
    - name: site-created-join-new-sites
      node_kind: LocationSite
      mutation_action: created
      branch_scope: default_branch
      active: true
      action: add-site-to-new-sites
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
  kind: CoreGroupTriggerRule
  data:
    - name: new-sites-member-run-site-peers
      group: new_sites
      member_update: added
      branch_scope: default_branch
      active: true
      action: run-site-peers
```

.infrahub.yml

```yaml
generator_definitions:
  - name: site_peers
    file_path: generators/site_peers.py
    query: site_peers
    targets: new_sites
    class_name: SitePeersGenerator
    parameters:
      name: name__value
    execute_in_proposed_change: false
    execute_after_merge: true
    watch:
      files: []
```
