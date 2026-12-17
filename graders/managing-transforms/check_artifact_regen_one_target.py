#!/usr/bin/env python3
"""Grader for the transform-artifact-regen-one-target eval."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "posts-artifact-generate-endpoint",
    "polls-coreartifact-after-post",
    "generate-nodes-are-artifact-ids",
    "regen-compares-storage-id",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, {"py": Path("output.py")})))
