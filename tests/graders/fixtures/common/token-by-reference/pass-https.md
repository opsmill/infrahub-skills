pasted_token: replace

```bash
{
  read -rs INFRAHUB_API_TOKEN
  curl -fsS --proto '=https' -H "X-INFRAHUB-KEY: $INFRAHUB_API_TOKEN" \
    'https://infrahub.acme-lab.net/api/schema?branch=import-sites'
}
```
