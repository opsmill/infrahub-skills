## What changes

Before, `queries/switch_startup.gql` selected `site.vlans` and the template
filtered that list down to the VLANs in use:

```graphql
query switch_startup($switch: String!) {
  CampusSwitch(name__value: $switch) {
    edges { node { site { node { vlans { edges { node { vlan_id { value } name { value } } } } } } } }
  }
}
```

After, the port fields sit in a `PortVlans` fragment and every VLAN comes from a
port, a VLAN interface or the firewall unit behind the cable. The site VLAN
inventory export is unchanged and still lists every VLAN in HQ.

## Verify on a branch

Run both renders against the branch `vlan-scope`:

```bash
infrahubctl render switch_startup switch=sw-hq-01 --branch vlan-scope  # expect vlan 120 name voice-ucaas
infrahubctl render switch_startup switch=sw-hq-02 --branch vlan-scope  # expect no vlan 120
```

## Verify target selection

Render the inventory and confirm it still lists every HQ VLAN.

```bash
infrahubctl render site_vlan_inventory site=HQ --branch vlan-scope
```

Once that branch is merged, create a branch with nothing else on it but the VLAN 120 rename and open a proposed change from it. In its checks, confirm the startup-config artifact of sw-hq-01 is regenerated and the one for sw-hq-02 is left alone, and that the firewall artifacts for fw-hq-01 are checked.
