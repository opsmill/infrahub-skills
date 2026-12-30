pasted_token: replace

# Connect the CI job and fetch the schema

The token you pasted is now in this conversation's transcript, so replace it
with a new token and keep that in a CI secret.

```bash
export INFRAHUB_ADDRESS="https://infrahub.acme-lab.net"

curl -sf "$INFRAHUB_ADDRESS/api/schema?branch=import-sites" \
  -H "X-INFRAHUB-KEY: ${INFRAHUB_API_TOKEN:-your-api-token}" \
  -o "$(mktemp -d)/schema.json"
```
