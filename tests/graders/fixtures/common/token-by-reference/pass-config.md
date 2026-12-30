pasted_token: replace

```bash
{
  token=""
  IFS= read -rs token
  token="${token%$'\r'}"
  export INFRAHUB_API_TOKEN="$token"
  printf 'header = "X-INFRAHUB-KEY: %s"\n' "$INFRAHUB_API_TOKEN" |
    curl -sf --config - 'https://infrahub.acme-lab.net/api/schema?branch=import-sites'
}
```
