#!/usr/bin/env python3
"""Grader for the generator-batch-lookups eval task.

Reads ``output.py`` from CWD and runs its generator in Bubblewrap against a
stub client (see ``batch_lookup_runner.py``). Each claim of
``patterns-hydration.md`` § "Lookups outside the response" is its own check,
so a trial records which claims it met. Every claim is a gate: one failed
claim sets the score to 0, because with nine checks the share of checks
passed would clear the 0.8 threshold with a claim broken.

Prints skillgrade JSON to stdout.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import BATCH_LOOKUP_CHECKS, run_checks  # noqa: E402

CHECKS = list(BATCH_LOOKUP_CHECKS)

if __name__ == "__main__":
    result = run_checks(CHECKS, Path("output.py"))
    if not all(check["passed"] for check in result["checks"]):
        result["score"] = 0.0
    print(json.dumps(result))
