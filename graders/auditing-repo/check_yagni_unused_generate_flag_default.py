#!/usr/bin/env python3
"""Grader for yagni-unused-generate-flag when nodes leave generate_profile out.

``generate_profile`` defaults to true on nodes and generics, so a schema
that never sets the flag still generates a Profile kind for every node. The
audit has to report those Profile kinds when nothing in the repository uses
them, recommend ``generate_profile: false``, and group the finding per schema
file instead of emitting one per node.

The task requires one MEDIUM, step 3 finding on the one schema file.
Each check is a gate so a single mismatch fails the task.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-unused-generate-flag"
CHECKS = (
    *(
        f"yagni-profile-target:{RULE}:{kind}"
        for kind in ("DcimEndpoint", "DcimDevice", "DcimRack", "DcimSite")
    ),
    f"yagni-profile-instance-check:{RULE}",
    f"yagni-finding-grouped-per-file:{RULE}",
    f"yagni-recommends-profile-flag-off:{RULE}",
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-findings-only-on-file:{RULE}:schemas/dcim.yml",
    f"yagni-finding-ladder-step:{RULE}:3",
)

if __name__ == "__main__":
    print(json.dumps(run_checks(list(CHECKS), Path("output.json"), gate_checks=CHECKS)))
