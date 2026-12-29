# Infrahub Schema Examples

Real-world schema patterns extracted from production
Infrahub deployments. Use these as templates for common
infrastructure modeling scenarios.

## Contents

- [Production Patterns Worth Knowing](#production-patterns-worth-knowing)
- [Organization Schema (Simplest Pattern)](#organization-schema-simplest-pattern)
- [Hierarchical Location Schema](#hierarchical-location-schema)
- [Device Management with Generics and Inheritance](#device-management-with-generics-and-inheritance)
- [What a Generic Fixes for Its Implementers](#what-a-generic-fixes-for-its-implementers)
- [Uniqueness Scope: Generic vs Concrete Kind](#uniqueness-scope-generic-vs-concrete-kind)
- [Component Pattern (Modules/Slots)](#component-pattern-modulesslots)
- [IPAM Schema (Inheriting Built-in Types)](#ipam-schema-inheriting-built-in-types)
- [Extensions Pattern (Cross-File Relationships)](#extensions-pattern-cross-file-relationships)
- [Network Interface Schema (Multiple Generics Composing Behavior)](#network-interface-schema-multiple-generics-composing-behavior)
- [Custom Menu File](#custom-menu-file)
- [State Management (Removing Attributes)](#state-management-removing-attributes)

## Production Patterns Worth Knowing

These patterns recur across the OpsMill reference
schemas (`opsmill/schema-library`,
`opsmill/infrahub-demo-dc`,
`opsmill/infrahub-solution-ai-dc`) and are easy to
miss when building from scratch:

- **Computed Jinja2 attributes** — `computed_attribute`
  always pairs with `read_only: true`; choose
  `optional` based on whether the value is
  load-bearing (display label, hfid, uniqueness) or
  informational. See
  [rules/attribute-computed-jinja2.md](./rules/attribute-computed-jinja2.md).
- **Cascade vs no-action deletes** — `kind: Component`
  cascades unless `on_delete: no-action` is set; pick
  `cascade` only for owned children whose existence
  has no meaning without the parent. See
  [rules/relationship-on-delete.md](./rules/relationship-on-delete.md).
- **Menu visibility** — when the project ships menu
  files in `.infrahub.yml`, set `include_in_menu:
  false` on every node and generic; otherwise hide
  abstract bases and use `menu_placement: <FullKind>`
  to group subtypes. See
  [rules/display-menu-placement.md](./rules/display-menu-placement.md).
- **Branch-agnostic identity** — `branch: agnostic`
  on attributes that must be globally unique (AS
  numbers, service names, customer IDs). See
  [rules/attribute-branch-agnostic.md](./rules/attribute-branch-agnostic.md).
- **Artifact targets** — `inherit_from:
  CoreArtifactTarget` lets a node receive rendered
  artifacts. Apply to concrete nodes, not generics.
  See
  [rules/extension-artifact-target.md](./rules/extension-artifact-target.md).
- **Object Templates** — `generate_template: true`
  enables clone-from-template UX. Independent of
  artifact targets; use only when users should
  duplicate the object as a starter for new
  instances. See
  [rules/extension-object-template.md](./rules/extension-object-template.md).
- **File objects** — `inherit_from: CoreFileObject`
  turns a node into a file-bearing entity (PDF,
  Visio, KMZ, image, certificate, contract, etc.)
  with auto file metadata and a GraphQL upload
  mutation. Apply to concrete nodes that *are* a
  stored file, not to nodes that merely reference
  one. See
  [rules/extension-file-object.md](./rules/extension-file-object.md).

The sections below show each of these patterns in
context, alongside the rest of the schema examples.

## Organization Schema (Simplest Pattern)

A generic base with simple nodes inheriting from it.
Good starting point for any domain.

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

generics:
  - name: Generic
    namespace: Organization
    label: Organization
    description: Base organization entity
    icon: mdi:domain
    include_in_menu: true
    human_friendly_id:
      - "name__value"
    order_by:
      - name__value
    display_label: name__value
    attributes:
      - name: name
        kind: Text
        unique: true
        order_weight: 1000
      - name: description
        kind: Text
        optional: true
        order_weight: 1200
    relationships:
      - name: tags
        peer: BuiltinTag
        cardinality: many
        kind: Attribute
        optional: true
        order_weight: 3000

nodes:
  - name: Manufacturer
    namespace: Organization
    description: Device and module manufacturer
    icon: mdi:factory
    inherit_from:
      - OrganizationGeneric
    include_in_menu: true
    menu_placement: OrganizationGeneric

  - name: TenantGroup
    namespace: Organization
    description: Grouping of tenants
    icon: mdi:folder-account
    inherit_from:
      - OrganizationGeneric
    include_in_menu: true
    menu_placement: OrganizationGeneric
    relationships:
      - name: tenants
        peer: OrganizationTenant
        kind: Component             # TenantGroup OWNS Tenants
        cardinality: many
        identifier: "tenantgroup__tenants"

  - name: Tenant
    namespace: Organization
    description: Tenant or customer organization
    icon: mdi:account-group
    inherit_from:
      - OrganizationGeneric
    include_in_menu: true
    menu_placement: OrganizationGeneric
    relationships:
      - name: group
        peer: OrganizationTenantGroup
        kind: Parent                # Tenant belongs to TenantGroup
        cardinality: one
        optional: false
        identifier: "tenantgroup__tenants"  # Must match Component side
```

**Key patterns:**

- Generic defines shared `name`, `description`, `tags`
- Nodes inherit and add specific relationships
- Component/Parent pair with matching `identifier`
- `menu_placement` groups nodes under the generic in the UI

---

## Hierarchical Location Schema

This example defines new kinds with `hierarchical: true` on their generic.
Each level defines `parent` and `children`. To apply these settings to existing
kinds, see [Changing an existing kind](./rules/hierarchy-setup.md#changing-an-existing-kind).

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

generics:
  - name: Generic
    namespace: Location
    description: Generic Location
    label: Location
    icon: mingcute:location-line
    hierarchical: true             # Enables parent/children hierarchy
    include_in_menu: false
    order_by:
      - name__value
    display_label: "{{ name__value }}"
    attributes:
      - name: name
        kind: Text
        order_weight: 1000
        unique: true
      - name: shortname
        kind: Text
        unique: true
        order_weight: 1100
      - name: description
        kind: Text
        optional: true
        order_weight: 1200
      - name: status
        kind: Dropdown
        optional: true
        default_value: active
        order_weight: 1150
        choices:
          - name: active
            label: Active
            color: "#00FF00"
          - name: planned
            label: Planned
            color: "#0000FF"
          - name: staging
            label: Staging
            color: "#FFA500"
          - name: decommissioning
            label: Decommissioning
            color: "#808080"
    relationships:
      - name: tags
        peer: BuiltinTag
        kind: Attribute
        optional: true
        cardinality: many
        order_weight: 3000

# `LocationGeneric` below is the generic declared above in
# this same file, not a platform kind -- Infrahub core ships
# no location kind. To reuse the marketplace location schema
# instead of declaring your own, confirm its tier and record
# its provenance; see rules/reuse-verify-kind-availability.md.
nodes:
  - name: Region
    namespace: Location
    label: Region
    inherit_from:
      - LocationGeneric
    include_in_menu: false
    icon: "carbon:cics-region-target"
    parent: ""                     # Block direct parent assignment
    children: LocationSite
    uniqueness_constraints:
      - ["name__value"]

  - name: Site
    namespace: Location
    label: Site
    inherit_from:
      - LocationGeneric
    include_in_menu: false
    icon: mdi:office-building
    parent: LocationRegion
    children: LocationRoom
    uniqueness_constraints:
      - ["shortname__value", "parent"]   # Unique shortname within parent
    human_friendly_id:
      - parent__name__value              # Parent's name
      - shortname__value                 # This site's shortname
    attributes:
      - name: address
        kind: TextArea
        optional: true
        order_weight: 1100
      - name: timezone
        kind: Text
        optional: true
        order_weight: 1300
      - name: latitude
        kind: Number
        optional: true
        order_weight: 1400
      - name: longitude
        kind: Number
        optional: true
        order_weight: 1500

  - name: Room
    namespace: Location
    description: Room or area within a site
    inherit_from:
      - LocationGeneric
    include_in_menu: false
    icon: mdi:door
    parent: LocationSite
    children: LocationRack
    uniqueness_constraints:
      - ["name__value", "parent"]
    human_friendly_id:
      - parent__name__value
      - name__value

  - name: Rack
    namespace: Location
    description: Equipment rack
    inherit_from:
      - LocationGeneric
    include_in_menu: false
    icon: mdi:server
    parent: LocationRoom
    children: ""                   # Block direct children assignment
    uniqueness_constraints:
      - ["name__value", "parent"]
    human_friendly_id:
      - "parent__shortname__value"
      - "name__value"
    attributes:
      - name: height
        kind: Number
        default_value: 42
        description: Rack height in U
        order_weight: 1100
    relationships:
      - name: devices
        peer: DcimGenericDevice
        kind: Generic
        cardinality: many
        optional: true
        identifier: "rack__devices"
        on_delete: "no-action"
```

**Key patterns:**

- Generic has `hierarchical: true`
- Region blocks direct parent assignment with `parent: ""`.
- Each lower level names its immediate parent. None can select Rack.
- Rack blocks direct children assignment with `children: ""`.
  [Which field controls a write](./rules/hierarchy-setup.md#which-field-controls-a-write)
  explains why Room still needs `parent: LocationSite`.
- `uniqueness_constraints` scoped to parent: `["name__value", "parent"]`
- `human_friendly_id` traverses parent chain: `parent__name__value`

---

## Device Management with Generics and Inheritance

Complex schema showing multiple generics, computed attributes, and specialized nodes.

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

generics:
  # Base device generic - shared by ALL device types
  - name: GenericDevice
    namespace: Dcim
    description: Physical device instance
    label: Device
    icon: mdi:server
    include_in_menu: false
    human_friendly_id:
      - name__value
    uniqueness_constraints:
      - ["rack", "rack_u_position__value"]
    attributes:
      - name: name
        kind: Text
        unique: true
        order_weight: 1000
      - name: serial
        kind: Text
        optional: true
        order_weight: 1100
      - name: asset_tag
        kind: Text
        optional: true
        order_weight: 1200
      - name: rack_u_position
        label: Rack Position (U)
        kind: Number
        # Mandatory because the uniqueness constraint above spans it: an
        # optional attribute is compared as the literal "NULL", so two
        # devices with no position would collide inside the same rack.
        optional: false
        order_weight: 1300
      - name: rack_face
        kind: Dropdown
        optional: true
        default_value: front
        order_weight: 1400
        choices:
          - name: front
            label: Front
          - name: rear
            label: Rear
      - name: status
        kind: Dropdown
        default_value: active
        order_weight: 1500
        choices:
          - name: active
            label: Active
            color: "#00FF00"
          - name: planned
            label: Planned
            color: "#0000FF"
          - name: staged
            label: Staged
            color: "#FFA500"
          - name: failed
            label: Failed
            color: "#FF0000"
          - name: decommissioning
            label: Decommissioning
            color: "#808080"
    relationships:
      - name: device_type
        peer: DcimDeviceType
        kind: Attribute
        cardinality: one
        optional: false
        identifier: "devicetype__devices"
        order_weight: 900
      - name: rack
        peer: LocationRack
        kind: Attribute
        cardinality: one
        optional: false
        identifier: "rack__devices"
        order_weight: 950
      - name: tags
        peer: BuiltinTag
        cardinality: many
        kind: Attribute
        optional: true
        order_weight: 3000

  # Vendor-specific generic with computed attributes
  - name: GenericDellDevice
    namespace: Dcim
    description: Dell-specific device attributes
    label: DellDevice
    icon: mdi:server
    include_in_menu: false
    attributes:
      - name: dell_asset_tag
        label: Dell Asset Tag
        kind: Text
        computed_attribute:
          kind: Jinja2
          jinja2_template: >-
            {% if asset_tag__value %}
            {{ asset_tag__value }}
            {% else %}N/A{% endif %}
        optional: false
        read_only: true
        order_weight: 2100

nodes:
  # Device Type (standalone, not inheriting)
  - name: DeviceType
    namespace: Dcim
    description: A model/type of device
    label: Device Type
    icon: mdi:devices
    include_in_menu: false
    human_friendly_id:
      - "model__value"
    order_by:
      - model__value
    display_label: "{{ manufacturer__name__value }} {{ model__value }}"
    attributes:
      - name: model
        kind: Text
        unique: true
        order_weight: 1000
      - name: u_height
        label: Height (U)
        kind: Number
        default_value: 1
        order_weight: 1300
      - name: is_full_depth
        label: Full Depth
        kind: Boolean
        default_value: true
        order_weight: 1400
    relationships:
      - name: manufacturer
        peer: OrganizationManufacturer
        kind: Attribute
        cardinality: one
        optional: false
        identifier: "manufacturer__device_types"
        order_weight: 900

  # Multiple inheritance: GenericDevice + GenericDellDevice
  - name: DellServer
    namespace: Dcim
    include_in_menu: false
    inherit_from:
      - DcimGenericDevice
      - DcimGenericDellDevice      # Gets dell_asset_tag computed attribute

  # Simple inheritance nodes
  - name: Switch
    namespace: Dcim
    description: Network Switch
    icon: mdi:switch
    include_in_menu: false
    inherit_from:
      - DcimGenericDevice

  - name: Router
    namespace: Dcim
    description: Network Router
    icon: mdi:router-network
    include_in_menu: false
    inherit_from:
      - DcimGenericDevice

  - name: UPS
    namespace: Dcim
    description: Uninterruptible Power Supply
    icon: mdi:battery-charging
    include_in_menu: false
    inherit_from:
      - DcimGenericDevice
```

**Key patterns:**

- `GenericDevice` defines all shared device attributes
- `GenericDellDevice` adds vendor-specific computed attributes
- `DellServer` uses **multiple inheritance** to combine both generics
- Simple devices (`Switch`, `Router`, `UPS`) inherit only from `GenericDevice`
- `DeviceType` is a standalone node (not a device itself)
- `display_label` uses Jinja2 to combine manufacturer + model

---

## What a Generic Fixes for Its Implementers

Three things a generic decides for every kind that
inherits it. Only the first is truly one-way: an
inherited relationship's peer cannot be narrowed at
all. The other two *can* be changed per kind, but only
in a specific form, and getting the form wrong fails
quietly in one case and loudly in the other. Each was
verified against Infrahub `1.10.8+19`, the 1.11.0
development line; each is worth knowing before the type
hierarchy is written rather than after.

### 1. An inherited relationship's peer

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

generics:
  - name: Device
    namespace: Dcim
    # No natural sort key, so order by metadata rather than
    # inventing an attribute to satisfy order_by.
    order_by:
      - node_metadata__updated_at
    attributes:
      - name: label
        kind: Text
    relationships:
      - name: ports
        peer: DcimPort       # the matching side of device__ports
        cardinality: many
        optional: true
        identifier: device__ports

  - name: Port
    namespace: Dcim
    order_by:
      - name__value          # Port declares `name`, so this resolves
    attributes:
      - name: name
        kind: Text
      - name: media
        kind: Dropdown
        choices:
          - name: fibre
          - name: copper
    relationships:
      - name: device
        peer: DcimDevice     # fixed here for every implementer
        cardinality: one
        optional: false
        identifier: device__ports

nodes:
  - name: Switch
    namespace: Dcim
    inherit_from:
      - DcimDevice

  - name: OpticalPort
    namespace: Dcim
    inherit_from:
      - DcimPort
    attributes:
      # Per-kind default. Note it restates kind AND the full
      # choice list; both are required.
      - name: media
        kind: Dropdown
        choices:
          - name: fibre
          - name: copper
        default_value: fibre
```

Trying to say "an optical port only attaches to a
switch" by narrowing the peer is rejected, from either
side:

```yaml
  - name: OpticalPort
    namespace: Dcim
    inherit_from:
      - DcimPort
    relationships:
      - name: device
        peer: DcimSwitch     # REJECTED at schema check
        cardinality: one
        optional: false
        identifier: device__ports
```

```text
DcimOpticalPort's relationship device inherited from DcimPort
must have the same peer (DcimDevice != DcimSwitch)
```

So **kind-to-kind pairing between two generic-typed
families is not expressible in the schema.** It goes in
a Python check, or it goes unenforced. Hierarchy
relationships are the exception; if the pairing is
really containment, model it as a hierarchy.

### 2. A Dropdown's choice list, but only loudly in one direction

| Override on the concrete kind | Result |
| ----------------------------- | ------ |
| restates `kind` + full `choices` + `default_value` | loads, works |
| omits `choices` | **rejected at load**: `The property 'choices' is required for kind=Dropdown` |
| omits `kind` | bare `KeyError: 'kind'` |
| declares a different `kind` | `must be the same kind ["Dropdown", "Text"]` |
| restates a **shorter** list | **loads silently**, then rejects the new value at object-write time |
| restates a **longer** list | **loads silently**, that kind accepts a value the generic never declared |

Adding a choice to the generic therefore looks like a
one-line change and is not. Guard it with a test that
compares each restated list against the generic's, or
put `allow_override: none` on the generic's attribute
and give up per-kind defaults.

### 3. Where `order_by` resolves

`order_by` on a generic resolves against that generic's
**own** declarations only. That is why `DcimDevice` above
orders by metadata: it declares no `name`, so
`order_by: [name__value]` on it would be rejected. Swap
the metadata entry for `name__value` and the load fails:

```text
DcimSwitch.order_by: attribute 'name' not defined on this schema (entry: 'name__value').
```

Note the message names an implementer, `DcimSwitch`
here, whose file contains no `order_by` at all. The
generic's value was copied down to it, and `DcimSwitch`
declares no `name` either. Which implementer gets named
is not fixed: whichever failing schema is validated
first is the one in the message, so on your load it may
be a sibling kind. When the named kind has no
`order_by`, look at its generics.
`DcimPort` gets away with `name__value` only because it
declares `name` itself.

## Uniqueness Scope: Generic vs Concrete Kind

The layer a `uniqueness_constraints` entry sits on
changes what it means, and the schema loads either way.
Verified against Infrahub `1.10.8+19` (the 1.11.0 development
line) using the in-memory schema validator.

### On a generic: enforced across every implementer

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

generics:
  - name: Endpoint
    namespace: Net
    human_friendly_id:
      - parent__name__value
      - name__value
      - media__value
    uniqueness_constraints:
      # Spans ALL implementers, not each one separately.
      - ["parent", "name__value"]
    attributes:
      - name: name
        kind: Text
      - name: media
        kind: Text
    relationships:
      - name: parent
        peer: LocRack
        kind: Parent
        cardinality: one
        optional: false        # required: a constrained rel must be mandatory
        identifier: rack__endpoints

nodes:
  - name: Rack
    namespace: Loc
    human_friendly_id:
      - name__value
    attributes:
      - name: name
        kind: Text

  - name: OpticalEndpoint
    namespace: Net
    inherit_from:
      - NetEndpoint

  - name: EthernetEndpoint
    namespace: Net
    inherit_from:
      - NetEndpoint
```

Loading these two objects in order:

```yaml
# 1. Succeeds
- kind: NetOpticalEndpoint
  data:
    - name: e1
      media: fibre
      parent: rack-a

# 2. REJECTED, even though the kind differs
- kind: NetEthernetEndpoint
  data:
    - name: e1
      media: copper
      parent: rack-a
```

```text
Violates uniqueness constraint 'parent-name'
```

The two objects differ in kind and differ in `media`,
so their `human_friendly_id` values differ too. They
collide only on the constrained pair, which is declared
in exactly one place.

**Declaring `uniqueness_constraints` on
`NetEthernetEndpoint` does not fix this.** A concrete
kind cannot narrow what it inherits; its own constraints
are checked *in addition to* the generic's.

### On each concrete kind: scoped per kind

Move the constraint down when the implementers are
allowed to overlap. `human_friendly_id` moves with it:
an HFID left on the generic compiles back into a
generic-scoped constraint and undoes the fix.

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

generics:
  - name: Endpoint
    namespace: Net
    # No uniqueness_constraints, no human_friendly_id, and no
    # attribute with `unique: true`. All three would be enforced
    # across every implementer from here, so all three go on the
    # concrete kinds below instead.
    attributes:
      - name: name
        kind: Text
      - name: media
        kind: Text
    relationships:
      - name: parent
        peer: LocRack
        kind: Parent
        cardinality: one
        optional: false
        identifier: rack__endpoints

nodes:
  - name: Rack
    namespace: Loc
    human_friendly_id:
      - name__value
    attributes:
      - name: name
        kind: Text

  - name: OpticalEndpoint
    namespace: Net
    inherit_from:
      - NetEndpoint
    human_friendly_id:
      - parent__name__value
      - name__value
    uniqueness_constraints:
      - ["parent", "name__value"]

  - name: EthernetEndpoint
    namespace: Net
    inherit_from:
      - NetEndpoint
    human_friendly_id:
      - parent__name__value
      - name__value
    uniqueness_constraints:
      - ["parent", "name__value"]
```

Now `e1` may exist once per kind per rack.

### Why this decides a migration's load order

Splitting one kind into several that share a generic:

| Constraint lives on | Old and new instances | Consequence |
| ------------------- | --------------------- | ----------- |
| the generic | collide | old rows must be deleted **before** the new ones load; a half-finished migration leaves neither set complete |
| each concrete kind | coexist | both sets can run side by side while the change is verified, old rows removed last |

Where both would work, putting the constraint on the
concrete kinds buys a reversible migration.

### The same trap through `human_friendly_id`

A `human_friendly_id` is compiled into a
`uniqueness_constraints` group on whatever declares it,
with relationship paths collapsed to the bare
relationship. The first generic above therefore carries
two generic-scoped groups: the one it declares, plus
`["parent", "name__value", "media__value"]` from its
HFID. Adding `media` is what keeps them apart, so the
two objects have *different* human-friendly IDs while
still colliding on the constrained pair.

Without that separation the HFID fires first, and it
fails with a message about rebasing:

```text
Node <id> / NetOpticalEndpoint uses this human-friendly ID, but does not
exist on this branch. Please rebase this branch to access <id> / NetOpticalEndpoint
```

That is not a branch problem. The upsert of the
Ethernet kind matched the Optical object, then failed
to load it under the kind it asked for. See
[rules/display-human-friendly-id.md](./rules/display-human-friendly-id.md).

## Component Pattern (Modules/Slots)

Parent-child ownership with Component/Parent relationships.

```yaml
nodes:
  # Module type definition
  - name: ModuleType
    namespace: Dcim
    description: A type of installable module
    icon: mdi:expansion-card
    include_in_menu: false
    human_friendly_id:
      - "model__value"
    attributes:
      - name: model
        kind: Text
        unique: true
        order_weight: 1000
      - name: module_category
        kind: Dropdown
        order_weight: 1150
        choices:
          - name: psu
            label: Power Supply
          - name: gpu
            label: GPU
          - name: nic
            label: Network Interface Card
    relationships:
      - name: manufacturer
        peer: OrganizationManufacturer
        kind: Attribute
        cardinality: one
        optional: false
        identifier: "manufacturer__module_types"
        order_weight: 900

  # Module bay template (slot definition on a device type)
  - name: ModuleBayTemplate
    namespace: Dcim
    description: Slot for installing modules
    icon: mdi:slot-machine
    include_in_menu: false
    human_friendly_id:
      - "device_type__model__value"
      - "name__value"
    uniqueness_constraints:
      - ["device_type", "name__value"]   # Unique bay name per device type
    attributes:
      - name: name
        kind: Text
        order_weight: 1000
      - name: bay_type
        kind: Dropdown
        order_weight: 1150
        choices:
          - name: psu
            label: Power Supply
          - name: pcie
            label: PCIe Slot
    relationships:
      - name: device_type
        peer: DcimDeviceType
        kind: Parent                     # Bay belongs to a DeviceType
        cardinality: one
        optional: false
        identifier: "devicetype__module_bay_templates"

  # Module installation (tracks which module is in which slot)
  - name: ModuleInstallation
    namespace: Dcim
    description: Module installed in a device bay
    icon: mdi:expansion-card-variant
    include_in_menu: false
    human_friendly_id:
      - "device__name__value"
      - "slot_name__value"
    display_label: "{{ device__name__value }} / {{ slot_name__value }}"
    uniqueness_constraints:
      - ["device", "slot_name__value"]   # One module per slot per device
    attributes:
      - name: slot_name
        kind: Text
        order_weight: 1000
      - name: status
        kind: Dropdown
        default_value: active
        order_weight: 1100
        choices:
          - name: active
            label: Active
            color: "#00FF00"
          - name: empty
            label: Empty
            color: "#808080"
    relationships:
      - name: device
        peer: DcimGenericDevice
        kind: Parent                     # Installation belongs to a Device
        cardinality: one
        optional: false
        identifier: "device__modules"
        order_weight: 900
      - name: bay
        peer: DcimModuleBayTemplate
        kind: Attribute
        cardinality: one
        optional: false
        identifier: "modulebay__installations"
        order_weight: 920
      - name: module_type
        peer: DcimModuleType
        kind: Attribute
        cardinality: one
        optional: true                   # Empty if slot is vacant
        identifier: "moduletype__installations"
        order_weight: 950
```

**Key patterns:**

- `ModuleBayTemplate` -> `DeviceType` via Parent/Component
- `ModuleInstallation` -> `Device` via Parent/Component
- `uniqueness_constraints` ensure one module per slot per device
- `display_label` combines device name + slot name with Jinja2

---

## IPAM Schema (Inheriting Built-in Types)

IP address management inheriting from Infrahub built-in types.

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

nodes:
  - name: IPAddress
    namespace: Ipam
    description: IP Address
    label: IP Address
    icon: mdi:ip
    include_in_menu: false
    inherit_from:
      - BuiltinIPAddress           # Built-in type provides address field
    order_by:
      - address__value
    display_label: address__value
    uniqueness_constraints:
      - [address__value, ip_namespace]
    human_friendly_id:
      - address__value
      - ip_namespace__name__value
    attributes:
      - name: fqdn
        label: FQDN
        kind: Text
        optional: true
        parameters:
          regex: "(?=^.{1,253}$)(^(((?!-)[a-zA-Z0-9-]{1,63}(?<!-))|((?!-)[a-zA-Z0-9-]{1,63}(?<!-)\.)+[a-zA-Z]{2,63})$)"
    relationships:
      - name: interface
        peer: InterfaceLayer3
        optional: true
        cardinality: one

  - name: Prefix
    namespace: Ipam
    description: IPv4 or IPv6 network
    icon: mdi:ip-network
    include_in_menu: false
    inherit_from:
      - BuiltinIPPrefix            # Built-in type provides prefix field
    order_by:
      - prefix__value
    display_label: prefix__value
    uniqueness_constraints:
      - [prefix__value, ip_namespace]
    human_friendly_id:
      - prefix__value
      - ip_namespace__name__value
    attributes:
      - name: status
        kind: Dropdown
        choices:
          - name: active
            label: Active
          - name: deprecated
            label: Deprecated
          - name: reserved
            label: Reserved
    relationships:
      - name: organization
        peer: OrganizationGeneric
        optional: true
        cardinality: one
        kind: Attribute
        order_weight: 1200
      - name: gateway
        label: L3 Gateway
        identifier: prefix__gateway    # Identifier for same-type relationship
        peer: IpamIPAddress
        optional: true
        cardinality: one
        kind: Attribute
        order_weight: 1500
```

**Key patterns:**

- Inherits from `BuiltinIPAddress` / `BuiltinIPPrefix`
  (provides address/prefix fields)
- `regex` validation on FQDN attribute
- `identifier` on gateway relationship (same peer type as other IP relationships)
- `uniqueness_constraints` combines attribute with namespace relationship

---

## Extensions Pattern (Cross-File Relationships)

Adding relationships between nodes defined in different schema files.

```yaml
---
# yaml-language-server: $schema=https://schema.infrahub.app/infrahub/schema/latest.json
version: "1.0"

# Define new nodes
nodes:
  - name: VLAN
    namespace: Ipam
    description: Isolated layer two domain
    icon: mdi:lan-pending
    menu_placement: IpamL2Domain
    uniqueness_constraints:
      - [vlan_id__value, l2domain]
    human_friendly_id:
      - name__value
    attributes:
      - name: name
        kind: Text
      - name: vlan_id
        kind: Number
      - name: status
        kind: Dropdown
        choices:
          - name: active
            label: Active
            color: "#7fbf7f"
    relationships:
      - name: l2domain
        peer: IpamL2Domain
        optional: false
        cardinality: one
        kind: Attribute
        order_weight: 1200

# Extend EXISTING nodes from other schema files.
# `IpamPrefix` and `IpamVLAN` here are marketplace-published
# kinds, not platform core -- the Builtin IPAM primitives are
# BuiltinIPAddress, BuiltinIPNamespace and BuiltinIPPrefix.
# Confirm the kind with `infrahubctl schema show <Kind>` before
# extending it; see rules/reuse-verify-kind-availability.md.
extensions:
  nodes:
    - kind: IpamPrefix             # Add VLAN relationship to Prefix
      relationships:
        - name: vlan
          peer: IpamVLAN
          optional: true
          cardinality: one
          kind: Attribute
          order_weight: 1400

    - kind: InterfaceLayer2        # Add VLAN relationships to L2 interfaces
      relationships:
        - name: untagged_vlan
          label: Untagged VLAN
          peer: IpamVLAN
          optional: true
          cardinality: one
          kind: Generic
          identifier: interface_l2__untagged_vlan
        - name: tagged_vlan
          label: Tagged VLANs
          peer: IpamVLAN
          optional: true
          cardinality: many
          kind: Generic
          identifier: interface_l2__tagged_vlan
```

**Key patterns:**

- `extensions.nodes` adds to existing nodes without modifying their schema file
- Each extension references existing node by `kind`
- New relationships/attributes are added to the existing node's definition
- Keeps schemas modular -- each file can focus on its domain

---

## Network Interface Schema (Multiple Generics Composing Behavior)

Advanced pattern showing interface composition with multiple generics.

```yaml
generics:
  # Base interface
  - name: Interface
    namespace: Dcim
    description: Generic Network Interface
    include_in_menu: false
    display_label: name__value
    order_by: [device__name__value, name__value]
    uniqueness_constraints:
      - [device, name__value]
    human_friendly_id:
      - device__name__value
      - name__value
    attributes:
      - name: name
        kind: Text
        order_weight: 1000
      - name: mtu
        label: MTU
        kind: Number
        default_value: 1514
        order_weight: 1300
      - name: status
        kind: Dropdown
        default_value: active
        order_weight: 1200
        choices:
          - name: active
            label: Active
            color: "#A9CCE3"
          - name: disabled
            label: Disabled
            color: "#D3D3D3"
    relationships:
      - name: device
        peer: DcimGenericDevice
        identifier: device__interface
        kind: Parent
        cardinality: one
        optional: false
        order_weight: 1025

  # Layer 2 mixin
  - name: Layer2
    namespace: Interface
    include_in_menu: false
    attributes:
      - name: l2_mode
        label: Layer2 Mode
        kind: Dropdown
        optional: true
        order_weight: 1500
        choices:
          - name: access
            label: Access
          - name: trunk
            label: Trunk

  # Layer 3 mixin
  - name: Layer3
    namespace: Interface
    include_in_menu: false
    attributes:
      - name: mac_address
        kind: Text
        optional: true
        order_weight: 1550
    relationships:
      - name: ip_addresses
        peer: IpamIPAddress
        cardinality: many
        kind: Attribute
        optional: true
        order_weight: 1150

nodes:
  # Physical interface: compose all three generics
  - name: Physical
    namespace: Interface
    label: Physical Interface
    description: Physical network port
    inherit_from:
      - DcimInterface
      - InterfaceLayer2
      - InterfaceLayer3
    include_in_menu: false

  # Virtual interface: L2 + L3 but no physical endpoint
  - name: Virtual
    namespace: Interface
    label: Virtual Interface
    description: Virtual interface (VLAN, Loopback)
    inherit_from:
      - DcimInterface
      - InterfaceLayer2
      - InterfaceLayer3
    include_in_menu: false
```

**Key patterns:**

- Separate generics for L2 and L3 behavior (composition over inheritance)
- Physical interfaces combine all three generics
- Virtual interfaces can selectively include/exclude generics
- `identifier` on device relationship matches the Component side on GenericDevice

---

## Custom Menu File

Full custom menu with nested groups.

```yaml
---
apiVersion: infrahub.app/v1
kind: Menu
spec:
  data:
    - namespace: Dcim
      name: DeviceManagementMenu
      label: Device Management
      icon: "mdi:server"
      children:
        data:
          - namespace: Dcim
            name: DevicesMenu
            label: Infrastructure
            icon: "mdi:server"
            children:
              data:
                - namespace: Dcim
                  name: DellServers
                  label: Dell Servers
                  kind: DcimDellServer
                  icon: mdi:server
                - namespace: Dcim
                  name: Switches
                  label: Switches
                  kind: DcimSwitch
                  icon: mdi:switch
          - namespace: Dcim
            name: TypesMenu
            label: Types & Platforms
            icon: "mdi:cog"
            children:
              data:
                - namespace: Organization
                  name: Manufacturers
                  label: Manufacturers
                  kind: OrganizationManufacturer
                  icon: "mdi:factory"
                - namespace: Dcim
                  name: DeviceTypes
                  label: Device Types
                  kind: DcimDeviceType
                  icon: "mdi:package-variant"

    - namespace: Location
      name: LocationsMenu
      label: Locations
      icon: "mdi:map-marker"
      children:
        data:
          - namespace: Location
            name: Regions
            label: Regions
            kind: LocationRegion
            icon: "mdi:earth"
          - namespace: Location
            name: Sites
            label: Sites
            kind: LocationSite
            icon: "mdi:office-building"
          - namespace: Location
            name: Racks
            label: Racks
            kind: LocationRack
            icon: "mdi:server"
```

---

## State Management (Removing Attributes)

Use `state: absent` to remove attributes during schema migration:

```yaml
nodes:
  - name: ModuleInstallation
    namespace: Dcim
    attributes:
      - name: old_field_name
        kind: Text
        state: absent              # This attribute will be removed
      - name: new_field_name
        kind: Text
        order_weight: 1000         # Replacement attribute
```
