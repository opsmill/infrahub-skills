#!/usr/bin/env python3
"""Grader for the transform-query-holds-all-inputs eval."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "transform-reads-no-client-data",
    "query-selects-connected-device",
    "transform-uses-own-query",
]

if __name__ == "__main__":
    print(
        json.dumps(
            run_checks(CHECKS, {"py": Path("output.py"), "gql": Path("output.gql")})
        )
    )
