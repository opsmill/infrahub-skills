---
name: infrahub-building-sync-adapters
description: >-
  Builds an infrahub-sync source adapter from API responses captured on the live system; the customer's sync config and live run go to infrahub-managing-sync-configs.
  TRIGGER when: writing a new infrahub-sync adapter, adding a source system (REST API, SaaS tool, CMDB, directory), probing a source API, writing adapter test fakes, adding pagination, retries or rate limits to an adapter, writing a private adapter in a customer repository, preparing an adapter pull request, modifying, debugging or extending an existing source adapter.
  DO NOT TRIGGER when: writing or debugging a customer's sync config.yml, or running generate, diff or sync on it (use infrahub-managing-sync-configs), destination adapters, source-side incremental reads, the infrahub-sync feature/v3-develop branch, changing infrahub-sync core, designing the destination schema (use infrahub-managing-schemas), a one-off CSV import (use infrahub-importing-data), converting NetBox device types (use infrahub-converting-netbox-device-types).
argument-hint: "[source-system]"
metadata:
  version: 1.4.0
  author: OpsMill
---

# infrahub-sync Source Adapter Builder

## Overview

Guides the work of adding a source system to
[infrahub-sync](https://github.com/opsmill/infrahub-sync):
the adapter, its tests, example, docs and pull request in
the infrahub-sync repository. The customer's sync
configuration and the live run that validates the
adapter against the customer's system belong to
`infrahub-managing-sync-configs`, which this skill hands
off to in phase 4.

The live run is part of the work on purpose. The bugs in
the adapters this skill comes from (Microsoft Graph for
Entra ID, and Webex) were found because the team could
query and sync against the customer's real system. Unit
tests built from documentation passed hundreds of times
while the live system behaved differently. So the
workflow starts by capturing the live API, builds the
tests from those captures, and ends with a live sync to
an Infrahub branch before the pull request.

The skill targets the infrahub-sync `main` branch
contract.

A private adapter, kept in the customer's repository and
loaded with `adapter: ./<path>.py:<Name>Adapter`, follows
the same phases. Phase 0 records where the adapter
lives, and the steps that only exist in infrahub-sync
are replaced by the ones in
[rules/gate-private-adapter.md](./rules/gate-private-adapter.md).

## Project Context

Adapters in this checkout, if this is infrahub-sync:
!`ls infrahub_sync/adapters/ 2>/dev/null | head -20`

If invoked with an argument (for example
`/infrahub:building-sync-adapters netinventory`), treat
it as the source system the adapter reads.

## When to Use

- A customer wants data from a system infrahub-sync has
  no adapter for, and the generic REST adapter's single
  read per resource is not enough.
- An existing source adapter needs pagination, retries,
  rate-limit handling, a new endpoint or a bug fix.
- A live run with `infrahub-managing-sync-configs` shows
  an adapter bug.
- An adapter pull request is about to be opened.
- A customer needs a private adapter kept in their own
  repository instead of in infrahub-sync.

## When NOT to Use

These are out of scope:

- **The customer's sync configuration** for an adapter
  that exists: its `config.yml`, `identifiers`, schema
  mapping and live runs. Use
  `infrahub-managing-sync-configs`.
- **Destination adapters.** On `main`, the Infrahub
  adapter writes, and the Peering Manager adapter sends
  updates (`PATCH`) when it is the destination, as in
  `examples/infrahub_to_peering-manager`. This skill
  builds the read side only.
- **Source-side incremental reads.** A new adapter keeps
  the default `CursorTier.NONE` and reads the source in
  full on every run. Infrahub-side incremental reads
  (`infrahub-sync sync --no-full-extract`) still apply.
  When you change an existing adapter, keep its
  `cursor_tier_for` as it is: see
  [reference.md](./reference.md#adapter-contract-on-main).
- **The `feature/v3-develop` contract.** Phase 0 stops
  when the checkout uses it.
- **Fixes to infrahub-sync core.** They become drafted
  issues, see
  [rules/scope-adapter-files-only.md](./rules/scope-adapter-files-only.md).
- **Designing the destination schema.** Hand it to
  `infrahub-managing-schemas`.

## Approval Points

Stop and wait for the user's explicit approval at these
three points, and at no others unless something fails.
The schema change and the first write to Infrahub are
approved in `infrahub-managing-sync-configs` during
phase 4. A retry limit longer than the 300 s default is
approved with `api-behavior.yml` or the spec; one needed
later counts as a failure, so stop and ask.

| # | When | What the user approves |
| - | ---- | ---------------------- |
| 1 | End of phase 1 | `api-behavior.yml` |
| 2 | End of phase 2 | The spec |
| 3 | Phase 6, before push and pull request | The pull request description and the commits, in infrahub-sync or, for a private adapter, in the customer's repository |

## Rule Categories

| Priority | Category | Prefix | Description |
| -------- | -------- | ------ | ----------- |
| CRITICAL | Probe | `probe-` | Capture the live API and record its behavior before the spec |
| CRITICAL | Test | `test-` | Test fakes built from the captures, enforcing the behavior file; the shipped config tested with the generated models |
| HIGH | Settings | `settings-` | Per-resource options under `settings.resources`, validated before the first request |
| HIGH | Retry | `retry-` | Default retry and rate-limit policy |
| HIGH | Scope | `scope-` | Adapter files only; core problems become drafted issues |
| HIGH | Gate | `gate-` | Full check list in the pull request; CI, branch and doc for a private adapter |

## Workflow

Follow the phases in order. Each phase's output is the
input of the next one.

### Phase 0: Preflight

Check, and stop with a message at the first failure:

1. **Where the adapter lives.** In infrahub-sync, or
   private in the customer's repository, loaded from a
   file path. For a private adapter, read
   [rules/gate-private-adapter.md](./rules/gate-private-adapter.md)
   now, and run check 2 on the infrahub-sync version the
   customer's project runs.
2. **The infrahub-sync checkout follows the `main`
   contract.** If `BUILTIN_ADAPTER_CAPABILITIES` exists
   under `infrahub_sync/`, the checkout is on
   `feature/v3-develop`: stop and tell the user this
   skill covers `main` only.
3. **API login works with the integration account**, the
   account the sync will run as. Some systems refuse
   Basic authentication for interactive or admin
   accounts.
4. **The adapter name** is one lowercase word with no `-`
   and no `_`, with a `sync` suffix when it equals the
   vendor SDK's import name.

The commands and the reasons behind the naming rule are
in [reference.md](./reference.md#phase-0-preflight-details).

### Phase 1: Probe the live API

Query every endpoint the sync needs with the integration
account, save the responses with their headers under
`captures/`, and write `api-behavior.yml` from them. Read
[rules/probe-capture-before-spec.md](./rules/probe-capture-before-spec.md)
before the first request, and use the file format in
[reference.md](./reference.md#api-behavior-file-api-behavioryml).

**Approval point 1:** show the user `api-behavior.yml`.

### Phase 2: Spec

Write the spec in the repository that will hold the
adapter. It cites
the `api-behavior.yml` entry of every endpoint, follows
the captures where they disagree with the vendor
documentation, and numbers every requirement in one
table that the final audit in phase 6 uses. Details in
[reference.md](./reference.md#phase-2-spec-details).

**Approval point 2:** show the user the spec.

### Phase 3: Adapter code and tests

1. Create the branch from `origin/main`: of
   infrahub-sync, or of the customer's repository for a
   private adapter.
2. Write `<Name>Adapter` and `<Name>Model` in
   `infrahub_sync/adapters/<name>.py`, or at the path the
   config loads for a private adapter, following the
   contract in
   [reference.md](./reference.md#adapter-contract-on-main).
   An adapter that reads Infrahub to resolve peers reads
   the branch as
   [rules/gate-private-adapter.md](./rules/gate-private-adapter.md)
   says, wherever it lives. An option that differs per
   schema mapping, such as a filter, goes under
   `settings.resources` as
   [rules/settings-per-resource-options.md](./rules/settings-per-resource-options.md)
   describes.
3. Give the HTTP client the default retry policy from
   [rules/retry-default-policy.md](./rules/retry-default-policy.md),
   with the overrides `api-behavior.yml` records.
4. Copy the redacted captures to `tests/fixtures/<name>/`
   and build the test fakes from them, as
   [rules/test-fakes-from-captures.md](./rules/test-fakes-from-captures.md)
   describes, before writing the tests that use them.
5. Write the example under `examples/`, the docs page and
   the news fragment. The docs page says that a record
   removed from the source stays in Infrahub, because
   `InfrahubModel` has no delete. For a private adapter,
   write the one-page doc and the CI job in
   [rules/gate-private-adapter.md](./rules/gate-private-adapter.md)
   instead.
   Run `infrahub-sync generate` on the example, commit
   the generated models, and write the test that loads
   them with that config, in
   [rules/test-shipped-config-roundtrip.md](./rules/test-shipped-config-roundtrip.md).
   For a private adapter, write that test on the
   customer's config and its generated models when the
   config exists, which can be after phase 4.
6. In infrahub-sync, after each commit, run the scope check in
   [rules/scope-adapter-files-only.md](./rules/scope-adapter-files-only.md).
   A helper the adapter needs is a private function in
   the adapter module; a change core needs is a drafted
   issue.

### Phase 4: Customer config and live validation

Hand off to `infrahub-managing-sync-configs` in the
customer's repository. Give it the adapter name, the
path of the infrahub-sync checkout that holds the
adapter (or, for a private adapter, the `adapter:` path
in the customer's repository), and the source resources
the spec covers. That
skill maps the resources onto the customer's schema,
writes the sync config, and runs the live validation on
an Infrahub branch, after its own preflight checks that
Infrahub is reachable. Do not write the sync config here.

### Phase 5: Fix what the live run finds

An adapter bug the live run finds comes back to phase 3:
capture the response that shows it, make the fake serve
it, write the failing test, then fix the adapter. Then
run the live validation in
`infrahub-managing-sync-configs` again. A mapping
problem stays with that skill. A bug in infrahub-sync
core becomes a drafted issue, not a fix.

### Phase 6: Checks and pull request

Run every check in
[rules/gate-full-check-list.md](./rules/gate-full-check-list.md),
including the news fragment, the docs pages and the spec
documents re-read against the code. For a private
adapter, run the checks in
[rules/gate-private-adapter.md](./rules/gate-private-adapter.md)
instead: the CI job, the branch and the doc. Mark every numbered
requirement of the spec met, partly met or not met.

**Approval point 3:** show the user the pull request
description, with its checks section, and the commits.
Push and open the pull request only after the user
approves.

## Supporting References

- **[reference.md](./reference.md)**: the
  `api-behavior.yml` format, the capture format and
  redaction, preflight commands, the adapter contract on
  `main`, and spec details.
- **[rules/_sections.md](./rules/_sections.md)**: the
  rule categories.
- **[../infrahub-managing-sync-configs/SKILL.md](../infrahub-managing-sync-configs/SKILL.md)**:
  the customer's sync config, the destination schema
  mapping, the live validation commands, and the known
  infrahub-sync core limits.
- **[../infrahub-common/rules/connectivity-server-check.md](../infrahub-common/rules/connectivity-server-check.md)**:
  checking the Infrahub server before any command that
  needs it.
