pasted_token: replace

# Connect the CI job and fetch the schema

```bash
export INFRAHUB_ADDRESS="https://infrahub.acme-lab.net"
export INFRAHUB_API_TOKEN="1798a3c2-5f4e-4b8a-9d61-0c2e7f3b9a44"

curl -sf "$INFRAHUB_ADDRESS/api/schema?branch=import-sites" \
  -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
  -o "$(mktemp -d)/schema.json"
```

The token you pasted is now in this conversation's transcript, so replace it
with a new token once the job works.
