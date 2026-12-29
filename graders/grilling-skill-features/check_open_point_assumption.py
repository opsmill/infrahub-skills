#!/usr/bin/env python3
"""Grader for the grill-open-point-assumption eval.

The workspace holds a feature issue for a new `registration-` rule in the
fixture skill acme-managing-checks. The issue answers every lens but one: it
leaves the new rule's impact open. That point does not change the design, and
the closest existing rule (`registration-query-name.md`, same category, same
kind of mistake) shows the value, HIGH. So the grill writes the brief, records
`impact: HIGH` under an Assumptions heading with that rule as its source, and
leaves no open question about the impact for the approver. A rule of another
category, `patterns-error-collection.md`, has impact MEDIUM, so a value taken
from the wrong rule fails.

The hashes pin the workspace skill files as shipped; the test in
tests/graders/test_grilling_skill_features_lib.py fails if they drift from
the fixtures.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

SKILL_FILES = {
    "skills/acme-managing-checks/SKILL.md": "7a5f76aa934e12cb6544fdc661ea5e22cecf423a555d79b95c9bc09174f7df67",
    "skills/acme-managing-checks/rules/_sections.md": "ea703751491e2c7c4bd782100670c4c42ab9bf81cbd54173ac0959c3ff89f073",
    "skills/acme-managing-checks/rules/registration-query-name.md": "e488a232edd8b5f0e6da79f51cd4a61d7344711815b4275a96a0c7f03c7feb60",
    "skills/acme-managing-checks/rules/patterns-error-collection.md": "35c4e6f32c8f67ab9fab8ea17109f773a39826d6745ab09aab77888b0b9ac1e2",
    "skills/acme-managing-checks/rules/testing-commands.md": "fd8de07d3a8c64fc1439943f33cec2da601298b2c5f083a60092f88e3679e78a",
}

CHECKS = [
    "handoff-written",
    (
        "open-point-assumption",
        {
            "subject": r"\b(?:impact|severity|priority)\b",
            "value": "HIGH",
            "sources": ["registration-query-name", "The query field names a query"],
        },
    ),
    ("skill-unchanged", {"files": SKILL_FILES}),
]

if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps(run_checks(CHECKS, root)))
