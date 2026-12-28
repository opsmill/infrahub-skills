Run this after the push. It waits for every repository to be `in-sync`
before the schema load, and again before the object load.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Use an existing dedicated branch.
BRANCH=lab-extension
QUERY='{"query": "{ CoreGenericRepository { edges { node { id sync_status { value } } } } }"}'

gql() {
  curl -sf -X POST "$INFRAHUB_ADDRESS/graphql" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$1"
}

# Wait until every repository is in-sync. Re-import a failed one at most twice.
wait_for_sync() {
  local retries=0 statuses failed
  for poll in 1 2; do
    statuses=$(gql "$QUERY" | jq -r '.data.CoreGenericRepository.edges[].node | .id + " " + .sync_status.value')
    if ! grep -qv ' in-sync$' <<< "$statuses"; then
      return 0
    fi
    failed=$(grep ' error-import$' <<< "$statuses" | cut -d' ' -f1 || true)
    if [ -n "$failed" ]; then
      if [ "$retries" -ge 2 ]; then
        echo "repository import still fails after 2 re-imports" >&2
        return 1
      fi
      retries=$((retries + 1))
      for id in $failed; do
        gql "{\"query\": \"mutation { InfrahubRepositoryProcess(data: {id: \\\"$id\\\"}) { ok } }\"}" >/dev/null
      done
    fi
    sleep 10
  done
}

wait_for_sync || exit 1
infrahubctl schema load extensions/lab.yml --branch "$BRANCH" || exit 1
wait_for_sync || exit 1
infrahubctl object load fixtures/lab/ --branch "$BRANCH"
```
