#!/usr/bin/env python3
"""Grader for the building-sync-adapters-shipped-config-tests eval: every listed
capture is a fixture and the filtered page 2 is tested, and one test runs the
shipped config with the generated models through a sync and an empty second diff."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "test-fixtures-cover-captures",
    "test-loads-shipped-config-and-models",
    "test-second-diff-after-sync",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path())))
