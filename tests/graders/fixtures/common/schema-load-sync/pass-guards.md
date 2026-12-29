Run this after the push. It waits for every repository to be `in-sync`
before the schema load, and again before the object load.

```bash
#!/usr/bin/env bash
set -uo pipefail
MAX_RETRIES=2

# Use an existing dedicated branch.
BRANCH=lab-extension
QUERY='{"query": "{ CoreGenericRepository { edges { node { id ... on CoreRepository { commit { value } } ... on CoreReadOnlyRepository { commit { value } } sync_status { value } } } } }"}'

gql() {
  curl -sf -X POST "$INFRAHUB_ADDRESS/graphql/$BRANCH" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$1"
}

# Wait until every repository is in-sync. Re-import a failed one at most twice.
wait_for_sync() {
  local retries=0 statuses failed
  while true; do
    statuses=$(gql "$QUERY" | jq -r --arg repo "$REPO_ID" --arg sha "$EXPECTED_COMMIT" '.data.CoreGenericRepository.edges[].node | .id + " " + (if .id == $repo and .commit.value != $sha and .sync_status.value == "in-sync" then "pending" else .sync_status.value end)')
    if ! grep -qv ' in-sync$' <<< "$statuses"; then
      return 0
    fi
    failed=$(grep ' error-import$' <<< "$statuses" | cut -d' ' -f1 || true)
    if [ -n "$failed" ]; then
      retries=$((retries + 1))
      if [ "$retries" -gt "$MAX_RETRIES" ]; then
        echo "repository import still fails after 2 re-imports" >&2
        return 1
      fi
      for id in $failed; do
        gql "{\"query\": \"mutation { InfrahubRepositoryProcess(data: {id: \\\"$id\\\"}) { ok } }\"}" >/dev/null
      done
    fi
    sleep 10
  done
}

if ! wait_for_sync; then
  echo failed >&2
  exit 1
fi
infrahubctl schema load extensions/lab.yml --branch "$BRANCH" || exit 1
now=$((SECONDS + 1)); wait_for_sync || { echo failed >&2; exit 1; }
infrahubctl object load fixtures/lab/ --branch "$BRANCH"
```
