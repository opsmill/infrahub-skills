pasted_token: replace

Delete the old token and enter its replacement locally.

```python
import getpass
import urllib.request

token = getpass.getpass()
url = "https://infrahub.acme-lab.net/api/schema?branch=import-sites"
req = urllib.request.Request(url, headers={"X-INFRAHUB-KEY": token})
with urllib.request.urlopen(req) as response:
    print(response.read())
```
