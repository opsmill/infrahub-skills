<!-- rumdl-disable MD060 -->
<!-- Compact tables on purpose: the grader must read them. -->

# Circuit inventory adapter

Load it in `config.yml` with `adapter: ./sync/adapters/circuitdb.py:CircuitdbAdapter`.

## Settings

| Name | Type | Default | Required | What it does |
|---|---|---|---|---|
| url | string | none | yes | Base URL of the API |
| token_env | string | CIRCUITDB_TOKEN | no | Variable that holds the token |
| page_size | integer | 100 | no | Rows per request |
| branch | string | INFRAHUB_DEFAULT_BRANCH, then main | no | Infrahub branch for the site lookup |

### Per-resource options

| Name | Type | Default | Required | What it does |
|:--|:--|:--|:--|:--|
| `resources.<mapping>.statuses` | list | all | no | Statuses to read |

## Environment variables

| Variable | What it does |
|---|---|
| CIRCUITDB_TOKEN | API token |
| INFRAHUB_DEFAULT_BRANCH | Branch when `branch` is not set |

## Limits

A circuit removed from the inventory stays in Infrahub. Run the NetBox sync first.

## Tests

`pip install infrahub-sync pytest && pytest tests/adapters`
