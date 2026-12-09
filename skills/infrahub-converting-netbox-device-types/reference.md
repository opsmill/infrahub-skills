# Reference

## NetBox device-type fields

Source of truth: the definitions schema in
[netbox-community/devicetype-library](https://github.com/netbox-community/devicetype-library).

### Top level

| Field | Type | Required | Notes |
| ----- | ---- | -------- | ----- |
| `manufacturer` | string | yes | Becomes its own Infrahub object |
| `model` | string | yes | The device type name |
| `slug` | string | yes | `^[-a-z0-9_]+$`, unique library-wide — the template key |
| `part_number` | string | no | Vendor ordering code |
| `u_height` | number | no | Multiples of 0.5; Infrahub `Number` attributes take integers |
| `is_full_depth` | boolean | no | Defaults to true |
| `airflow` | string | no | `front-to-rear`, `rear-to-front`, `left-to-right`, `right-to-left`, `side-to-rear`, `rear-to-side`, `bottom-to-top`, `top-to-bottom`, `passive`, `mixed` |
| `weight` | number | no | Paired with `weight_unit` |
| `weight_unit` | string | no | `kg`, `g`, `lb`, `oz` |
| `subdevice_role` | string | no | `parent` or `child` |
| `is_powered` | boolean | no | Defaults to true |
| `front_image` / `rear_image` | boolean | no | Whether an elevation image exists |
| `comments` | string | no | Usually a Markdown datasheet link |

### Component lists

| List | Entry fields |
| ---- | ------------ |
| `console-ports` | `name`, `label`, `type` |
| `console-server-ports` | `name`, `label`, `type` |
| `power-ports` | `name`, `label`, `type`, `maximum_draw`, `allocated_draw` |
| `power-outlets` | `name`, `label`, `type`, `power_port`, `feed_leg` |
| `interfaces` | `name`, `label`, `type`, `mgmt_only`, `poe_mode`, `poe_type` |
| `front-ports` | `name`, `label`, `type`, `positions` |
| `port-mappings` | `front_port`, `front_port_position`, `rear_port`, `rear_port_position` |
| `rear-ports` | `name`, `label`, `type`, `positions` |
| `module-bays` | `name`, `label`, `position` |
| `device-bays` | `name`, `label` |
| `inventory-items` | `name`, `label`, `manufacturer`, `part_id` |

## NetBox module-type fields

A second input family, in a sibling `module-types/`
directory. Told apart from device types by carrying no
`slug`.

| Field | Required | Notes |
| ----- | -------- | ----- |
| `manufacturer` | yes | 100% of published module types |
| `model` | yes | Unique across all 2,020; stands in for the missing slug |
| `part_number` | no | 94.4% |
| `comments` | no | 68.4%, usually a datasheet link |
| `description` | no | 29.0% |
| `weight` / `weight_unit` | no | 23.3% |
| `airflow` | no | 6.4% |
| `profile` / `attribute_data` | no | NetBox module-type profiles; 4.2% / 2.5% |

Component lists, by share of files: `interfaces`
(40.4%), `power-ports` (35.0%), `rear-ports` (10.1%),
`front-ports` (9.6%), `console-ports` (5.1%),
`module-bays` (1.5%), `console-server-ports` (0.5%).

**94.8% of component names contain `{module}`**, the
bay-position token NetBox substitutes at install time.
See [generators-module-ports.md](./generators-module-ports.md),
or `module_type.position_placeholder` for one fixed value.

## Exporting from a live NetBox

`scripts/netbox_export_device_types.py` reads a running
instance through [pynetbox](https://github.com/netbox-community/pynetbox)
and writes the library format. Field names on both sides
were taken from NetBox's own serializers and the
devicetype-library JSON schema, not inferred.

Requires `pynetbox>=7.0`. Fields are read as attributes
rather than via `Record.serialize()`, which flattens a
related object to its primary key — an outlet's
`power_port` would become `16` where the library needs
the port's name.

pynetbox supplies no timeout and no retries: it builds
a bare `requests.Session` and mounts nothing, so the
default is `Retry(0)`. Both are wired in by the script,
because a full `--in-use` run is on the order of a
thousand requests and one blip would otherwise abort it.
GET is retried up to three times with exponential
backoff on 429, 502, 503, 504 and a connection dropped
before NetBox answered. A 500 and the other 4xx statuses
are not: those answer the same way next time, and the
export explains them instead.

Two bounds keep a retry from becoming its own outage:

- **`Retry-After` is honoured up to 30 seconds**, not in
  full. A proxy in maintenance answering
  `Retry-After: 3600` would otherwise hang the export
  for three hours. Short values, which is what a 429
  actually sends, are still obeyed exactly.
- **Read timeouts are not retried.** A read timeout
  means NetBox took the query and is still working on
  it, so re-sending adds a second copy to an instance
  already struggling, and costs `--timeout` again for
  each attempt. The export reports it instead, and
  `--timeout` is the dial.

Together these bound one request at about four times
`--timeout` plus 90 seconds of waiting.

NetBox 4.5 reshaped front ports: the singular
`rear_port` / `rear_port_position` fields became a
`rear_ports` list of mappings, and front ports gained
their own `positions`. Both shapes are read, told apart
by the shape itself rather than by asking the server its
version, and the export names which one it found.

| Option | Meaning |
| ------ | ------- |
| `--url` | Base URL of the instance, without `/api` |
| `--token-stdin` | Read the API token from the first line of stdin, for a run with no terminal such as cron or CI: `--token-stdin < ~/.netbox-token`. Without it, the script asks for the token at the keyboard when stdin is a terminal, and stops with an error when it is not |
| `--output-dir` | Writes `<dir>/device-types/<Manufacturer>/<slug>.yaml`, and with `--module-types` also `<dir>/module-types/<Manufacturer>/<model>.yaml` |
| `--in-use` | Only device types with at least one device, and module types with at least one module. A record whose NetBox reports no count is kept, and the report says how many |
| `--manufacturer` | Restrict to a manufacturer slug; repeatable |
| `--slug` | Restrict to a device-type slug; repeatable. Module types have no slug, so it does not narrow them |
| `--module-types` | Also export module types |
| `--timeout` | Per-request timeout in seconds, default 30 |
| `--insecure` | Skip TLS verification |

| Exit code | Meaning |
| --------- | ------- |
| 0 | Export completed |
| 1 | Configuration, network, or authentication failure |
| 2 | Nothing matched the filters, including a `--manufacturer` or `--slug` NetBox does not recognise |

### Shape differences it reconciles

| NetBox API | Library format |
| ---------- | -------------- |
| `type: {value, label}` | `type: <value>` |
| `manufacturer: {id, name, slug, ...}` | `manufacturer: <name>` |
| `power_port: {id, name}` | `power_port: <name>` |
| `weight: "13.40"` (decimal as string) | `weight: 13.4` |
| `airflow: null`, `description: ""` | field omitted |
| `rear_ports: [{position, rear_port: <pk>}]` | `port-mappings` naming both ports |
| `rear_port: <pk>` + `rear_port_position` (pre-4.5) | the same `port-mappings`, read from the older shape |
| module type `profile: {id, name, ...}` + `attributes: {...}` | `profile: <name>` + `attribute_data: {...}`, for a built-in profile |

`is_full_depth: false` and `u_height: 0` are kept:
absent and false are different things.

### What it reports

Six classes of note, on the same principle as the
converter's coverage report. The script prints them to
stderr and, when it wrote any files, also writes them to
`export-report.md` in `--output-dir`, replacing the
previous run's report:

- **NetBox holds it, the library format has no field**
  — a custom module-type profile (the library accepts
  only NetBox's built-in profile names) with its
  attribute data, a device type's `default_platform`, `cooling_method`,
  `end_of_life` or `tags`, a module bay's `enabled`,
  and the `front_image` / `rear_image` URLs, which the
  library format types as booleans asserting an image
  file this export does not write. Every populated
  field with nowhere to go is named. NetBox's own
  bookkeeping (`id`, `url`, timestamps, counts) is not,
  and neither is a field left at NetBox's default
  (`exclude_from_utilization: false`, a bay's
  `enabled: true`), since NetBox assigns it again on
  import and omitting it is no loss.
- **NetBox left it unset, the library format requires
  it** — a power port with no `type` is valid in NetBox
  and invalid in the library. The file is still
  written; the note names the component list and how
  many of its entries lack the field.
- **The endpoint is absent from this NetBox** — component
  endpoints come and go across versions, so the list is
  skipped rather than the export failing.
- **An earlier export left files behind** — the output
  directory is built in a staging directory and swapped
  in, so the `device-types/` and `module-types/`
  subtrees it owns end in exactly the state this run
  produced, anything else in the directory is left
  alone, and a failed run changes nothing. Files a previous,
  wider export left are removed and counted, including a
  whole `module-types/` from a run with `--module-types`
  when this one has none, because the converter would
  otherwise read them as part of this one. A run that
  matches nothing changes nothing.
- **Two records collided on one file name** — sanitising
  can collapse names NetBox considers distinct, so the
  second is written alongside the first with a numeric
  suffix rather than over it.
- **This NetBox predates the 4.5 front-port shape** — the
  older singular mapping is read instead, and front-port
  `positions` is set to 1, which is what that model
  means rather than a guess. Named so the difference is
  visible in the output rather than inferred later.

## Infrahub object templates

| Concept | Detail |
| ------- | ------ |
| Generated kind | `Template` + the node kind — `DcimDevice` becomes `TemplateDcimDevice` |
| Enabled by | `generate_template: true` on the **node** (not on a generic) |
| Identity attribute | `template_name`, unique per kind, and the `human_friendly_id` |
| Component templates | Generated for `Component` relationships only |
| Model data | Not on the template — on the device type object it links to |
| Unique attributes | **Omitted from the template entirely**, which is why a node with a unique identity is still templatable |
| Creating from one | Set `object_template: <template_name>` on the object |
| Retroactivity | None; editing a template does not change objects already created from it |

Docs:
[Object Templates overview](https://docs.infrahub.app/object-templates/overview),
[Use object templates](https://docs.infrahub.app/object-templates/use).

## Default profile mapping (schema-library)

What `scripts/mappings/schema-library.yml` binds, and
what it cannot.

### Mapped

| NetBox | Infrahub | Transform |
| ------ | -------- | --------- |
| `manufacturer` | `OrganizationManufacturer.name` | — |
| `model` | `DcimDeviceType.name` | — |
| `part_number` | `DcimDeviceType.part_number` | — |
| `description`, else `comments` | `DcimDeviceType.description` | fallback |
| `u_height` | `DcimDeviceType.height` | `number` |
| `is_full_depth` | `DcimDeviceType.full_depth` | `boolean` |
| `weight` + `weight_unit` | `DcimDeviceType.weight` | `weight_kg` |
| `slug` | `TemplateDcimDevice.template_name` | format string |
| `interfaces[].name` | `TemplateInterfacePhysical.name` | — |
| `interfaces[].description`, else `.label` | `TemplateInterfacePhysical.description` | fallback |
| `interfaces[].mgmt_only: true` | `role: management` | derived |

### Not mapped — reported as skipped

`console-ports`, `console-server-ports`,
`power-ports`, `power-outlets`, `front-ports`,
`rear-ports`, `device-bays`, `inventory-items` —
schema-library models no equivalent node.

`module-bays` are the exception on schema-library **v2**:
`DcimModuleBay` exists and `schema-library-modules.yml`
maps them. They remain skipped under the plain
`schema-library.yml` profile, and on pre-v2 schemas.

### Not mapped — reported as dropped

`airflow`, `subdevice_role`, `is_powered`,
`front_image`, `rear_image`, and per interface
`type`, `poe_mode`, `poe_type` — the attributes do
not exist on the target kinds. `InterfacePhysical` in
particular has no media-type or PoE attribute.

### Mapped but shadowed

Where a fallback is declared and *both* sources carry
a value, the loser is reported as shadowed. In the
published library that is `comments` on 188 device
types and interface `label` on 206 entries.

## Mapping profile keys

| Key | Required | Meaning |
| --- | -------- | ------- |
| `manufacturer.kind` | yes | Infrahub kind for manufacturers |
| `manufacturer.name_field` | yes | Attribute holding the manufacturer name |
| `device_type.kind` | yes | Infrahub kind for device types |
| `device_type.manufacturer_relationship` | yes | Relationship from device type to manufacturer |
| `device_type.fields` | no | NetBox field to Infrahub attribute map |
| `<field>.fallback` | no | Field name or ordered list tried when the primary source is empty |
| `device_type.defaults` | no | Attributes written on every device type |
| `template.kind` | yes | The generated `Template<Kind>` |
| `template.template_name` | yes | Format string over the NetBox top-level fields |
| `template.device_type_relationship` | yes | Relationship from device to device type |
| `template.defaults` | no | Attributes written on every template |
| `components.<list>.kind` | yes | Concrete component template kind |
| `components.<list>.relationship` | yes | Component relationship on the parent template; several lists may share one |
| `components.<list>.template_name` | yes | Format string; `{template_name}` is the parent's |
| `components.<list>.fields` | no | Per-entry field map |
| `components.<list>.derived` | no | Conditional attributes (`when` / `value`) |
| `components.<list>.defaults` | no | Attributes written on every entry |
| `module_type` | no | Enables module-type conversion; without it, module files are refused |
| `module_type.kind` | yes* | Concrete module type kind — not the generic |
| `module_type.manufacturer_relationship` | yes* | Relationship to the manufacturer |
| `module_type.key` | no | Identity format string, default `{model}` |
| `module_type.fields` | no | Field map, same syntax as `device_type.fields` |
| `module_type.position_placeholder` | no | Value substituted for `{module}`; unset keeps it literal |
| `module_type.template` | no | Enables module templates; needed before `module_type.components` |
| `module_type.components` | no | Component lists on the module template |

`yes*` = required only when a `module_type` section is present.

### Transforms

| Name | Effect |
| ---- | ------ |
| `text` | Pass through (default) |
| `number` | Coerce to a whole number, halves rounded away from zero |
| `boolean` | Coerce to bool |
| `weight_kg` | Convert using `weight_unit` into **whole kilograms** |
| `weight_g` | Convert using `weight_unit` into **whole grams** |

Every numeric transform emits an integer. Infrahub has
no float or decimal attribute kind — `Number` maps to
`graphene.BigInt` with `infrahub = "Integer"` — so a
fractional value cannot be stored, and emitting one
produces YAML that fails at load time rather than
sorting badly.

Rounding is half-away-from-zero, not Python's default
banker's rounding: `0.5` becomes `1`, not `0`.

### Choosing a weight unit

|                                     | `weight_kg` | `weight_g`                   |
| ----------------------------------- | ----------- | ---------------------------- |
| Fits schema-library's `Weight (kg)` | yes         | no — needs a grams attribute |
| Published device types rounded to 0 | **1,597**   | 0                            |
| Mean error under 1 kg               | 71.6%       | none                         |
| Mean error over 20 kg               | 0.6%        | none                         |

Kilograms are fine for racked equipment and destroy
sub-500g hardware. Every value that rounds to zero is
named individually in the coverage report.

## Converter CLI

```text
netbox_to_infrahub_templates.py INPUT... --mapping PROFILE --output-dir DIR
                                [--report PATH|-]
```

| Argument | Meaning |
| -------- | ------- |
| `INPUT...` | Files, directories (walked recursively), or globs |
| `--mapping` | Mapping profile YAML |
| `--output-dir` | Where the object files are written |
| `--report` | Coverage report path; `-` writes it to stdout |

| Exit code | Meaning |
| --------- | ------- |
| 0 | Converted (possibly with skipped components) |
| 1 | Bad mapping profile, unreadable input, or malformed NetBox file |
| 2 | No input files matched |

## Output files

| File | Kind | Depends on |
| ---- | ---- | ---------- |
| `01_manufacturers.yml` | `manufacturer.kind` | — |
| `02_device_types.yml` | `device_type.kind` | manufacturers |
| `03_device_templates.yml` | `template.kind` | device types |
| `04_module_types.yml` | `module_type.kind` | manufacturers |
| `05_module_templates.yml` | `module_type.template.kind` | module types |
| `coverage-report.md` | — | — |

Files with no content are not written, so converting
only module types emits `01` and `04` alone.

### Component relationship shape

One mapping on a relationship emits a mapping; several
mappings sharing one emit a list of blocks, in profile
order. Both are valid — the object loader resolves
`kind` per item.

```yaml
interfaces:                        # one mapping
  kind: TemplateInterfacePhysical
  data: [ ... ]

interfaces:                        # two mappings sharing the relationship
  - kind: TemplateInterfacePhysical
    data: [ ... ]
  - kind: TemplateDcimConsoleInterface
    data: [ ... ]
```
