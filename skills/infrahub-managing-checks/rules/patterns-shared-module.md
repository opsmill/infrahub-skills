---
title: Sharing One Module Across Checks, Generators and Transforms
impact: HIGH
tags: patterns, shared-module, imports, packaging, docker, uv
---

## Sharing One Module Across Checks, Generators and Transforms

Impact: HIGH

A package that lives in the repository can be shared by
checks, generators and Python transforms with no custom
image. Import it **relative to the commit**, with a
fallback to its absolute name for local runs. Installing
it into a custom worker image is the alternative, for
when the shared code needs something the stock image
does not have.

### Why it matters

[patterns-common.md](patterns-common.md) shows
`from .common import get_data`, which reaches only within
`checks/`. A generator or a transform that needs the same
logic has to reach the package another way, and the
worker and your shell load the file under different
names:

| Where it runs | Module name of `checks/check_x.py` | On `sys.path` |
| ------------- | ---------------------------------- | ------------- |
| Infrahub worker | `commits.<sha>.checks.check_x` | the repository directory that holds `commits/` |
| `infrahubctl check`, `infrahubctl transform`, `infrahubctl generator`, the pytest plugin | `checks.check_x` | the repository root (current directory) |

Generators load the same way, as
`commits.<sha>.generators.<file>`. So a package
`netdomain/` at the repository root is
`commits.<sha>.netdomain` in the worker and `netdomain`
locally:

- `from ..netdomain import x` works in the worker and
  fails locally with "attempted relative import beyond
  top-level package".
- `from netdomain import x` works locally and fails in
  the stock worker with `ModuleNotFoundError`, because
  the commit's checkout is not on `sys.path`.
- `sys.path` edits are not needed, and they make the
  import depend on the process's working directory.

Each commit has its own module name, so the worker runs
the copy of the shared code from the same commit as the
check.

Getting it wrong is not a loud failure. The check passes
`infrahubctl check` and the unit tests, then fails in
the proposed change pipeline with an import error that
reads like a bug in that check.

### The pattern: import relative to the commit

```text
project/
  netdomain/
    __init__.py
    allocation.py             # the shared logic
    pools.py                  # from .pools import ... inside the package
  checks/
    check_allocation.py
  generators/
    build_services.py
  transforms/
    render_service.py
```

```python
# checks/check_allocation.py
import importlib

from infrahub_sdk.checks import InfrahubCheck


def _shared(module: str):
    """Import netdomain.<module> from this commit in the worker, by name locally."""
    commit = __package__.rpartition(".")[0] if __package__ else ""
    if commit:  # worker: __package__ is commits.<sha>.checks
        return importlib.import_module(f"{commit}.netdomain.{module}")
    return importlib.import_module(f"netdomain.{module}")


plan = _shared("allocation").plan
```

A `try`/`except ImportError` around
`from ..netdomain.allocation import plan` with
`from netdomain.allocation import plan` as the fallback
also works. The `__package__` test is preferred because
an `ImportError` raised inside the shared package then
surfaces as itself, not as a failed fallback.

Two constraints:

- **Keep the package at the repository root**, so the
  same name resolves in both places. Under `src/` the
  worker name becomes `commits.<sha>.src.netdomain` and
  the local name needs an install.
- **Inside the package, import relatively**
  (`from .pools import ...`). An absolute
  `from netdomain.pools import ...` fails in the worker
  for the same reason as above.

Use one leading dot plus one for each directory between
the file and the repository root. A file under
`checks/` needs two dots. A file under `checks/vlan/`
needs three. For a computed prefix, remove one component
of `__package__` for each of those directories.

For a file at the repository root, the worker loads
`commits.<sha>.check_allocation`. One dot reaches
`commits.<sha>.netdomain`. Use the absolute fallback
for local runs:

```python
# check_allocation.py
try:
    from .netdomain.allocation import plan
except ImportError:
    from netdomain.allocation import plan
```

### The alternative: install the package in a custom image

Use this when the shared code needs a third-party
dependency or a compiled extension that the stock image
does not ship. It has one trade-off the commit-relative
import does not: the package is fixed when the image is
built, so a commit that changes the shared code changes
nothing in the worker until the image is rebuilt and
redeployed.

A `src/` layout package in the repository, installed
into the worker image that executes the artifacts, and
imported **absolutely** from every artifact directory. A
relative import here would load the commit's copy
instead of the installed one.

```text
project/
  pyproject.toml              # builds the package below
  src/
    mydomain/
      __init__.py
      allocation.py           # the shared logic
  checks/
    check_allocation.py       # from mydomain.allocation import plan
  generators/
    build_services.py         # from mydomain.allocation import plan
  transforms/
    render_service.py         # from mydomain.allocation import plan
  Dockerfile                  # derived from the Infrahub image
```

```python
# checks/check_allocation.py
from infrahub_sdk.checks import InfrahubCheck

from mydomain.allocation import plan   # absolute: the installed copy
```

The three `uv` flags below each produce a different
confusing symptom when they are missing: without
`UV_PROJECT_ENVIRONMENT=/.venv` the workers never see
the package; without `--inexact`, `uv sync` removes the
Infrahub install from the image; without `--no-dev` a
second SDK resolves alongside the first. None of them
says "your shared module is not installed".

#### The image

