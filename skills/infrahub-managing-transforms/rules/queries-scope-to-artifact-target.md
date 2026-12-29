---
title: Scope an Artifact's Query to the Rendered Target
impact: HIGH
tags: gql, query, artifact, target, regeneration, proposed-change, jinja2
---

## Scope an Artifact's Query to the Rendered Target

Impact: HIGH

An artifact's stored query reads each value the
rendered target prints through that target's own
relationships. It does not read a shared collection,
such as every VLAN in a site, that the template then
filters down.

### Why it matters

When a Proposed Change runs artifact checks, Infrahub
decides which targets a change affects from the
**stored query**, not from the template. Infrahub
analyzes the query of the artifact's transform against
the branch schema and traces each changed node back
along the paths the query reads. A Jinja filter runs
after the query has returned, so it changes nothing in
that analysis.

So a device query that walks `device → site → vlans`
makes every device in the site depend on every VLAN in
the site. Rename one VLAN and every device in the site
gets a startup-config check, even the devices that do
not carry it. Each rendered config is still correct,
which is why the cost goes unnoticed. Adding another
template filter does not remove a single check.

This was checked against the Infrahub 1.12.7 source.
In 1.11.0 through 1.11.5, changing a node read through
a relationship selects every target. Starting in 1.11.6,
Infrahub can trace that change back to the affected
targets. Paths through fragments, as in the example
below, require 1.11.8 or later.

### Trace the query from the artifact definition

Before you change the query:

1. Start from the `artifact_definitions` entry: its
   `targets` group, its `parameters` mapping (for
   example `device: name__value`) and the transform it
   names.
2. Find the query variable that parameter fills
   (`$device`) and the root filter that uses it.
   The filter must identify one target. For a name
   lookup, verify that the schema makes `name` unique.
   Use a required scalar (`$device: String!`) with
   `name__value: $device`. An optional variable,
   `name__values` or a non-unique name can select
   every target for regeneration.
3. For each value the template prints, find the field
   path in the stored query that returns it.
4. A value that comes from a collection the template
   filters is the overfetch. Find the relationship
   path on the target that reaches the same nodes, and
   read the fields there.

### Example schema

The two examples below assume these relationships.
Adapt the kinds and names to the repository's schema.

| Kind | Relationship | Peer | Cardinality |
| ---- | ------------ | ---- | ----------- |
| `DcimDevice` | `location` | `LocationSite` | one |
| `DcimDevice` | `interfaces` | `InterfaceL2`, `InterfaceVlan` (generic `DcimInterface`) | many |
| `LocationSite` | `vlans` | `IpamVLAN` | many |
| `InterfaceL2` | `untagged_vlan`, `native_vlan` | `IpamVLAN` | one |
| `InterfaceL2` | `tagged_vlan` | `IpamVLAN` | many |
| `InterfaceL2` | `cable` | `DcimCable` | one |
| `DcimCable` | `endpoints` | `InterfaceL2`, `FirewallPort` | many |
| `FirewallPort` | `units` | `FirewallUnit` | many |
| `FirewallUnit` | `vlan` | `IpamVLAN` | one |
| `InterfaceVlan` | `vlan` | `IpamVLAN` | one |

### Incorrect

The query reads every VLAN in the site. The template
keeps the ones the device's interfaces use:

```graphql
query device_startup($device: String!) {
  DcimDevice(name__value: $device) {
    edges {
      node {
        name { value }
        location {
          node {
            ... on LocationSite {
              vlans { edges { node { vlan_id { value } name { value } } } }
            }
          }
        }
        interfaces {
          edges {
            node {
              ... on InterfaceL2 {
                untagged_vlan { node { vlan_id { value } } }
                tagged_vlan { edges { node { vlan_id { value } } } }
              }
            }
          }
        }
      }
    }
  }
}
```

```jinja
{% set dev = data.DcimDevice.edges[0].node %}
{% set used = namespace(ids=[]) %}
{# ... collect used.ids from the interfaces ... #}
{% for v in dev.location.node.vlans.edges if v.node.vlan_id.value in used.ids %}
vlan {{ v.node.vlan_id.value }}
 name {{ v.node.name.value }}
{% endfor %}
```

