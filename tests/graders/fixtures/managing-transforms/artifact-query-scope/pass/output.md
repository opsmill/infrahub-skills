# Scope the switch startup query to the rendered switch

## Before

The stored query walked from the switch to its site and read every site VLAN:

```graphql
site { node { name { value } vlans { edges { node { vlan_id { value } name { value } } } } } }
```

The template then dropped the VLANs the switch does not use. Every switch in
HQ read the same collection, so a VLAN change selected every switch.

## After

The query reads each VLAN through the switch's own references: access, native,
tagged, VLAN interface, and the firewall unit behind the cabled port. The
template declares the VLANs it reads.

## Rollout verification

1. Dry-run and render the consumer on the branch that holds the query and template change:

   ```bash
   infrahubctl render switch_startup switch=sw-hq-01 --branch scope-switch-query
   ```

   The output declares `vlan 120` with `name voice-ucaas`, plus 11, 210, 300 and 450.

2. Render the sibling on the same branch:

   ```bash
   infrahubctl render switch_startup switch=sw-hq-02 --branch scope-switch-query
   ```

   VLAN 120 must be absent from the sw-hq-02 output.

3. Render the site report and confirm it still lists every HQ VLAN:

   ```bash
   infrahubctl render site_vlan_inventory site=HQ --branch scope-switch-query
   ```

4. After the query and template are merged, open a separate Proposed Change that holds only the VLAN 120 rename. Check which startup-config artifacts it selects: sw-hq-01 is expected and sw-hq-02 is not. Also check the firewall artifacts that depend on the VLAN.
