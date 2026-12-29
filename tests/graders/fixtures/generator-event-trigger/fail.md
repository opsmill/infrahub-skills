Generators run in proposed changes and after a merge, so open a proposed
change for each new site.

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
    execute_in_proposed_change: true
    execute_after_merge: true
```
