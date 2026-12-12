The Generator only runs for members of `new_sites`, so the site joins the
group first, and the group membership event runs the Generator.

objects/run_site_peers.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreGroupTriggerRule
  data:
    - name:
        value: new-sites-member-run-site-peers
      group: ["new_sites"]
      action:
        kind: CoreGeneratorAction
        data:
          name: run-site-peers
          generator:
            hfid: ["site_peers"]
```

objects/site_joins_group.yml

```yaml
---
apiVersion: infrahub.app/v1
kind: Object
spec:
  kind: CoreNodeTriggerRule
  data:
    - name: site-created-join-new-sites
      node_kind:
        value: LocationSite
      mutation_action:
        value: created
      action:
        kind: CoreGroupAction
        data:
          name: add-site-to-new-sites
          group:
            hfid: ["new_sites"]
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
    execute_after_merge: false
    execute_in_proposed_change: false
    watch:
      files: []
```
