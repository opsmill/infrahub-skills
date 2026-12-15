#!/usr/bin/env python3
"""Grader for the audit-extraction-target-generic-implementers eval.

Two port kinds inherit one shared generic and repeat the same five extra
attributes between themselves. The shared generic has a third implementer,
a virtual interface kind, that carries none of those attributes. Hoisting the
five attributes onto the shared generic would add them to the virtual
interface too, so the extraction onto that generic is blocked, and the finding
has to say so with the `blocked-target-generic-has-other-implementers`
verdict rather than `clear`. The replacement has to put exactly the five
attributes on a new generic that only the two port kinds inherit.

No relationship is in play, so no other blocker applies and the verdict is
pinned to the one token.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

RULE = "yagni-duplicate-shape-not-extracted-to-generic"
BLOCKED = "blocked-target-generic-has-other-implementers"

ATTRIBUTES = "stp_enabled,stp_portfast,stp_bpdu_guard,storm_control_broadcast,storm_control_multicast"
PORT_KINDS = "DcimPhysicalPort,DcimPortChannel"
EXISTING_KINDS = f"DcimInterface,DcimVirtualInterface,{PORT_KINDS}"
REPLACEMENT = f"audit-extraction-replacement:{RULE}:{ATTRIBUTES}:{PORT_KINDS}:{EXISTING_KINDS}"

CHECKS = [
    f"yagni-finding-present:{RULE}",
    f"audit-extraction-feasibility:{RULE}:{BLOCKED}",
    REPLACEMENT,
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:2",
    "yagni-no-above-medium",
]

# The verdict and the replacement must both be correct. Either failure alone
# would otherwise score above the passing threshold.
GATE_CHECKS = (
    f"audit-extraction-feasibility:{RULE}:{BLOCKED}",
    REPLACEMENT,
)

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), GATE_CHECKS)))
