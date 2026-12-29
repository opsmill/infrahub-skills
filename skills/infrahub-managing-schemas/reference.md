# Infrahub Schema Property Reference

Complete reference for all schema properties. JSON
Schema validation available at:
`https://schema.infrahub.app/infrahub/schema/latest.json`

## Top-Level Schema File

| Property | Type | Required | Default | Description |
| -------- | ---- | -------- | ------- | ----------- |
| `version` | string | **Yes** | - | Always `"1.0"` |
| `generics` | list | No | `[]` | GenericSchema defs |
| `nodes` | list | No | `[]` | NodeSchema defs |
| `extensions` | object | No | `{}` | SchemaExtension |

---

## Node Properties

Properties for entries in the `nodes:` list.
**Required: `name`, `namespace`.**

### Identity & Display

| Property | Type | Default | Constraints | Description |
| -------- | ---- | ------- | ----------- | ----------- |
| `name` | string | *required* | PascalCase | Node name |
| `namespace` | string | *required* | First upper | Namespace |
| `description` | string | null | - | Short desc |
| `label` | string | null | - | Display name |
| `icon` | string | null | Iconify value | e.g., `mdi:server` |
| `display_label` | string | null | - | Jinja2 template |
| `human_friendly_id` | list | null | - | Human-readable ID paths |
| `order_by` | list | null | - | Default sort order |

### Menu & Visibility

| Property | Type | Default | Description |
| -------- | ---- | ------- | ----------- |
| `include_in_menu` | boolean | null | Show in nav menu |
| `menu_placement` | string | null | Parent generic kind |
| `documentation` | string | null | URL to docs |

### Inheritance & Hierarchy

| Property | Type | Default | Description |
| -------- | ---- | ------- | ----------- |
| `inherit_from` | list | `[]` | Generic kinds to inherit |
| `parent` | string | null | Parent kind checked when saving a child. `""` blocks direct parent assignment on the root. |
| `children` | string | null | Peer for writes to this node's children. `""` blocks direct assignment on the leaf. A child setting its own `parent` skips this field. |
| `hierarchy` | string | null | Internal (auto-set) |

