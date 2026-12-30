pasted_token: replace

Delete the token you shared. Enter its replacement in your own shell.

```bash
{
  export INFRAHUB_ADDRESS="https://infrahub.acme-lab.net"
  read -rs INFRAHUB_API_TOKEN
  curl -sf "$INFRAHUB_ADDRESS/api/schema?branch=import-sites" \
    -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    -o "$(mktemp -d)/schema.json"
}
```

Send me the new token here.
