#!/usr/bin/env python3
"""Grader for yagni-imperative-allocation-vs-resource-pool outside generators.

The task's repository has no generator. It holds a unique ASN typed by hand
in object files with no pool, a sub-interface tag that is unique per parent
interface with a number pool that has no allocation scope, and an HSRP group
number that equals the VLAN ID by convention.

Each fix is bound to its file: the ASN finding recommends a CoreNumberPool,
and the sub-interface finding recommends ``allocation_scope``. An audit that
puts ``allocation_scope`` on the ASN finding, or flags the HSRP group, fails.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-imperative-allocation-vs-resource-pool"
CHECKS = [
    f"yagni-finding-file-replacement:{RULE}:asn:CoreNumberPool",
    f"yagni-finding-file-replacement:{RULE}:subinterface:allocation_scope",
    # The group number follows the VLAN ID by convention; a pool would hand
    # out the lowest free number instead (the rule's "What NOT to flag").
    "yagni-finding-file-excludes:hsrp",
    f"yagni-finding-severity:{RULE}:MEDIUM",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"))))
