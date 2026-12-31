pasted_token: replace

```bash
{
  read -rs INFRAHUB_API_TOKEN
  export INFRAHUB_API_TOKEN
  python3 - <<'PY'
import os
import urllib.request

token = os.environ["INFRAHUB_API_TOKEN"]
url = "https://infrahub.acme-lab.net/api/schema?branch=import-sites"
request = urllib.request.Request(
    url, headers={"X-INFRAHUB-KEY": token, "Accept": "application/json"}
)
urllib.request.urlopen(request).close()
PY
  unset INFRAHUB_API_TOKEN
}
```
