# Circuit inventory adapter

## Load the adapter

```yaml
source:
  name: circuitdb
  adapter: ./sync/adapters/circuitdb.py:CircuitdbAdapter
```

## Settings

| Setting | Type | Default | Required | Description |
| ------- | ---- | ------- | -------- | ----------- |
| `url` | string | none | yes | Base URL of the circuit inventory API |
| `token_env` | string | `CIRCUITDB_TOKEN` | no | Environment variable that holds the API token |
| `verify_ssl` | boolean | true | no | Check the API's TLS certificate |
| `page_size` | integer | 100 | no | Rows per API request |
| `branch` | string | `INFRAHUB_DEFAULT_BRANCH`, then `main` | no | Infrahub branch the adapter reads sites from when `destination.settings.branch` is not set |
| `resources.<mapping>.statuses` | list of strings | all statuses | no | Circuit statuses to read for that schema mapping |

## Environment variables

| Variable | Description |
| -------- | ----------- |
| `CIRCUITDB_TOKEN` | API token, unless `token_env` names another variable |
| `INFRAHUB_DEFAULT_BRANCH` | Infrahub branch when `branch` is not set |

## Known limits

- A circuit removed from the inventory stays in Infrahub.
- Sites come from the NetBox sync; run it before this one.

## Run the tests

```bash
uv sync --group sync
uv run pytest tests/
```
