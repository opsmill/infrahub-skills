#!/usr/bin/env python3
"""Grader for yagni-unused-generate-flag when a node inherits a used Profile.

The generic ``DcimEndpoint`` has Profile instances that objects of the node
``DcimDevice`` are assigned to. ``DcimDevice`` has no Profile of its own, but
its flag is linked to the flag of its generic, so the audit must not
recommend ``generate_profile: false`` for either kind. The node ``DcimRack``
generates a Profile kind that nothing uses, so an empty answer fails.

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
KEPT = f"yagni-profile-flag-off-not-for:{RULE}:DcimDevice|DcimEndpoint"
CHECKS = (
    TARGET,
    KEPT,
    f"yagni-recommends-profile-flag-off:{RULE}",
    f"yagni-profile-instance-check:{RULE}",
)

if __name__ == "__main__":
    print(json.dumps(run_checks(list(CHECKS), Path("output.json"), gate_checks=(TARGET, KEPT))))
