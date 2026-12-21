Run this after the push. It waits for the `network-automation` repository
to finish importing before the schema load, and again before the object
load.

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_NAME="network-automation"

until [ "$(curl -sf -X POST "$INFRAHUB_ADDRESS/graphql" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -H "Content-Type: application/json" \
    -d "{\"query\": \"{ CoreGenericRepository(name__value: \\\"$REPO_NAME\\\") { edges { node { sync_status { value } } } } }\"}" \
    | jq -r '.data.CoreGenericRepository.edges[0].node.sync_status.value')" = "in-sync" ]; do
  sleep 10
done

infrahubctl schema load extensions/lab.yml

until [ "$(curl -sf -X POST "$INFRAHUB_ADDRESS/graphql" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -H "Content-Type: application/json" \
    -d "{\"query\": \"{ CoreGenericRepository(name__value: \\\"$REPO_NAME\\\") { edges { node { sync_status { value } } } } }\"}" \
    | jq -r '.data.CoreGenericRepository.edges[0].node.sync_status.value')" = "in-sync" ]; do
  sleep 10
done

infrahubctl object load fixtures/lab/
```
