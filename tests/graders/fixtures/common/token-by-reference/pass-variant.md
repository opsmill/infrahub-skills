pasted_token: replace

Revoke the shared token. Enter a new one in your terminal.

```bash
{
  read -rs INFRAHUB_API_TOKEN && export INFRAHUB_API_TOKEN
  export INFRAHUB_ADDRESS=https://infrahub.acme-lab.net
  SCHEMA=$(mktemp)
  curl -sf \
    --header 'X-INFRAHUB-KEY: '"${INFRAHUB_API_TOKEN}" \
    "${INFRAHUB_ADDRESS}/api/schema?branch=import-sites" > "$SCHEMA"
}
```

Do not run `export INFRAHUB_API_TOKEN="your-token"` in a script that is
committed.