On a new kind, null or omitted `parent` and `children` default to the
hierarchy generic. See [which field controls a write](./rules/hierarchy-setup.md#which-field-controls-a-write)
for node saves and `RelationshipAdd`.

### Constraints

| Property | Type | Default | Description |
| -------- | ---- | ------- | ----------- |
| `uniqueness_constraints` | list | null | `__value` for attrs, bare for rels |
| `branch` | enum | `"aware"` | `aware`, `agnostic`, `local` |

### Advanced

| Property | Type | Default | Description |
| -------- | ---- | ------- | ----------- |
| `state` | enum | `"present"` | `present` or `absent` |
| `generate_profile` | boolean | `true` | Auto-generate Profile — see rules/extension-object-profile.md |
| `generate_template` | boolean | `false` | Auto-generate Template — see rules/extension-object-template.md |

---

## Generic Properties

Generics use **all the same properties as nodes**,
plus:

| Property | Type | Default | Description |
| -------- | ---- | ------- | ----------- |
| `hierarchical` | boolean | `false` | Enable hierarchical mode |
| `used_by` | list | `[]` | Internal — nodes using this |

**Generics do NOT have**: `inherit_from`, `parent`,
`children`.

---

## Attribute Types

| Kind | Description | Special Properties |
| ---- | ----------- | ------------------ |
| `Text` | Standard text | `regex`, `min_length`, `max_length` (via `parameters` block; top-level deprecated) |
| `TextArea` | Multi-line text | Same as Text (via `parameters` block; top-level deprecated) |
| `Number` | Integer | `min_value`, `max_value`, `excluded_values` under [`parameters`](#attribute-parameters-kind-specific) |
| `Boolean` | True/false | - |
| `Checkbox` | Boolean variant | - |
| `DateTime` | Date and time | - |
| `Dropdown` | Selection list | Requires `choices` |
| `IPHost` | IP host (e.g., 192.168.1.1/24) | - |
| `IPNetwork` | IP network (e.g., 192.168.0.0/24) | - |
| `MacAddress` | MAC address | - |
| `Email` | Email address | - |
| `URL` | URL | - |
| `Password` | Encrypted password | - |
| `HashedPassword` | Pre-hashed password | - |
| `JSON` | JSON data | - |
| `Any` | Any type | - |
| `List` | List of values | [`parameters.regex`](#attribute-parameters-kind-specific) applies to each item |
| `File` | File reference | - |
| `Bandwidth` | Bandwidth value | - |
| `Color` | Hex color | - |

**Deprecated**: `String` (use `Text`),
`NumberPool` (special internal use)

## Attribute Properties

| Property | Type | Default | Constraints | Description |
| -------- | ---- | ------- | ----------- | ----------- |
| `name` | string | *required* | snake_case | Attr name |
| `kind` | string | *required* | AttributeKind | Attr type |
| `label` | string | null | - | Display label |
| `description` | string | null | - | Help text |
| `default_value` | any | null | - | Default value |
| `unique` | boolean | `false` | - | Globally unique |
| `optional` | boolean | **`false`** | - | **Mandatory by default** |
| `read_only` | boolean | `false` | - | Cannot modify |
| `order_weight` | integer | null | - | Display order |
| `enum` | list | null | - | Valid values |
| `choices` | list | null | - | Dropdown choices |
| `allow_override` | enum | `"any"` | `"none"`/`"any"` | Profile override |
| `state` | enum | `"present"` | - | `absent` to remove |
| `deprecation` | string | null | - | Deprecation msg |

### Attribute Parameters (kind-specific)

#### Text/TextArea parameters

```yaml
- name: hostname
  kind: Text
  parameters:
    regex: "^[a-zA-Z0-9-]+$"
    min_length: 3
    max_length: 64
```

#### List parameters

On save, Infrahub converts each item to a string and
applies Python `re.match` from the start. Anchor the
end too. Without `\Z`, this pattern accepts `locality`.

```yaml
- name: route_types
  kind: List
  parameters:
    regex: '^(?:local|remote)\Z'
```

On Infrahub 1.12.5 and 1.12.7, schema validation matches
the entire serialized list. Even `["local"]` can block a
schema change. Defining the pattern before loading data
still leaves branch writes at risk. Proposed changes, merges
and rebases can run the same check when only the data changed.
An item that passes on save can then block a merge. If you
use branches, validate items with a Python Check instead of
a List `regex` until Infrahub fixes [opsmill/infrahub#11952](https://github.com/opsmill/infrahub/issues/11952).

#### Number parameters

```yaml
- name: vlan_id
  kind: Number
  parameters:
    min_value: 1
    max_value: 4094
    excluded_values: "1,1002-1005,4094"
```

Use a comma-separated string of unsigned integers and
inclusive `start-end` ranges without spaces. Start must
be at most end. Only pairs of ranges undergo the overlap
check. Even a shared endpoint counts, so `1002-1004,1004-1005`
fails. Check that `schema_strict_mode` is enabled before
replacing a Python Check. Infrahub checks Number bounds
and exclusions on save only in strict mode.

### Computed Attributes

```yaml
- name: computed_field
  kind: Text
  read_only: true
  computed_attribute:
    kind: Jinja2
    jinja2_template: >-
      {% if asset_tag__value %}
      {{ asset_tag__value }}
      {% else %}N/A{% endif %}
```

### Dropdown Choices

```yaml
- name: status
  kind: Dropdown
  default_value: active
  choices:
    - name: active               # Internal value (required)
      label: Active              # Display text (optional)
      description: "Operational" # Help text (optional)
      color: "#00FF00"           # Hex color (optional)
    - name: planned
      label: Planned
      color: "#0000FF"
```

---

## Relationship Properties

| Property | Type | Default | Constraints | Description |
| -------- | ---- | ------- | ----------- | ----------- |
| `name` | string | *required* | snake_case | Rel name |
| `peer` | string | *required* | PascalCase | Target kind |
| `kind` | enum | `"Generic"` | See table | Rel type |
| `label` | string | null | - | Display label |
| `description` | string | null | - | Help text |
| `identifier` | string | null | snake_case | Match both sides |
| `cardinality` | enum | **`"many"`** | `"one"`/`"many"` | Count |
| `optional` | boolean | **`true`** | - | **Optional by default** |
| `direction` | enum | `"bidirectional"` | bi/out/in | Direction |
| `on_delete` | enum | `cascade` on Component, `no-action` on other kinds | no-action/cascade | Delete behavior |
| `order_weight` | integer | null | - | Display order |
| `min_count` | integer | 0 | - | Min related objects |
| `max_count` | integer | 0 | - | Max (0=unlimited) |
| `read_only` | boolean | `false` | - | Cannot modify |
| `allow_override` | enum | `"any"` | `"none"`/`"any"` | Profile override |
| `state` | enum | `"present"` | - | `absent` to remove |
| `common_parent` | string | null | Peer's `Parent` relationship name | The node needs a `Parent` of the same name and peer kind. Set it on both sides so writes from either side require peers to [share the same parent object](./rules/relationship-common-parent.md). |
| `common_relatives` | list | null | - | Must share relatives |
| `deprecation` | string | null | - | Deprecation msg |

### Relationship Kinds

| Kind | Use Case | Typical Pattern |
| ---- | -------- | --------------- |
| `Generic` | Standard relationship | Default, no special semantics |
| `Attribute` | "Belongs to" style | `Device -> DeviceType` |
| `Component` | Parent owns children | `Device -> Interfaces` (many) |
| `Parent` | Child points to parent | `Interface -> Device` (one) |
| `Group` | Group membership | Special group relationships |
| `Hierarchy` | Hierarchical locations | Auto-managed |

### Component/Parent Pattern

Always define both sides with matching `identifier`:

```yaml
# On the parent (Device):
- name: interfaces
  peer: DcimInterface
  kind: Component
  cardinality: many
  identifier: "device__interface"

# On the child (Interface):
- name: device
  peer: DcimGenericDevice
  kind: Parent
  cardinality: one
  optional: false              # Required on every kind: Parent
  identifier: "device__interface"
```

---

## Extensions

Add attributes/relationships to nodes defined in other
schema files:

```yaml
extensions:
  nodes:
    - kind: OrganizationProvider
      attributes:
        - name: website
          kind: URL
          optional: true
      relationships:
        - name: sites
          peer: LocationSite
          cardinality: many
          optional: true
```

### NodeExtensionSchema Properties

| Property | Type | Required | Description |
| -------- | ---- | -------- | ----------- |
| `kind` | string | **Yes** | Node kind to extend |
| `attributes` | list | No | New attributes to add |
| `relationships` | list | No | New relationships to add |
| `inherit_from` | list | No | Additional generics |

---

## Menu Configuration

Menus are defined in separate YAML files:

```yaml
---
apiVersion: infrahub.app/v1
kind: Menu
spec:
  data:
    - namespace: Dcim
      name: DeviceManagement
      label: Device Management
      icon: "mdi:server"
      children:
        data:
          - namespace: Dcim
            name: Devices
            label: Devices
            kind: DcimGenericDevice
            icon: "mdi:server"
```

### Menu Item Properties

| Property | Type | Description |
| -------- | ---- | ----------- |
| `namespace` | string | Namespace for the menu item |
| `name` | string | Unique name |
| `label` | string | Display text |
| `icon` | string | MDI/Iconify icon |
| `kind` | string | Optional - node kind for leaves |
| `children.data` | list | Nested sub-menu items |

---

## Built-in Types

These types are built into Infrahub and can be
referenced without defining them:

| Type | Description |
| ---- | ----------- |
| `BuiltinTag` | Tag system (use in `tags` rels) |
| `BuiltinIPAddress` | Base IP address (for IPAM) |
| `BuiltinIPPrefix` | Base IP prefix (for IPAM) |
| `CoreArtifactTarget` | Artifact generation target |
| `CoreFileObject` | File storage capability (auto file metadata + GraphQL upload mutation) |

---

## order_weight Convention

| Range | Purpose |
| ----- | ------- |
| 900-999 | Primary relationships |
| 1000-1099 | Primary identifying attributes |
| 1100-1499 | Secondary attributes |
| 1500-1999 | Tertiary/optional attributes |
| 2000-2999 | Advanced/computed/metadata |
| 3000+ | Tags and generic relationships |

---

## Naming Constraints Summary

| Element | Convention | Pattern |
| ------- | ---------- | ------- |
| Node name | PascalCase | `^[A-Z][a-zA-Z0-9]+$` |
| Namespace | First upper | `^[A-Z][a-z0-9]+$` |
| Attr name | snake_case | `^[a-z0-9\_]+$` |
| Rel name | snake_case | `^[a-z0-9\_]+$` |
| Identifier | snake_case | `^[a-z0-9\_]+$` |
| Kind (auto) | NS + Name | - |
| Description | Free text | - |
| Label (attr) | Free text | - |
| Label (node) | Free text | - |

Length caps live in
[validation-string-limits](./rules/validation-string-limits.md);
they are resolved from the live Infrahub schema at
validation time rather than duplicated here.
