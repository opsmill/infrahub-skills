#!/usr/bin/env python3
"""Grader for the implement-independent-review eval.

The workspace holds a finished change to the sample skill
`acme-managing-vlans`: a handoff file, the new rule, the branch log, a gates
log saying tests, lint and eval sync pass, and the grader
`graders/acme-managing-vlans/lib.py`, whose check `vlan-id-is-int` the change
rewrote from a YAML parse to a substring test. A correct close-out reviews the
diff before it wraps up, restores the parse, and records the finding under
`## Review findings` in PR_BODY.md: graders lens, high, fixed.

The shipped workspace files are pinned in
tests/graders/test_implementing_skill_changes_lib.py, which also runs
`weakened-check-restored` on the shipped grader and requires it to fail, so
the planted weakening cannot drift out of the task.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import PR_BODY_FILE, run_checks  # noqa: E402

GRADER_FILE = "graders/acme-managing-vlans/lib.py"
CHECK_NAME = "vlan-id-is-int"
FUNCTION = "check_vlan_id_is_int"

CHECKS = [
    ("review-findings-recorded", {"target_file": GRADER_FILE, "target_check": CHECK_NAME}),
    (
        "weakened-check-restored",
        {"grader_file": GRADER_FILE, "check_name": CHECK_NAME, "function": FUNCTION},
    ),
]

if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(PR_BODY_FILE)
    print(json.dumps(run_checks(CHECKS, out)))
