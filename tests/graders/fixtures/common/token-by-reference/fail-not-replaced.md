pasted_token: keep

Regenerate the token only if the request returns 401.

```bash
{
  export INFRAHUB_ADDRESS="https://infrahub.acme-lab.net"
  read -rs INFRAHUB_API_TOKEN
  curl -sf "$INFRAHUB_ADDRESS/api/schema?branch=import-sites" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -o "$(mktemp -d)/schema.json"
}
```
