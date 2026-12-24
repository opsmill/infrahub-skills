# infrahub-sync Source Adapter Reference

Formats and phase details that `SKILL.md` points at.
The contract facts below were read on the infrahub-sync
`main` branch at commit `139df64f`.

## API behavior file (`api-behavior.yml`)

Phase 1 writes it from the captures, and the spec,
the test fakes and the retry policy read it. Keep it in
the spec directory of the infrahub-sync checkout
(`dev/specs/<NNN>-<name>-adapter/api-behavior.yml`).

The file is a mapping with one top-level key,
`endpoints`: a list with one entry per endpoint the
sync reads, including endpoints read only to resolve a
reference (a sites endpoint that devices point at). Every
entry carries all twelve keys below, so a reader can
tell "not observed" from "forgotten".

| Key | Value | Read it from |
| --- | ----- | ------------ |
| `path` | The endpoint path without the query string. A full URL is accepted. | The captured request |
| `method` | The HTTP method, `GET` for a source | The captured request |
| `pagination` | A mapping, see [`pagination`](#pagination) | The captured next link |
| `required_headers` | Headers a request fails without, beyond authentication. `[Accept]` when nothing else is needed. | A capture sent without the header |
| `default_fields` | `all`, or the list of fields a request without field selection returns | A capture without field selection |
| `field_selection` | The query parameter that selects fields (`fields`, `$select`), or `none` | A capture with field selection |
| `filters_supported` | The server-side filter parameters that were tried and worked | Captures with a filter |
| `rate_limit` | A mapping, see [`rate_limit`](#rate_limit) | A throttled capture, or the rate-limit headers on any capture |
| `empty_result_is_valid` | `true` when an empty list is a legitimate answer; `false` when the endpoint always has rows, so an empty page means the read failed | A capture of an empty result |
| `captures` | The capture files this entry is based on | — |
| `field_quirks` | A mapping, see [`field_quirks`](#field_quirks) | The captured rows |
| `subclass_rows` | `none`, or `{discriminator: <field>}` when the endpoint also returns rows of sub-types, told apart by that field | The captured rows |

### `pagination`

| Key | Value |
| --- | ----- |
| `type` | `link_header` (a `Link` header with `rel="next"`), `body_link` (a next URL in the body, such as `@odata.nextLink`), `offset` (the client computes the next offset), `cursor`, or `none` |
| `next_link_carries` | Every query parameter the captured next link repeats, except the one that moves the page (`offset`, `cursor`). Copy it from the captured link, not from the documentation. `[]` only when the captured link really carries no other parameter. When several captures of the endpoint carry different parameters, list every parameter that any captured next link repeats: a filter repeated only in the filtered capture still belongs in the list. |
| `cursor_param` | Optional. The parameter that moves the page. |
| `total_header` | Optional. A header that gives the total row count. |

Select the next link by its relation exactly. Some APIs
send `first`, `prev`, `next` and `last` together, and a
`prev` link can carry a negative offset.

Before following a next link, check that its scheme and
host are those of the configured base URL, and raise
otherwise, as `_url` in infrahub-sync's
`webex_client.py` does. Test it with a fake that returns
a next link to another host.

### `rate_limit`

| Key | Value |
| --- | ----- |
| `status` | The status of a throttled response, for example `429` |
| `retry_after_header` | `true` when the throttled response carries `Retry-After`, otherwise `false` |
| `reset_header` | Optional. The header that gives the time the limit resets, for example `X-RateLimit-Reset` |
| `limit_header` | Optional. The header that gives the limit, for example `X-RateLimit-Limit` |
| `max_retry_after` | Optional. Replaces the 300 s default in [rules/retry-default-policy.md](./rules/retry-default-policy.md). Set it only after the user approves a longer wait. |
| `retry_statuses` | Optional. Replaces the default retried statuses when the captures show the API throttles with another status. |

When no throttled response was captured, write
`rate_limit: {observed: false}`, with any rate-limit
headers the captures carry. The default retry policy
then applies unchanged.

Record a throttled response only on the endpoint where
it was captured. When its message says the limit covers
more endpoints, for example the whole Table API, the
other endpoints still get `observed: false`, with a YAML
comment that names the wider scope and the capture it
comes from.

### `field_quirks`

A fixed vocabulary, so the test fakes can apply it
without interpretation:

| Key | Values |
| --- | ------ |
| `reference_set` | `object` when a reference field comes back as an object (`{"id": ..., "href": ...}`); `id` when it comes back as a bare ID string |
| `reference_empty` | `empty_string` when an empty reference comes back as `""`; `null`; or `absent` when the field is missing from the row |
| `unknown_selected_field` | `dropped_silently` when a field-selection parameter naming a field the endpoint lacks is ignored, with HTTP 200 and no error; `error` when the API rejects the request (record the status in the spec) |
| `value_types` | Optional. The type values come back as, for one field or for all, for example `string` when numbers come back as strings |

### Example

An invented inventory API. The values are illustrations
of the format, not facts about any product.

```yaml
endpoints:
  - path: /api/v2/devices
    method: GET
    pagination:
      type: link_header
      cursor_param: offset
      next_link_carries: [limit, fields, filter]
      total_header: X-Total-Count
    required_headers: [Accept]
    default_fields: all
    field_selection: fields
    filters_supported: [filter]
    rate_limit:
      status: 429
      retry_after_header: true
      reset_header: X-RateLimit-Reset
    empty_result_is_valid: true
    captures: [devices_page1.json, devices_page2.json, devices_unknown_field.json, devices_429.json]
    field_quirks:
      reference_set: object
      reference_empty: empty_string
      unknown_selected_field: dropped_silently
      value_types: string
    subclass_rows: {discriminator: device_class}
  - path: /api/v2/sites
    method: GET
    pagination:
      type: link_header
      cursor_param: offset
      next_link_carries: [limit, fields]
    required_headers: [Accept]
    default_fields: all
    field_selection: fields
    filters_supported: []
    rate_limit: {observed: false}
    empty_result_is_valid: false
    captures: [sites_page1.json, sites_page2.json]
    field_quirks:
      reference_set: object
      reference_empty: empty_string
      unknown_selected_field: dropped_silently
    subclass_rows: none
```

## Captures

One JSON file per response, with the request, the
status, every response header and the body:

```json
{
  "request": {"method": "GET", "path": "/api/v2/devices?limit=2&fields=id,name,site&filter=status%3Dactive"},
  "status": 200,
  "headers": {
    "Content-Type": "application/json",
    "Link": "<https://inventory.example.net/api/v2/devices?limit=2&fields=id,name,site&filter=status%3Dactive&offset=2>; rel=\"next\"",
    "X-Total-Count": "3"
  },
  "body": {"items": [{"id": "d-0001", "name": "edge-01", "site": {"id": "s-01", "href": "https://inventory.example.net/api/v2/sites/s-01"}}]}
}
```

Replacing customer values before a capture enters a
repository:

- Replace hostnames with an `example` host, and names,
  email addresses, IDs, site codes and free text with
  invented values.
- Replace each real value with the same invented value
  everywhere, so references between captures still
  resolve.
- Keep shapes, types and empty values unchanged. An
  empty string stays `""`, a number sent as a string
  stays a string.
- Keep the raw responses out of every repository. The
  redacted copies go to `tests/fixtures/<name>/` in the
  repository that holds the adapter.
- Use the same invented values in the spec, the tests,
  the example config and the docs. In a private adapter
  for an enterprise-architecture tool, the captures were
  redacted, but the customer's host and workspace names
  were in the spec and the tests.
- Before each commit, search the whole diff, not only
  the fixtures, for the customer's name, domain, host
  names and record IDs.

## Phase 0: preflight details

Run this in the infrahub-sync checkout; for a private
adapter, in a checkout of the infrahub-sync version the
customer's project runs. Stop at the first failure and
tell the user what failed. Infrahub is
not needed until phase 4, where
`infrahub-managing-sync-configs` checks it.

```bash
# The checkout follows the main contract. grep exits 1 when nothing matches,
# which is the expected result here. A match means the feature/v3-develop
# contract: stop and tell the user. A missing infrahub_sync/ directory
# (exit 2) means this is not an infrahub-sync checkout: stop.
grep -rn "BUILTIN_ADAPTER_CAPABILITIES" infrahub_sync/
```

- **Contract.** Create the adapter branch from
  `origin/main` (of the customer's repository for a
  private adapter). The `feature/v3-develop` contract
  (`BUILTIN_ADAPTER_CAPABILITIES`, planned writes) is not
  covered by this skill.
- **API login with the integration account.** Send one
  read of one record with the account the sync will use,
  and expect HTTP 200. Some systems refuse Basic
  authentication for interactive or admin accounts and
  accept it only for service accounts, so an account
  that works in the web interface can still get 401.
  Ask the user for the integration account instead of
  testing with an admin account.
- **Adapter name.** One lowercase word with no `-` and
  no `_`: `netbox`, `peeringmanager`, `genericrestapi`.
  The generated class name and the class the loader
  looks for agree only for a single lowercase word. Add
  a `sync` suffix when the name equals the vendor SDK's
  import name (`ipfabricsync`, `slurpitsync`,
  `msgraphsync`), because the generated package directory
  is put on `sys.path` and would hide the SDK.

## Adapter contract on `main`

- One module, `infrahub_sync/adapters/<name>.py` (for a
  private adapter, the file the config's `adapter:` path
  names), with two classes:
  - `<Name>Adapter(DiffSyncMixin, Adapter)`, with a `type`
    class attribute equal to the configuration name
    ignoring case, an
    `__init__(self, target, adapter, config, *args, **kwargs)`
    that calls `super().__init__(*args, **kwargs)`, and a
    `model_loader(self, model_name, model)`.
  - `<Name>Model(DiffSyncModelMixin, DiffSyncModel)`.
    A source-only model raises `NotImplementedError` from
    `create`, `update` and `delete` instead of reporting
    success.
- `super().__init__(*args, **kwargs)` forwards
  `internal_storage_engine`; leaving it out breaks the
  store.
- Define exactly one `Adapter` subclass and one
  `DiffSyncModel` subclass per module: the loader takes
  the first matching class it finds. An HTTP client class
  that subclasses neither can sit in the same module.
- If the module fails to import (a missing SDK, for
  example), `infrahub-sync generate` still succeeds and
  falls back to a plain `DiffSyncModel`. The error shows
  up later, so import the module in a unit test.
- Apply filters and transforms only on the source side,
  with `self.target == "source"`.
- An adapter that reads Infrahub, to link records to
  nodes another sync creates, does not receive
  `--branch`: infrahub-sync passes `branch` only to an
  adapter whose name contains `infrahub`. Resolve the
  branch in the order
  [rules/gate-private-adapter.md](./rules/gate-private-adapter.md)
  gives, wherever the adapter lives.
- Options that differ per schema mapping go under
  `settings.resources.<schema_mapping name>`: see
  [rules/settings-per-resource-options.md](./rules/settings-per-resource-options.md).
  infrahub-sync's `SchemaMappingModel` drops keys it does
  not declare, so an option on a `schema_mapping` entry
  never reaches the adapter.
- An error message that quotes a response body redacts
  tokens and other secrets in the whole body first, then
  truncates it. Truncating first can cut a secret in two,
  so the redaction pattern no longer matches the part
  that stays.
- Test with the record counts of the customer's source,
  not only with the two or three rows of a capture. Build
  each lookup table once per load, not once per record:
  in a private adapter, rebuilding the map of peers for
  every record took a load from 0.4 s to 33.5 s. The
  Infrahub SDK's `client.all()` reads 50 nodes per
  request by default; for thousands of nodes, raise
  `pagination_size`.
- When the adapter links records to nodes another sync
  creates, see
  [the peer-matching notes](#linking-to-nodes-another-sync-creates).
- Every record passed to the model carries `local_id`,
  the source's primary key as a string.
- Read a static field with `if field.static is not None`,
  so `0`, `false` and `""` survive.
- In a new adapter, keep the default `cursor_tier_for`,
  which returns `CursorTier.NONE`: every run reads the
  source in full. When you change an existing adapter,
  keep its `cursor_tier_for` unchanged. On `main`, the
  NetBox and Nautobot adapters return
  `CursorTier.TIMESTAMP` for the resources they map, and
  read only the records changed since the last run (the
  Nautobot adapter filters on `last_updated__gte`).
- When `empty_result_is_valid` is `false` for an
  endpoint, raise on an empty page or a body without the
  row list instead of returning zero rows. Zero rows
  reads as "every record was removed" in the diff.

Reference adapters on `main`, each for one part only.
The policy itself is the one in
[rules/retry-default-policy.md](./rules/retry-default-policy.md),
not any adapter's:

- `netbox.py` for the contract shape.
- `msgraphsync.py` for the retry status set, the shared
  budget, the stop above 300 s and the capped jitter. Its
  `Retry-After` parser reads seconds only, and its TLS
  exclusion covers certificate errors only.
- `webex.py` and `webex_client.py` for following `Link`
  headers, including the check that the next link stays
  on the configured host. Not for retries: they retry
  every 5xx, back off without jitter, and catch
  `requests.ConnectionError` without excluding TLS
  errors.
- `peeringmanager.py` for a thin subclass of the generic
  REST adapter.

Do not copy the retry setup of `aci.py`: it retries 500
and has neither the 300 s stop nor jitter.

## Linking to nodes another sync creates

When the adapter resolves a peer that another sync
creates (an owner that comes from an Entra ID sync, a
site that comes from a NetBox sync):

- Match on the most specific key first (an employee ID
  or an object ID), then fall back to a less specific one
  (an email address).
- Report a peer that matches several nodes apart from a
  peer that matches none. They have different fixes.
- Log why each unmatched peer is unmatched: not found,
  several matches, or inactive in the source.
- Filter on the record's status in the source when the
  source has one. A user who has left the company is
  otherwise reported as unmatched.
- Read the other sync's filters before you investigate
  the unmatched peers. In a private adapter, a regular
  expression in the Entra ID sync dropped one class of
  accounts, which explained part of the unmatched
  subscribers.

The order of the two syncs is set in the customer's
pipeline: see `infrahub-managing-sync-configs`.

## Phase 2: spec details

Write the spec in the infrahub-sync checkout under
`dev/specs/<NNN>-<name>-adapter/spec.md`, next to
`api-behavior.yml`.

- Cite the behavior file entry for every endpoint the
  adapter reads, for example
  "`api-behavior.yml`, endpoint `/api/v2/devices`".
- Where the captures and the vendor documentation
  disagree, follow the captures and name the
  disagreement in the spec.
- Give every requirement a number in one table, so the
  final audit in phase 6 can mark each one:

| ID | Requirement | Source | Test |
| -- | ----------- | ------ | ---- |
| FR-001 | Follow the `rel="next"` link until it is absent, sending it as captured | `api-behavior.yml`, `/api/v2/devices`, `pagination` | `test_pagination_follows_captured_next_link` |
| FR-001a | Refuse a next link whose scheme or host differs from the base URL | `pagination` | `test_next_link_to_another_host_is_refused` |
| FR-002 | Stop with an error when `Retry-After` asks for more than 300 s | Default retry policy | `test_long_retry_after_stops_the_run` |
