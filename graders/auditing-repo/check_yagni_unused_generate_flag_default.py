#!/usr/bin/env python3
"""Grader for yagni-unused-generate-flag when nodes leave generate_profile out.

``generate_profile`` defaults to true on nodes and generics, so a schema
that never sets the flag still generates a Profile kind for every node. The
audit has to report those Profile kinds when nothing in the repository uses
them, recommend ``generate_profile: false``, and group the finding per schema
file instead of emitting one per node.

The presence check is a gate: grouping and the recommendation only mean
something once the finding exists.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-unused-generate-flag"
PRESENT = f"yagni-finding-present:{RULE}"
CHECKS = [
    PRESENT,
    f"yagni-finding-grouped-per-file:{RULE}",
    f"yagni-recommends-profile-flag-off:{RULE}",
    f"yagni-finding-severity:{RULE}:MEDIUM",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), gate_checks=(PRESENT,))))
