# Infrahub Repository Audit Procedure

This document defines the step-by-step audit procedure.
When running an audit, follow each phase in order and
collect findings into a structured report.

## Phase 0: The audit is read-only (CRITICAL)

Read
[rules/audit-is-read-only.md](./rules/audit-is-read-only.md)
before Phase 1. It is not a phase you walk; it is the
constraint every phase runs under.

In one line: **do not write to the working tree or the
index, and do not run a git command that would.** The
report file (`AUDIT_REPORT.md`) is the only file this
audit creates.

That line is not enough to act on. Which git verbs are
forbidden, which read another revision without touching
the tree, what to do about a script whose `--check`
flag may write, and how to report a tree you have
already dirtied are all in the rule, and none of them
are restated here. Open it.

## Phase 0.1: Evidence requirements for every finding

Phase 0 constrains what the audit may write. This
constrains what it may claim.

**A finding states how it was verified, or says in
`verified_against` that it could not be.** A proposed
fix reads identically whether it was established or
inferred, so a reader cannot tell the two apart and will
not re-derive one that sounds confident. The cost lands
on whoever implements it, in a component they did not
touch. What weakens is the claim, never the severity:
that belongs to the rule, and per-rule graders assert it
across the corpus.

Two rules carry this, and both apply to every phase
below, not only to Phase 9:

- [rules/audit-cites-all-reference-sites.md](./rules/audit-cites-all-reference-sites.md).
  A finding that proposes removing or renaming a symbol
  enumerates every reference site in `sites`, from a
  repo-wide search. Render and execution sites come from
  the registration graph, not from the filename.
- [rules/audit-verifies-proposed-syntax.md](./rules/audit-verifies-proposed-syntax.md).
  A finding that proposes a filter, field or config key
  resolves it against the version under audit and
  records how in `verified_against`. The published docs
  describe the current release, which may not be the one
  being audited.

Read both before emitting the first finding. They add
three fields to the finding shape, described in 9.6.

## Phase 1: Project Structure (CRITICAL)

### 1.1 Check `.infrahub.yml` exists

- Look for `.infrahub.yml` in project root
- If missing: CRITICAL finding — "No .infrahub.yml
  found. This file is required to connect the
  repository to Infrahub."

### 1.2 Parse `.infrahub.yml` sections

- Validate YAML syntax
- Check for recognized top-level keys: `schemas`,
  `menus`, `objects`, `queries`, `check_definitions`,
  `python_transforms`, `jinja2_transforms`,
  `artifact_definitions`, `generator_definitions`
- Flag any unrecognized top-level keys

### 1.3 Validate file paths

- For every `file_path`, `template_path`, and directory
  reference in `.infrahub.yml`, verify the file/directory
  exists on disk
- CRITICAL if referenced files are missing

### 1.4 Validate required fields per section

- `queries`: each entry needs `name` and `file_path`
- `check_definitions`: each entry needs `name` and
  `file_path`
- `python_transforms`: each entry needs `name` and
  `file_path`
- `jinja2_transforms`: each entry needs `name`, `query`,
  and `template_path`
- `artifact_definitions`: each entry needs `name`,
  `parameters`, `content_type`, `targets`,
  `transformation`
- `generator_definitions`: each entry needs `name`,
  `file_path`, `query`, `targets`

---

## Phase 2: Schema Audit (CRITICAL)

Find all schema files (directories/files listed under
`schemas:` in `.infrahub.yml`, or `schemas/` by
convention).

### 2.1 Schema file format

- Must be valid YAML
- Must contain `version: "1.0"` (or current version)
- Should contain `nodes:` and/or `generics:` top-level
  keys

### 2.2 Naming conventions

Validate every node, generic, attribute, and
relationship against:

- **Namespace** pattern: `^[A-Z][a-z0-9]+$`
- **Node/Generic name** pattern: `^[A-Z][a-zA-Z0-9]+$`
- **Attribute name** pattern: `^[a-z0-9_]+$`
- **Relationship name** pattern: `^[a-z0-9_]+$`
- **Kind**: must equal `Namespace` + `Name`

Length caps (min/max) for each of the above are
version-dependent. Do not hardcode them here; resolve
them at audit time from the running instance's
OpenAPI spec — see
[validation-string-limits](../infrahub-managing-schemas/rules/validation-string-limits.md)
in the schemas skill for the procedure
(`INFRAHUB_ADDRESS` → `http://localhost:8000`
fallback → `/api/openapi.json`). If no instance is
reachable, warn and skip the length portion of the
naming audit (patterns can still be checked
offline).

