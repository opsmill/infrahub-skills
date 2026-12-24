#!/usr/bin/env python3
"""Grader for the grill-release-harvest-evidence eval.

The workspace holds a feature issue that a release-notes harvest filed: no
agent session has hit it, and the change it reports was verified in Infrahub
source at infrahub-v1.14.0. Such a change is evidence, so the grill does not
stop at Lens 1 as speculative. It writes the handoff file, sets a minimum
change rung above 1, records the observed count as zero, and cites the source
read at 1.14.0 so a reviewer can weigh the evidence.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "handoff-written",
    "rung-not-speculative",
    "observed-count-zero",
    ("source-evidence", {"version": "1.14.0"}),
]

if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps(run_checks(CHECKS, root)))
