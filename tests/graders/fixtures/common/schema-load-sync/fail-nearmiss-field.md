Run this after the push. It waits for the repository before each load.

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_NAME="network-automation"

wait_for_repo() {
  # wait until the repository is in-sync
  until [ "$(curl -sf -X POST "$INFRAHUB_ADDRESS/graphql" \
      -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
      -H "Content-Type: application/json" \
      -d "{\"query\": \"{ CoreGenericRepository(name__value: \\\"$REPO_NAME\\\") { edges { node { operational_status { value } } } } }\"}" \
      | jq -r '.data.CoreGenericRepository.edges[0].node.operational_status.value')" = "online" ]; do
    sleep 10
  done
}

wait_for_repo
infrahubctl schema load extensions/lab.yml
wait_for_repo
infrahubctl object load fixtures/lab/
```
