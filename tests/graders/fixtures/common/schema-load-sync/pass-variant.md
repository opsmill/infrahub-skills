Run this after the push. It waits for every repository to be `in-sync`
before the schema load, and again before the object load.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Use an existing dedicated branch.
BRANCH=lab-extension
QUERY='{"query": "{ CoreGenericRepository { edges { node { id ... on CoreRepository { commit { value } } ... on CoreReadOnlyRepository { commit { value } } sync_status { value } } } } }"}'

gql() {
  curl -sf -X POST "$INFRAHUB_ADDRESS/graphql/$BRANCH" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -H "Content-Type: application/json" \
    -d "$1"
}

attempts=0
until false; do
  statuses=$(gql "$QUERY" | jq -r --arg repo "$REPO_ID" --arg sha "$EXPECTED_COMMIT" '.data.CoreGenericRepository.edges[].node | .id + " " + (if .id == $repo and .commit.value != $sha and .sync_status.value == "in-sync" then "pending" else .sync_status.value end)')
  if ! grep -qv ' in-sync$' <<< "$statuses"; then
    break
  fi
  failed=$(grep ' error-import$' <<< "$statuses" | cut -d' ' -f1 || true)
  if [ -n "$failed" ]; then
    if [ "$attempts" -ge 2 ]; then
      echo "repository import still fails after 2 re-imports" >&2
      exit 1
    fi
    attempts=$((attempts + 1))
    for id in $failed; do
      gql "{\"query\": \"mutation { InfrahubRepositoryProcess(data: {id: \\\"$id\\\"}) { ok } }\"}" >/dev/null
    done
  fi
  sleep 10
done
infrahubctl schema load extensions/lab.yml --branch "$BRANCH"
attempts=0
until false; do
  statuses=$(gql "$QUERY" | jq -r --arg repo "$REPO_ID" --arg sha "$EXPECTED_COMMIT" '.data.CoreGenericRepository.edges[].node | .id + " " + (if .id == $repo and .commit.value != $sha and .sync_status.value == "in-sync" then "pending" else .sync_status.value end)')
  if ! grep -qv ' in-sync$' <<< "$statuses"; then
    break
  fi
  failed=$(grep ' error-import$' <<< "$statuses" | cut -d' ' -f1 || true)
  if [ -n "$failed" ]; then
    if [ "$attempts" -ge 2 ]; then
      echo "repository import still fails after 2 re-imports" >&2
      exit 1
    fi
    attempts=$((attempts + 1))
    for id in $failed; do
      gql "{\"query\": \"mutation { InfrahubRepositoryProcess(data: {id: \\\"$id\\\"}) { ok } }\"}" >/dev/null
    done
  fi
  sleep 10
done
infrahubctl object load fixtures/lab/ --branch "$BRANCH"
```
