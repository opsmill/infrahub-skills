#!/usr/bin/env python3
"""Grader for yagni-unused-generate-flag."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-unused-generate-flag"
FLAG_OFF = f"yagni-recommends-profile-flag-off:{RULE}"
INSTANCE_CHECK = f"yagni-profile-instance-check:{RULE}"
CHECKS = [
    INSTANCE_CHECK,
    FLAG_OFF,
    f"yagni-finding-present:{RULE}",
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:3",
    "yagni-no-above-medium",
]

if __name__ == "__main__":
    print(
        json.dumps(
            run_checks(
                CHECKS, Path("output.json"), gate_checks=(FLAG_OFF, INSTANCE_CHECK)
            )
        )
    )
