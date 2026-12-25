#!/usr/bin/env python3
"""Grader for the yagni-artifact-query-shape eval.

Backs ``skills/infrahub-auditing-repo/rules/yagni-artifact-query-shape-too-broad.md``.
The parameterized ``check_yagni_rule.py`` cannot express the attribution to
one of three similar definitions or the evidence the finding must bind, so
this task keeps its own script.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-artifact-query-shape-too-broad"

CHECKS = [
    f"yagni-artifact-query-target:{RULE}",
    f"yagni-finding-severity:{RULE}:LOW",
    f"yagni-finding-ladder-step:{RULE}:4",
    f"yagni-artifact-query-evidence:{RULE}",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"))))
