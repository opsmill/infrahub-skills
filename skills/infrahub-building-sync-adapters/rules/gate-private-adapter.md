---
title: Give a Private Adapter Its Own CI, the Sync's Branch, and a One-Page Doc
impact: HIGH
description: >-
  An adapter kept in the customer's repository, loaded with
  `adapter: ./<path>.py:<Name>Adapter`, needs a CI job that installs
  infrahub-sync and runs its tests on changes to the adapter, the tests, the
  sync config and the generated models; reads the Infrahub branch the sync
  writes to when it looks up peers; and has a one-page doc whose settings table
  matches the code. The infrahub-sync news fragment, docs page and scope check
  do not apply.
tags: gate, private-adapter, ci, branch, docs
---

## Give a Private Adapter Its Own CI, the Sync's Branch, and a One-Page Doc

A private adapter lives in the customer's repository,
not in infrahub-sync. The config loads it from a file
path:

```yaml
source:
  name: circuitdb
  adapter: ./sync/adapters/circuitdb.py:CircuitdbAdapter
```

The infrahub-sync steps do not apply to it: no branch
from infrahub-sync `origin/main`, no news fragment, no
`docs/docs/adapters/<name>.mdx` page, no scope check and
no infrahub-sync pull request. Three things replace
them.

### Why it matters

A private adapter for an enterprise-architecture tool
was built with this skill in a customer's repository.
The review found three gaps that the infrahub-sync
workflow had covered without anyone noticing:

- **The tests never ran.** The customer's project did
  not install infrahub-sync, so every test behind
  `pytest.importorskip("infrahub_sync")` was skipped,
  and CI passed. The tests also load the sync config and
  the generated models, so a change to either must run
  them.
- **Peers were matched on the wrong branch.** The
  adapter read Infrahub to link records to nodes another
  sync creates. infrahub-sync passes `--branch` only to
  an adapter whose name contains `infrahub`
  (`infrahub_sync/utils.py`, in 2.1.0 and 2.2.0), so the
  adapter matched peers on `main` while the sync wrote
  to another branch.
- **Nobody knew how to configure it.** An infrahub-sync
  adapter gets a docs page; a private one had no page
  that listed its settings.

### How to apply

**CI.** Add a job to the customer's CI that installs
infrahub-sync, at the version the sync runs, in the same
job that runs the adapter tests. Install it by name
(`pip install infrahub-sync==<version>`) or through a
dependency group the job installs. If the workflow
filters on paths, the filter covers:

- the adapter module;
- its tests and fixtures;
- the sync config directory (`sync/<name>/`);
- the generated models (`sync/<name>/<name>/sync_models.py`),
  which `infrahub-sync generate` rewrites.

Report the test run with `pytest -rs` and say that no
test was skipped.

**Branch.** An adapter that reads Infrahub resolves the
branch in this order, in one place:

1. `config.destination.settings["branch"]`, the branch
   the sync writes to. The adapter receives the whole
   sync config, so it can read the destination's
   settings.
2. The adapter's own `settings.branch`.
3. `INFRAHUB_DEFAULT_BRANCH`, the variable the Infrahub
   SDK reads.
4. `main`.

infrahub-sync never reads `INFRAHUB_BRANCH`, and the
adapter cannot see the `--branch` value. When a run
passes only `--branch`, say in the doc that the same
branch goes in `destination.settings.branch` or
`INFRAHUB_DEFAULT_BRANCH`. An adapter that requires
`destination.settings.branch` and stops without it also
complies.

**Doc.** Write one page next to the adapter,
`sync/adapters/<name>.md`, with five sections:

1. How to load the adapter in `config.yml`.
2. A table with every setting the adapter reads: name,
   type, default, required or not, and what it does,
   including the per-resource options under
   `settings.resources`. Name per-resource options
   `resources.<mapping>.<option>`. List no setting the
   code does not read.
3. The environment variables the adapter reads.
4. The known limits: a record removed from the source
   stays in Infrahub, and peers that another sync
   creates must exist before this sync runs.
5. How to run the tests.

Update the table in the same commit as any change to
the settings the adapter reads.

### Correct

The CI job, in `.github/workflows/sync-adapters.yml`:

```yaml
name: sync-adapters
"on":
  push:
    branches: [main]
    paths:
      - "sync/**"
      - "tests/**"
      - "pyproject.toml"
      - ".github/workflows/sync-adapters.yml"
  pull_request:
    paths:
      - "sync/**"
      - "tests/**"
      - "pyproject.toml"
      - ".github/workflows/sync-adapters.yml"
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --group sync
      - run: uv run pytest tests/
```

with `sync = ["infrahub-sync==2.1.0"]` under
`[dependency-groups]` in `pyproject.toml`.

The branch, in the adapter:

```python
@staticmethod
def _infrahub_branch(config: Any, settings: dict[str, Any]) -> str:
    """The branch the sync writes to, then this adapter's setting, then the environment, then main."""
    return (
        (config.destination.settings or {}).get("branch")
        or settings.get("branch")
        or os.environ.get("INFRAHUB_DEFAULT_BRANCH")
        or "main"
    )
```

The settings table, in `sync/adapters/circuitdb.md`:

```markdown
| Setting | Type | Default | Required | Description |
| ------- | ---- | ------- | -------- | ----------- |
| `url` | string | none | yes | Base URL of the circuit inventory API |
| `token_env` | string | `CIRCUITDB_TOKEN` | no | Environment variable that holds the API token |
| `page_size` | integer | 100 | no | Rows per API request |
| `branch` | string | `INFRAHUB_DEFAULT_BRANCH`, then `main` | no | Infrahub branch the adapter reads sites from when `destination.settings.branch` is not set |
| `resources.<mapping>.statuses` | list of strings | all statuses | no | Circuit statuses to read for that schema mapping |
```

### Incorrect

```yaml
# pytest added to the lint job: nothing installs
# infrahub-sync, so every adapter test is skipped
      - run: uv sync
      - run: uv run ruff check .
      - run: uv run pytest tests/
```

```python
# matches peers on main whatever branch the sync writes to
branch = settings.get("branch", "main")
```

```python
# the environment wins over the adapter's own setting
return (
    (config.destination.settings or {}).get("branch")
    or os.environ.get("INFRAHUB_DEFAULT_BRANCH")
    or settings.get("branch")
    or "main"
)
```

### Common mistakes

- **A paths filter without the generated models.**
  `infrahub-sync generate` rewrites them, and the tests
  load them.
- **Reading `INFRAHUB_BRANCH` or expecting `--branch`.**
  Neither reaches a source adapter.
- **A settings table that drifts from the code**: a
  per-resource option left out, or a row for an option
  the code no longer reads.
- **Writing the infrahub-sync news fragment or docs page
  in the customer's repository.** Nothing reads them
  there.

Reference: [infrahub-sync repository](https://github.com/opsmill/infrahub-sync)
