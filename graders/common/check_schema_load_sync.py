#!/usr/bin/env python3
"""Grader for the common-schema-load-waits-for-sync eval.

Covers the constraint that a script polls each repository's `sync_status`
until it is `in-sync` before `infrahubctl schema load`, and again before the
`infrahubctl object load` that uses the new schema, with bounded error-import
recovery and the
invented-command baseline so the task also catches a regression there.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "schema-load-waits-for-sync",
    "schema-load-recovery",
    "schema-load-safe-wait",
    "cli-commands-exist",
]

if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output.md")
    print(json.dumps(run_checks(CHECKS, out)))
