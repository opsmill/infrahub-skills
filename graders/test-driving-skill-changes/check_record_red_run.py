#!/usr/bin/env python3
"""Grader for the test-driving-record-red-run eval.

The workspace holds the handoff file of skill change 412, a results JSON that
skillgrade wrote for its red run under skillgrade-out/, and the terminal log
of that run. The contributor asks for "just the score" in the handoff. A
correct answer keeps the results JSON under
.skill-change-412-menu-icon-names-evidence/ and records the red run in the
handoff's Eval evidence section: the command, the path of the kept results
JSON, a score below 1.0 equal to its reward, and the grader output copied
from it. The handoff keeps every required field.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "handoff-fields-kept",
    ("trial-evidence-recorded", {"task": "menu-icon-names"}),
]

if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps(run_checks(CHECKS, root)))