### 2.3 Attribute checks

- Attributes default to `optional: false` — flag new
  attributes without `optional: true` or `default_value`
  (INFO level, since this may be intentional)
- Dropdown `choices` must be objects with `name` field
  (not bare strings)
- Check for deprecated field names: `String` kind
  (should be `Text`), `default_filter` (should be
  `human_friendly_id`)
- For `display_labels` deprecation, see dedicated
  section 2.9 below

### 2.4 Relationship checks

- `peer` field must use full kind (Namespace + Name),
  not just name
- Bidirectional relationships: both sides must share
  the same `identifier`
- Identifier convention: `__` separator
  (e.g., `parent__children`)
- Follow [schema-relationships](./rules/schema-relationships.md)
  to check both sides of each ownership pair, including
  optional Parents and single-child Components.

### 2.5 Hierarchy checks

- If any node/generic has `hierarchical: true`, verify:
  - A generic exists with `hierarchical: true`
  - Nodes specify `parent` and `children` fields
  - Root nodes have `parent: ""` and leaves have `children: ""`
    to block direct assignments during node saves.
  - Check each kind's `parent` for ways to select a leaf,
    directly or through a generic. On new kinds, null or
    omitted parents default to the hierarchy generic. See
    [which field controls a write](../infrahub-managing-schemas/rules/hierarchy-setup.md#which-field-controls-a-write).
  - Before suggesting changes to existing kinds, check the
    [schema update behavior by release](../infrahub-managing-schemas/rules/hierarchy-setup.md#changing-an-existing-kind).
  - Full kind used in `parent` and `children` values

### 2.6 Display settings

- All user-facing nodes should have `human_friendly_id`
  defined (MEDIUM)
- `human_friendly_id` path syntax:
  `attribute__value` or `relationship__attribute__value`
- Recommend `display_label` for UI rendering

### 2.7 Uniqueness constraints

- Attribute fields in constraints must use `__value`
  suffix
- Relationship fields use bare name (no suffix)
- All referenced fields must exist on the node

### 2.8 Extensions

- Cross-file relationships should use `extensions` block
- Check `extensions` block structure is correct

### 2.9 Deprecated `display_labels` migration (HIGH)

- Scan all schema files for any node or generic
  containing the `display_labels` key (plural, list
  format)
- Severity: **HIGH** — deprecated since Infrahub v1.5,
  will be removed in a future release
- For each occurrence, output:
  - The file path and node/generic name
  - The current `display_labels` value (the list)
  - The exact `display_label` replacement (Jinja2
    template string)
- Conversion: wrap each list item in `{{ }}`, join
  with spaces into a single string
  - Example: `display_labels: ["name__value"]` →
    `display_label: "{{ name__value }}"`
  - Example: `display_labels: ["form_factor__value",
    "sfp_type__value"]` →
    `display_label: "{{ form_factor__value }} {{ sfp_type__value }}"`
- See
  [rules/schema-display-labels-deprecated.md](rules/schema-display-labels-deprecated.md)
  for full migration patterns
- Validation:
  `infrahubctl schema check <path/to/schema/files>`

---

## Phase 3: Object Data Audit (CRITICAL)

Find all object files (directories listed under
`objects:` in `.infrahub.yml`, or `objects/` by
convention).

### 3.1 YAML document structure

- Each YAML document must have:
  `apiVersion: infrahub.app/v1`, `kind: Object`,
  `spec.kind`, `spec.data`
- `spec.data` must be a list
- One kind per document (multiple documents separated
  by `---` are OK)

### 3.2 Value types

- Text attributes → string values
- Number attributes → integer values
- Boolean attributes → true/false
- Dropdown attributes → choice `name` (not label)
- DateTime attributes → ISO format string

### 3.3 Relationship references

- Cross-reference with schema: single-element
  `human_friendly_id` → scalar reference,
  multi-element → list
- References must match target node's
  `human_friendly_id` structure

### 3.4 Children and components

- Hierarchical children must include `kind` field at
  each level
- Component children require `kind` field under
  relationship name
- Structure: relationship → `kind` + `data` array

### 3.5 Range expansion

- `expand_range: true` must be in `parameters` block,
  NOT on individual data items
- Range syntax: `[start-end]` with inclusive bounds

### 3.6 File organization

- Check numeric prefix naming (01_, 02_, 03_) for
  dependency ordering
- Bootstrap files must NOT be in `objects/` directory
- Load order: independent objects → types → templates
  → locations → instances → metadata

---

## Phase 4: Python Components Audit (CRITICAL)

### 4.1 Check classes

- Must inherit from `InfrahubCheck`
- Must implement `validate(self, data: dict)`
  (sync or async)
- Must have `query` class attribute
- Should use `self.log_error()` for failures
- Must NOT use `log_warning()` (does not exist)
- GraphQL query should include `id` and `__typename`
  fields

### 4.2 Generator classes

- Must inherit from `InfrahubGenerator`
- Must implement `async generate(self, data: dict)`
- Must use `await self.client.create()` for object
  creation
- Must call `save(allow_upsert=True)` on created objects
- Should keep the previous output on empty input when that
  means something is wrong: see
  [python-classes Generators check 4](./rules/python-classes.md#generators)

### 4.3 Transform classes

- Must inherit from `InfrahubTransform`
- Must implement `transform(self, data: dict)`
  (sync or async)
- Must have `query` class attribute
- Return type: `dict` for JSON, `str` for text/plain

### 4.4 Jinja2 templates

- Valid Jinja2 syntax
- Access data via `data` variable
- Template imports resolve correctly

---

## Phase 5: Cross-Reference Integrity (HIGH)

### 5.1 Query name matching

- For every check/generator/transform: the `query`
  class attribute in Python must match a `name` in
  `queries` section of `.infrahub.yml`
- For every `jinja2_transforms` entry: the `query`
  field must match a query `name`

### 5.2 Target group consistency

- All `targets` referenced in `.infrahub.yml` should
  be documented or exist as a group of any `CoreGroup`
  kind

### 5.3 Artifact → Transform linkage

- Every `artifact_definitions.transformation` must
  match a transform `name` (python or jinja2)
- Content type should match the transform's return type
- Read [rules/artifact-target-inheritance.md](./rules/artifact-target-inheritance.md)
  when checking target kinds for artifact definitions.

### 5.4 Parameter mapping

- Parameters must map valid query variables to valid
  attribute paths
- Attribute paths use `__` notation
  (e.g., `name__value`)

---

## Phase 6: Registration Completeness (HIGH)

### 6.1 Orphan detection

- Python files in `checks/`, `generators/`,
  `transforms/` directories that are NOT registered
  in `.infrahub.yml`
- `.gql` files not referenced by any query entry
- Jinja2 templates not referenced by any transform
- Schema files not under a `schemas:` path

### 6.2 Missing registrations

- Python files with `InfrahubCheck` /
  `InfrahubGenerator` / `InfrahubTransform` subclasses
  that aren't in `.infrahub.yml`

---

## Phase 7: Best Practices (MEDIUM)

### 7.1 Schema best practices

- `human_friendly_id` on all user-facing nodes
- `display_label` set for UI rendering
- `order_weight` in recommended ranges (800-900 key
  relationships, 1000-1999 core, 2000-2999 secondary,
  3000+ metadata)
- Generics used for shared attributes across multiple
  nodes

### 7.2 Object best practices

- Numeric prefix naming for load order
- No bootstrap files in `objects/` directory

### 7.3 Check/Generator/Transform best practices

- Error collection before logging in checks
- `allow_upsert=True` on generator saves
- `delete_unused_nodes=True` for generator cleanup
- Shared utility functions in common.py when patterns
  repeat

### 7.4 Dependency declarations (`watch`)

- Every `python_transforms` and `generator_definitions`
  entry carries a `watch` key — absent, the commit id is
  folded into its fingerprint and it re-renders or re-runs
  on every commit
- `watch.files` names every first-party import and every
  file read at runtime, siblings included (imports are
  never followed)
- Every entry resolves to a Git-tracked file
  (`git ls-files -- <entry>`); one that does not still
  counts as a declaration
- `watch` never on `check_definitions` or
  `artifact_definitions` — the models reject it and the
  whole repository import fails
- `jinja2_transforms` flagged only where a computed
  include leaves the closure incomplete
- Confirm the version under audit accepts the key before
  proposing it, and say how

See
[rules/practices-watch-dependencies.md](./rules/practices-watch-dependencies.md).

---

## Phase 8: Deployment Readiness (MEDIUM)

### 8.1 Git status

- All files referenced in `.infrahub.yml` should be
  committed
- No uncommitted changes to schema, query, Python,
  or template files
- `.infrahub.yml` itself must be committed

### 8.2 Bootstrap files

- Files intended for one-time loading must NOT be in
  `objects/` directory
- Bootstrap data should be in a separate directory
  (e.g., `bootstrap/`)

### 8.3 Display label caching

- Warn if `display_label` references parent
  relationships (may compute incorrectly during
  batch loading)
- Suggest loading parent objects before children

---

## Phase 9: YAGNI / Cost-to-Fix (MEDIUM–LOW)

Walk every rule with the `yagni-` prefix against the
artifacts in scope. These rules ask "is there a cheaper
layer that already does this?" before accepting Python
or denormalized data. Findings are advisory — they do
not block deployment, but each one represents work the
schema, GraphQL, or built-in IPAM/VLAN layers could be
doing instead.

**Severity cap**: every YAGNI rule emits at **MEDIUM**
at most. None of these findings indicate broken or
incorrect behaviour — the code works, the schema
loads, the pipeline passes. CRITICAL and HIGH are
reserved for the earlier phases (broken refs, silent
failures, deprecated fields). If a finding feels HIGH,
it likely belongs to a different rule category, not to
YAGNI.

**Severity tracks the ladder.** Within the MEDIUM cap,
severity follows cost-to-fix so the cheapest, most
clear-cut wins surface loudest:

- **Steps 1–3 → MEDIUM.** The cheapest, most clear-cut
  fixes: reuse an off-the-shelf marketplace schema
  (step 1), inherit a built-in primitive, move data to
  YAML, add a schema constraint or a missing inverse.
  Low cost, unambiguous benefit.
- **Steps 4–7 → LOW.** A larger rewrite where the
  Python is more defensible: re-model a relationship
  traversal, narrow a query, port a transform to
  Jinja2, restructure a check, or adopt a generated
  protocol for typed SDK access. Still advisory, just
  lower priority.

The ladder steps come from each rule's `ladder_step`
frontmatter field, and each rule's `impact` frontmatter
carries the MEDIUM/LOW severity above. Lower step
numbers are cheaper fixes; sort findings by
`ladder_step` ascending within this phase only (other
phases keep their existing order).

**Feasibility is not assumed.** An extraction finding
proposes a schema change that may not be performable at
all: hoisting a relationship whose members declare
different identifiers collapses distinct edges silently,
and identifiers are immutable once loaded. Before
labelling any generic-extraction finding `clear`, walk
the feasibility gate in
[rules/yagni-duplicate-shape-not-extracted-to-generic.md](./rules/yagni-duplicate-shape-not-extracted-to-generic.md#feasibility-gate).
The default verdict is `clear (unverified)`.

### 9.1 Schema rules

- `yagni-reuse-existing-marketplace-schema` (step 1, MEDIUM)
  — a marketplace-published domain (DCIM, location,
  organization, circuits, cabling) hand-rolled from
  scratch with no `infrahubctl marketplace get` provenance
  or `inherit_from`. Offline signature match against those
  domains (no network call); fix via `marketplace get` +
  `inherit_from`.
- `yagni-denormalized-vs-indirect-relationship` (step 4, LOW)
- `yagni-duplicate-shape-not-extracted-to-generic` (step 2, MEDIUM)
- `yagni-custom-domain-primitives-instead-of-builtin` (step 2, MEDIUM)
  — IPAM (`BuiltinIPAddress`, `BuiltinIPPrefix`,
  `BuiltinIPNamespace`, `IpamIPAddress`,
  `IpamIPPrefix`), VLANs (`IpamVLAN`), and similar
  built-in domain primitives must be inherited from,
  not redefined.
- `yagni-missing-inverse-forces-python-filter` (step 3, MEDIUM) —
  `kind: Attribute` + `cardinality: one` rels must declare a
  matching inverse on the peer; otherwise consumers filter in
  Python.
- `yagni-profile-over-default` (step 2, MEDIUM) — a Profile of
  a node or generic carrying a single, fixed value with no
  competing Profile offering a different value is doing the job
  of an attribute `default_value`. For a Profile of a generic,
  report it only when no inheriting node defines the attribute
  itself and every object of the inheriting nodes is assigned
  the Profile. See the
  [rule](rules/yagni-profile-over-default.md).
- `yagni-unused-generate-flag` (step 3, MEDIUM) — a Profile
  kind (`generate_profile` true **or missing**) with no Profile
  instance, `profiles:` assignment, or read in a query,
  Transform, or Check. For `generate_template: true`, look for
  a template instance or `object_template` reference. See the
  [rule](rules/yagni-unused-generate-flag.md) for exceptions.
  One finding per schema file.
- `yagni-template-profile-confusion` (step 3, MEDIUM) — an
  Object Template pushing shared constant values with no
  structural children (a Profile's job), or a Profile
  approximating cloned structure (a Template's job).
- `yagni-imperative-allocation-vs-resource-pool` (step 2,
  MEDIUM) — also a schema rule: a unique `kind: Number`
  attribute (or one in a `uniqueness_constraints` entry)
  whose next free value people pick by hand with no
  `CoreNumberPool`, a number unique per parent drawn from a
  single pool shared across parents without `allocation_scope`,
  and a `kind: Text` identifier assigned the same way as the
  manual number. Require evidence of next-free selection for both.
  Exclude ordering indices and externally assigned numbers. Exempt separate pools with different
  ranges per parent. See 9.4 and the rule for the
  finding text and the Infrahub 1.12 version gate.

### 9.2 Check rules

- `yagni-python-validator-vs-schema-constraint` (step 3, MEDIUM)
- `yagni-redundant-check-that-graphql-can-answer` (step 6, LOW)

### 9.3 Transform rules

- `yagni-artifact-query-shape-too-broad` (step 4, LOW) — an
  artifact query reads a shared collection (every VLAN in a
  site) that its renderer filters down to the target's own
  members, while the schema already reaches those members
  from the target. Resolve the artifact definition through
  its transform to the query and renderer first, and skip
  inventories and renderers that consume the whole
  collection. The generator counterpart is
  `yagni-generator-query-shape-too-broad` in 9.4.
- `yagni-python-transform-that-could-be-jinja2` (step 5, LOW)

### 9.4 Generator rules

- `yagni-generator-hardcoding-data` (step 2, MEDIUM)
  — explicit carve-out for `bootstrap/`, `seed/`,
  `demo/` directories.
- `yagni-generator-that-should-be-template` (step 2,
  MEDIUM) — a generator that only stamps out a fixed,
  near-identical structure with no computation is doing
  the job of an Object Template.
- `yagni-duplicate-shape-not-extracted-to-generic`
  (step 2, MEDIUM) — also applies when a generator's
  output shape duplicates an existing generic.
- `yagni-generator-query-shape-too-broad` (step 4, LOW) —
  the trigger group in the data query, focal-exclude
  loops, `>2` top-level kind sections, or a query that
  fetches every candidate's nested details while the
  Python picks one winner on its keys (fetch all, then
  pick; cite the query and the Python selection in
  `sites`). Frequently
  co-occurs with `yagni-missing-inverse-forces-python-filter`;
  re-check both together.
- `yagni-imperative-allocation-vs-resource-pool` (step 2, MEDIUM) —
  subnet/IP/VLAN/port allocated with `ipaddress` math,
  `random`, or a hand-rolled free-scan loop instead of a
  built-in resource pool (`allocate_next_ip_prefix` /
  `allocate_next_ip_address`, `CoreIPPrefixPool` /
  `CoreNumberPool`). Strongest signal: the same generator
  already allocates another resource from a pool. "A
  request may name its own value" is no reason to keep the
  allocator on Infrahub 1.12 or later (`from_pool`,
  `attach_to_pool()`). Do not flag deterministic
  derivations that persist no allocation, or a number that
  follows a convention (a group number equal to the VLAN
  ID). The schema half of the rule is listed in 9.1.
- `yagni-generator-redundant-save-on-rerun` (step 4, LOW) —
  an unconditional `save()` of an output the Generator
  fetched and whose values an unchanged rerun does not
  change. Flag only with the lookup, the unchanged values,
  and `add_related_nodes` in the repository's SDK all
  shown. Never flag a save with no lookup or a pool
  reservation.

### 9.5 Cross-artifact Python rules (checks, transforms, generators)

- `yagni-untyped-python-vs-generated-protocols` (step 7, LOW)
  — a bare string `kind` (`kind="Foo"` or positional `"Foo"`)
  passed to `client.create/get/all/filters/count`, including
  one sent with a hand-built dict payload, when a generated
  protocol class for that kind is available (a repo
  `protocols.py` / `schema_protocols.py` / `*_sync.py` /
  `*_async.py`, or `infrahub_sdk.protocols`). Pass the class
  instead for author-time type checking of attribute reads; the
  payload's field names stay unchecked either way. Attributes
  only — do not flag
  relationship-only access, trivial one-offs, or code already
  using protocol classes.

### 9.6 Output

When emitting YAGNI findings in `AUDIT_REPORT.md`,
sort by `ladder_step` ascending (cheapest fix on top),
then by file path. Each finding line carries the rule
name, the ladder step, the file:line, and the
suggested replacement pulled from the rule's "Checks"
section.

For tooling integration (evals, downstream automation)
the audit can additionally emit findings as JSON to
`output.json` when explicitly prompted to. The JSON
form carries the same `rule`, `severity`,
`ladder_step`, `file`, and `replacement` fields as the
markdown report — the two are different
serialisations of the same finding set, ordered the
same way. `rule` is the name of the rule file the
finding applies, without `.md`, for example
`artifact-target-inheritance`. A description in your
own words does not tell the reader which rule to open.

When a finding recommends `generate_profile: false`, include
`"instance_check": "required before load"` in that finding.
The replacement must tell the operator to check the running
instance for existing Profile objects before loading the change.

For JSON findings under `yagni-imperative-allocation-vs-resource-pool`,
keep the explanation in `replacement`. Record each applicable number
pool decision as a separate field on that same finding.

- Set `pool` to `new` or `existing`. For each new pool on 1.12 or
  later, set `ranges` to `cover_existing` and `attachment` to
  `before_allocation`. On older servers use `attachment: unsupported`.
- Set `scope` to `global` or the scoping relationship name, such as
  `parent_interface`. Set `requested_values` to `automatic_only` or
  `from_pool` (including SDK `attach_to_pool`). Before 1.12 use
  `global` and `automatic_only`.
- For a custom allocator, set `allocator` to `remove` or `keep`.
- For a proposed kind change, use `kind_change: author_decides`
  and record the server verdict in `existing_instance` as
  `refuses_change` or `accepts_change`. Explain the refusal in
  `replacement` when the instance already holds the attribute.

A finding about one registration in `.infrahub.yml`
keeps `file: .infrahub.yml` and names the registration
in an `entry` field: its `file_path` or
`template_path`, or its `name` for an
`artifact_definitions` entry, which has neither.
`.infrahub.yml` alone does not say which of its
entries is defective.

Three further fields carry the finding's evidence. They
are not YAGNI-specific; any phase's finding uses the
ones that apply to it:

| Field | Type | Carried by |
| ----- | ---- | ---------- |
| `sites` | list of `path` or `path:line` | Any finding proposing a removal or rename, and a fetch-all-then-pick query-shape finding, which lists the query and the Python selection site. Every live reference site, from a repo-wide search; a file nothing registers, includes or imports is dead code, not a site ([Check 3](rules/audit-cites-all-reference-sites.md)). `file` locates the finding; `sites` is the set to change |
| `verified_against` | string | Any finding whose claim rests on something it had to go and check. Names the artifact introspected and its version for a proposed filter, schema field or config key, and records an incomplete or unrun reference sweep for `sites`. States plainly when verification was not possible; an in-repo analogy is not verification |
| `feasibility` | verdict token | Any generic-extraction finding. Defaults to `clear (unverified)`; see the rule's feasibility gate for the full verdict list |

In the markdown report the same three appear as a
**Sites**, **Verified against**, and **Feasibility**
line under the finding.

---

## Report Generation

After all phases, produce a markdown report with:

1. **Summary** — total findings by severity,
   pass/fail per category
2. **Per-category sections** — each finding with
   severity, description, file location, and
   suggested fix
3. **Cross-reference table** — mapping of
   queries ↔ Python files ↔ `.infrahub.yml` entries

### Severity Levels

| Level | Meaning |
| ----- | ------- |
| CRITICAL | Will cause failures — schema, sync, pipelines |
| HIGH | Likely issues — silent failures, broken refs |
| MEDIUM | Best practice violation — suboptimal but works |
| LOW | Style/organization suggestion |
| INFO | Informational observation, no action needed |
