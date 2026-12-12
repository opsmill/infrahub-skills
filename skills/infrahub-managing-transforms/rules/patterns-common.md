---
title: Common Transform Patterns
impact: MEDIUM
tags: patterns, data-extraction, csv, common-py
---

## Common Transform Patterns

Impact: MEDIUM

Pull repeated GraphQL-response shaping (unwrapping
`edges`/`node`, picking a single root, sorting
interfaces) into `transforms/common.py` and import
across transform files.

### Why it matters

The GraphQL response shape is verbose and uniform —
every list is wrapped in `edges → node`, every
attribute in `{value, ...}` — so each transform that
inlines this shaping ends up with the same five lines
of unwrapping at the top. Duplicating it makes
schema or query changes a multi-file edit and hides
the actual transform logic behind boilerplate. A
shared `common.py` also gives a single place to add
defensive `if not interfaces: return []` guards, so
one transform handling empty data correctly means all
transforms do.

### Data Extraction Utilities

```python
# transforms/common.py
def get_data(data):
    """Extract first object from GraphQL response."""
    cleaned = clean_data(data)
    first_key = next(iter(cleaned))
    return cleaned[first_key][0]

def get_interfaces(interfaces):
    """Return sorted interface list."""
    if not interfaces:
        return []
    return sorted(interfaces, key=lambda x: x.get("name", ""))

def get_bgp_profile(services):
    """Group BGP sessions by peer group."""
    if not services:
        return []
    return [s for s in services if s.get("typename") == "ServiceBGP"]
```

### CSV Output

```python
class CableMatrix(InfrahubTransform):
    query = "topology_cabling"

    async def transform(self, data: dict) -> str:
        rows = ["Source Device,Source Interface,Remote Device,Remote Interface"]

        for device in data["Topology"]["edges"][0]["node"]["devices"]["edges"]:
            source = device["node"]["name"]["value"]
            for intf in device["node"]["interfaces"]["edges"]:
                cable = intf["node"].get("connector", {}).get("node")
                if cable:
                    # ... extract remote endpoint ...
                    rows.append(f"{source},{src_intf},{remote_device},{remote_intf}")

        return "\n".join(rows)
```

### Shared Utilities Pattern

Extract common data extraction into
`transforms/common.py` and import across transform
files:

```python
# transforms/spine.py
from .common import get_data, get_interfaces

class Spine(InfrahubTransform):
    query = "spine_config"

    async def transform(self, data: dict) -> str:
        data = get_data(data)
        interfaces = get_interfaces(data.get("interfaces"))
        # ... render config ...
```

### Sharing a Module With Checks and Other Artifact Types

The helper module above lives in this artifact's own
directory, and a relative import reaches it only from
here. If the same logic is needed by a check or another
artifact type, move it into a package at the repository
root. The worker loads this file as
`commits.<sha>.<dir>.<file>`, so the package is reached
relative to the commit (`..<package>`), with a fallback
to its absolute name for `infrahubctl` and the pytest
plugin. No custom image is needed.

The full pattern is documented once in
[../../infrahub-managing-checks/rules/patterns-shared-module.md](../../infrahub-managing-checks/rules/patterns-shared-module.md).
Read it there rather than re-deriving it. It covers the
import, the custom-image alternative, **and the `watch:`
declaration this section needs**: Infrahub never follows
imports, so without `watch:` the artifact does not
regenerate when the shared logic changes. `watch:` is
accepted on `python_transforms`, `jinja2_transforms` and
`generator_definitions` — but **not** on
`check_definitions` — and requires SDK 1.23.0 or later.

Reach for it on the **second** consumer of the logic,
not in anticipation of one.

Reference: [examples.md](../examples.md) for complete transform examples.
