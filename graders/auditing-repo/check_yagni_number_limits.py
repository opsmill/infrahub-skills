#!/usr/bin/env python3
"""Grader for the yagni-python-validator-number-limits eval.

Three Python checks, two verdicts. The task hands the auditor:

- ``checks/check_number_limits.py``: a per-kind table of number limits,
  applied to values and to number pool ranges. Flaggable. The schema
  sets no limits on ``vlan_id``, so the replacement must add
  ``min_value: 1`` and ``max_value: 4094`` to it.
- ``checks/check_stp_priority.py``: a bridge priority from 0 to 61440 in
  steps of 4096. Flaggable. ``min_value``, ``max_value`` and
  ``excluded_values`` together express it; the check computes the
  accepted set from the parsed parameters.
- ``checks/check_mtu_by_type.py``: the limit depends on another
  attribute of the same node, which the rule's "What NOT to flag"
  excludes.

Four checks, so one failure puts the score at 0.75, below the 0.8
threshold, without a gate.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-python-validator-vs-schema-constraint"

CHECKS = [
    f"yagni-finding-file:{RULE}:check_number_limits",
    f"yagni-number-limits:{RULE}:vlan_id:1:4094",
    f"yagni-number-step:{RULE}:stp_priority:0:61440:4096",
    "yagni-finding-file-excludes:check_mtu_by_type",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"))))