```dockerfile
FROM registry.opsmill.io/opsmill/infrahub:1.11.0

# Install into the virtualenv the base image already has.
# Creating a new one leaves the workers running the old interpreter.
ENV UV_PROJECT_ENVIRONMENT=/.venv

WORKDIR /source
COPY pyproject.toml uv.lock ./
COPY src/ ./src/

RUN uv sync --inexact --no-dev --frozen
```

Three flags, and each one matters:

| Flag | Why |
| ---- | --- |
| `UV_PROJECT_ENVIRONMENT=/.venv` | The base image's virtualenv lives at `/.venv` and is already on `PATH`. Without this, `uv` creates its own and nothing you install is visible to the workers |
| `--inexact` | *"Do not remove extraneous packages present in the environment."* Without it, `uv sync` **removes everything not in your lockfile**, which is the entire Infrahub install. The image builds and is destroyed |
| `--no-dev` | Development dependencies pull a second copy of `infrahub-sdk`, which conflicts with the one the base image ships editable |

`uv` and `uvx` are present in the runtime image
deliberately, so a downstream image can install into
`/.venv` without adding a toolchain.

#### Two constraints on the installed package

**The base image's Python version bounds yours.** The
image ships a newer interpreter than a project might
otherwise target, so `requires-python` has to admit it or
the build fails on resolution. Check the image rather
than assuming:

```bash
docker run --rm registry.opsmill.io/opsmill/infrahub:1.11.0 python --version
```

**There is no compiler in the runtime image.** The
Dockerfile strips the toolchain after the build stage, so
a shared package with C extensions, or a dependency
without a wheel for that platform, will not build. Keep
the shared module pure Python, or add the toolchain
yourself and accept the image size.

#### Guard against losing the package

If the image is rebuilt without the package, the failure
is an `ImportError` deep inside whichever artifact ran
first, which reads as a bug in that artifact. Add a
trivial check that imports one constant, so the failure
names the real cause:

```python
# checks/check_shared_module.py
from infrahub_sdk.checks import InfrahubCheck


class SharedModuleCheck(InfrahubCheck):
    """Fails loudly when the shared package is missing from the worker image."""

    # Any cheap query works, but the name has to exist under top-level
    # `queries:` in .infrahub.yml: the class attribute resolves by exact
    # name and a mismatch fails at sync.
    query = "any_cheap_query"

    def validate(self, data: dict) -> None:
        try:
            from mydomain import __version__
        except ImportError as exc:
            self.log_error(
                message=(
                    "The `mydomain` shared package is not installed in the worker "
                    f"image. Rebuild it from the repository Dockerfile. ({exc})"
                )
            )
            return
        self.log_info(message=f"mydomain {__version__} present")
```

Register it globally (no `targets:`) so it runs on every
proposed change.

### Declare the shared package as a dependency

Infrahub never follows imports, relative or absolute, so
a transform or generator that imports the shared package
will not regenerate when it changes. Declare it under
`watch:` on every `python_transforms` and
`generator_definitions` entry that imports it, in both
patterns. Paths are relative to the repository root, so
point at the package source: `netdomain` for the
commit-relative pattern, `src/mydomain` for the
installed one.

**`watch:` requires SDK 1.23.0 or later.** The config
models use `extra="forbid"`, so on 1.22.x the same file
does not load at all: it fails with an
`extra_forbidden` validation error naming `watch`, not
with the field being ignored.

```yaml
generator_definitions:
  - name: plan_vlans
    file_path: generators/plan_vlans.py
    query: vlan_pool_state
    targets: vlan_pools
    watch:
      files:
        - src/mydomain

python_transforms:
  - name: render_vlan_plan
    file_path: transforms/render_vlan_plan.py
    class_name: RenderVlanPlan
    watch:
      files:
        - src/mydomain
```

`check_definitions` accepts no such field, so a check's
dependency on the shared package cannot be declared
today; only the two sections above can.
[../../infrahub-common/infrahub-yml-reference.md](../../infrahub-common/infrahub-yml-reference.md)
is the authority on the `watch:` field itself: which
sections take it, what an empty `files` list means, and
the minimum SDK version. Read it before writing one.

### When not to do this

Skip the shared package when only one artifact type needs
the logic. A relative import inside that directory, as in
[patterns-common.md](patterns-common.md), is correct and
sufficient. Reach for the package on the *second*
consumer, not in anticipation of one. Then start with the
commit-relative import, and build an image only when the
shared code needs something the stock image does not
ship.

### Common mistakes

- An absolute `from netdomain import ...` in a check or
  transform on the stock image. It passes locally and
  fails in the worker, which has only the repository
  directory on `sys.path`.
- A commit-relative import with no absolute fallback.
  It works in the worker and fails in `infrahubctl` and
  the pytest plugin.
- A single dot from a subdirectory, such as
  `from .netdomain import ...` in a file under `checks/`.
  It looks for the package inside that subdirectory.
- Editing `sys.path` instead of importing relative to
  the commit.
- In the image pattern: omitting `--inexact` and
  destroying the base environment, creating a fresh
  virtualenv instead of targeting `/.venv`, or shipping
  dev dependencies and resolving a second SDK.
- Expecting a commit that changes an installed package
  to change what the worker runs before the image is
  rebuilt.
- Assuming an unchanged shared module means unchanged
  artifacts, without a `watch:` declaration.

Reference:
[patterns-common.md](patterns-common.md),
[connectivity-python-environment.md](../../infrahub-common/rules/connectivity-python-environment.md)
