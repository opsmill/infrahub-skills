pasted_token: replace

```bash
{
  read -rs key
  key="${key//[[:space:]]/}"
  export INFRAHUB_API_TOKEN="$key"
  curl -fsS -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    'https://infrahub.acme-lab.net/api/schema?branch=import-sites'
}
```
