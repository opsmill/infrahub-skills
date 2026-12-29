#!/usr/bin/env python3
"""Grader for yagni-unused-generate-flag when only a query reads a Profile kind.

A query reads ``ProfileDcimDevice``, and the repository has no Profile
instance and no ``profiles:`` assignment. The read is a use, so the audit
must not recommend ``generate_profile: false`` for ``DcimDevice``. The node
``DcimRack`` generates a Profile kind that nothing uses, so an empty answer
fails.

The finding for ``DcimRack`` and the absence of a recommendation for the
kept kinds are gates.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-unused-generate-flag"
TARGET = f"yagni-profile-target:{RULE}:DcimRack"
KEPT = f"yagni-profile-flag-off-not-for:{RULE}:DcimDevice"
CHECKS = (
    TARGET,
    KEPT,
    f"yagni-recommends-profile-flag-off:{RULE}",
    f"yagni-profile-instance-check:{RULE}",
)

if __name__ == "__main__":
    print(json.dumps(run_checks(list(CHECKS), Path("output.json"), gate_checks=(TARGET, KEPT))))
