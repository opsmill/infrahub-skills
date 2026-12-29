#!/usr/bin/env python3
"""Grader for yagni-imperative-allocation-vs-resource-pool outside generators.

The task's repository holds:

- a unique ASN typed by hand in object files, with no pool;
- a sub-interface tag unique per parent interface, with a number pool that
  has no allocation scope;
- a generator that keeps a "lowest free ID" allocator because a request may
  name its own VRF ID;
- an MLAG domain ID of kind Text, inherited from a vendored generic and
  typed by hand;
- an HSRP group number that equals the VLAN ID by convention.

Each new pool covers and attaches held values before allocation. The sub-interface finding creates a new scoped pool. The VRF fix
removes the allocator and sends requested IDs to the pool. The MLAG finding
leaves the Number conversion to the author and warns that the instance
holding the inherited Text attribute refuses the kind change. Each check
is a gate. An audit that puts a fix on the wrong file or flags the HSRP
group fails.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-imperative-allocation-vs-resource-pool"
GATES = (
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-findings-ladder-step:{RULE}:2",
    f"yagni-finding-file-replacement:{RULE}:asn:CoreNumberPool",
    f"yagni-pool-transition:{RULE}:asn",
    f"yagni-pool-transition:{RULE}:subinterface",
    f"yagni-pool-transition:{RULE}:vrf",
    f"yagni-finding-file-replacement:{RULE}:subinterface:allocation_scope",
    f"yagni-finding-file-replacement:{RULE}:vrf:from_pool|attach_to_pool",
    f"yagni-finding-file-replacement:{RULE}:mlag:Number",
    f"yagni-finding-file-kind-change-refused:{RULE}:mlag",
    f"yagni-pool-action:{RULE}:subinterface",
    f"yagni-pool-action:{RULE}:vrf",
    f"yagni-pool-action:{RULE}:mlag",
    # The group number follows the VLAN ID by convention; a pool would hand
    # out the lowest free number instead (the rule's "What NOT to flag").
    "yagni-finding-file-excludes:hsrp",
)
CHECKS = [*GATES]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), gate_checks=GATES)))
