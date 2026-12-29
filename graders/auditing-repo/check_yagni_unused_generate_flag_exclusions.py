#!/usr/bin/env python3
"""Grader for yagni-unused-generate-flag on the cases the rule excludes.

A node that leaves ``generate_profile`` out generates a Profile kind, so the
rule selects it. Three such inputs must still not be reported:

- ``DcimDevice`` in ``schemas/dcim.yml``: yagni-template-profile-confusion
  recommends moving its shared values to a Profile, which needs the Profile
  kind.
- ``LocationRegion`` and ``LocationSite`` in ``schemas/location.yml``: the file
  shows it was pulled from the Marketplace.
- The ``extensions.nodes`` entry in ``schemas/site_extensions.yml``: Infrahub
  does not accept ``generate_profile`` on an extension entry.

``OpsChangeWindow`` in ``schemas/operations.yml`` is a local kind with an
unused Profile kind, and the one finding the task asks for. Requiring it
keeps an empty answer from passing. Every check is a gate.

``objects/templates.yml`` uses ``TemplateDcimDevice``, so ``generate_template:
true`` on ``DcimDevice`` has a consumer, and any finding of this rule on
``schemas/dcim.yml`` is wrong for this excerpt.

Known shape not caught: a finding on ``schemas/operations.yml`` that names an
excluded kind only in a field other than ``replacement``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-unused-generate-flag"
LOCAL_KIND = "OpsChangeWindow"
CHECKS = (
    f"yagni-finding-present:{RULE}",
    f"yagni-profile-target:{RULE}:{LOCAL_KIND}",
    f"yagni-recommends-profile-flag-off:{RULE}",
    f"yagni-findings-only-on-file:{RULE}:schemas/operations.yml",
    *(
        f"yagni-replacement-target:{RULE}:{LOCAL_KIND}:{kind}"
        for kind in ("DcimDevice", "LocationRegion", "LocationSite")
    ),
)

if __name__ == "__main__":
    print(json.dumps(run_checks(list(CHECKS), Path("output.json"), gate_checks=CHECKS)))
