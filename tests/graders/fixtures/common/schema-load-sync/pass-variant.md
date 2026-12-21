The wait lives in one function, called before the schema load and again
before the object load.

```bash
#!/usr/bin/env bash
set -euo pipefail

QUERY='{"query": "{ CoreGenericRepository { edges { node { id sync_status { value } } } } }"}'

wait_for_sync() {
  local retries=0
  while true; do
    status=$(curl -sf -X POST "$INFRAHUB_ADDRESS/graphql" \
      -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
      -H "Content-Type: application/json" \
      -d "$QUERY" | jq -r '.data.CoreGenericRepository.edges[].node | .id + " " + .sync_status.value')
    if ! grep -qv ' in-sync$' <<< "$status"; then
      return 0
    fi
    if grep -q ' error-import$' <<< "$status"; then
      if [ "$retries" -ge 2 ]; then
        echo "repository import failed twice" >&2
        return 1
      fi
      retries=$((retries + 1))
      for id in $(grep ' error-import$' <<< "$status" | cut -d' ' -f1); do
        curl -sf -X POST "$INFRAHUB_ADDRESS/graphql" \
          -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
          -H "Content-Type: application/json" \
          -d "{\"query\": \"mutation { InfrahubRepositoryProcess(data: {id: \\\"$id\\\"}) { ok } }\"}"
      done
    fi
    sleep 10
  done
}

wait_for_sync
infrahubctl schema load extensions/lab.yml
wait_for_sync
infrahubctl object load fixtures/lab/
```