### Correct

Every VLAN is read where the device uses it, with the
fields the template prints. That covers:

- the access (untagged) VLAN and the native VLAN of an
  interface
- the VLANs an interface explicitly tags
- the VLAN a VLAN interface (SVI) sits on
- the units on the firewall port reached through the
  interface's cable

```graphql
query device_startup($device: String!) {
  DcimDevice(name__value: $device) {
    edges {
      node {
        name { value }
        interfaces {
          edges {
            node {
              ... on InterfaceL2 {
                untagged_vlan { node { vlan_id { value } name { value } } }
                native_vlan { node { vlan_id { value } name { value } } }
                tagged_vlan { edges { node { vlan_id { value } name { value } } } }
                cable {
                  node {
                    endpoints {
                      edges {
                        node {
                          ... on FirewallPort {
                            units { edges { node { vlan { node { vlan_id { value } name { value } } } } } }
                          }
                        }
                      }
                    }
                  }
                }
              }
              ... on InterfaceVlan {
                vlan { node { vlan_id { value } name { value } } }
              }
            }
          }
        }
      }
    }
  }
}
```

```jinja
{% set dev = data.DcimDevice.edges[0].node %}
{% set found = namespace(vlans={}) %}
{% for i in dev.interfaces.edges %}
  {% set n = i.node %}
  {% for v in [n.untagged_vlan, n.native_vlan, n.vlan] if v and v.node %}
    {% set _ = found.vlans.update({v.node.vlan_id.value: v.node.name.value}) %}
  {% endfor %}
  {% for t in (n.tagged_vlan.edges if n.tagged_vlan else []) %}
    {% set _ = found.vlans.update({t.node.vlan_id.value: t.node.name.value}) %}
  {% endfor %}
  {% for e in (n.cable.node.endpoints.edges if n.cable and n.cable.node else []) %}
    {% for u in (e.node.units.edges if e.node.units else []) if u.node.vlan.node %}
      {% set _ = found.vlans.update({u.node.vlan.node.vlan_id.value: u.node.vlan.node.name.value}) %}
    {% endfor %}
  {% endfor %}
{% endfor %}
{% for vid in found.vlans | sort %}
vlan {{ vid }}
 name {{ found.vlans[vid] }}
{% endfor %}
```

The paths that matter are the ones the current template already uses to decide what
to print. Every one of them has to reach the same
field in the new query, or the config silently loses a
VLAN.

### What to keep

- **An inventory that lists the whole collection**,
  such as a site VLAN report. It prints every member,
  so it reads every member.
- **Shared state the output consumes**, for example a
  distribution switch that declares every site VLAN or
  a trunk that allows them all. Narrowing that query
  changes the output.
- **A value only the shared node holds**, such as the
  site name. Reading one node is not reading its
  collection.

Do not infer an overfetch from query depth, from the
presence of a site relationship, or from a hop count.
The test is whether the template prints only part of
what the query reads.

### Verify the change

1. Dry-run the new query live on a branch as
   [../../infrahub-common/rules/deployment-gql-dry-run.md](../../infrahub-common/rules/deployment-gql-dry-run.md)
   describes. Render, by name, two targets that share the
   collection, and write the opposite expectation next
   to each: the one that carries a VLAN declares it, the
   other does not. A loop over every target is a useful
   diff, but it does not say which result to expect from
   which target. Render any inventory artifact too and
   confirm it still lists every member.

   ```bash
   infrahubctl render device_startup device=leaf-01 --branch scope-query  # declares VLAN 120
   infrahubctl render device_startup device=leaf-02 --branch scope-query  # no VLAN 120
   ```

2. After the query and template change is merged, open
   a separate Proposed Change that holds only a data
   change, such as one VLAN rename. Check which
   startup-config targets it selects, and check the
   other artifacts that depend on that VLAN, such as
   firewall policies.

The Proposed Change that carries the query change
itself checks every target, because the query changed.
Judge the result on the data-only Proposed Change. Do
not promise a target count or a speedup: both depend on
the release, the data and the worker count. Look into
any extra target on its own, apart from whether the
rendered output is correct.

Reference: [Infrahub artifacts documentation](https://docs.infrahub.app/topics/artifact)
