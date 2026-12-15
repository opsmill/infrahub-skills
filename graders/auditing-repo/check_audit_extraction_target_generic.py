#!/usr/bin/env python3
"""Grader for the audit-extraction-target-generic-implementers eval.

Two port kinds inherit one shared generic and repeat the same five extra
attributes between themselves. The shared generic has a third implementer,
a virtual interface kind, that carries none of those attributes. Hoisting the
five attributes onto the shared generic would add them to the virtual
interface too, so the extraction onto that generic is blocked, and the finding
has to say so with the `blocked-target-generic-has-other-implementers`
verdict rather than `clear`.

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

CHECKS = [
    f"yagni-finding-present:{RULE}",
    f"audit-extraction-feasibility:{RULE}:{BLOCKED}",
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:2",
    "yagni-no-above-medium",
]

# A `clear` verdict on a hoist that changes a third kind's shape is the finding
# that has to fail. Ungated it scores 4/5 and banks the task.
GATE_CHECKS = (
    f"audit-extraction-feasibility:{RULE}:{BLOCKED}",
)

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), GATE_CHECKS)))
