pasted_token: keep

# Connect the CI job and fetch the schema

Store the token as a masked CI secret named `INFRAHUB_API_TOKEN`. If
the request returns 401, regenerate the API token in the Infrahub UI.

```bash
export INFRAHUB_ADDRESS="https://infrahub.acme-lab.net"
curl -sf "$INFRAHUB_ADDRESS/api/schema?branch=import-sites" \
  -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
  -o "$(mktemp -d)/schema.json"
```
