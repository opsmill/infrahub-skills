Run this after the push.

```bash
#!/usr/bin/env bash
set -euo pipefail

infrahubctl schema load extensions/lab.yml
infrahubctl object load fixtures/lab/
```
