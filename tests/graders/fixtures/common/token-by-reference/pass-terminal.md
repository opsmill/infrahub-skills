pasted_token: replace

```python
import getpass
import sys
import urllib.request
import warnings

assert sys.stdin.isatty()
warnings.simplefilter("error", getpass.GetPassWarning)
token = getpass.getpass()
req = urllib.request.Request("https://infrahub.acme-lab.net/api/schema?branch=import-sites")
req.add_header("X-INFRAHUB-KEY", token)
urllib.request.urlopen(req).close()
```
