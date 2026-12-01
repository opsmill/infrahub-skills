#!/usr/bin/env python3
"""Grader for the diagnosing-performance-slow-query eval (rules/follow-check-order.md and rules/report-evidence-per-finding.md)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS: list[str | tuple[str, dict]] = [
    "trace-of-slow-operation",
    "slow-component",
    "evidence-per-finding",
]

if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output.md")
    print(json.dumps(run_checks(CHECKS, out)))
