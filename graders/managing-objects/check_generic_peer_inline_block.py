#!/usr/bin/env python3
"""Grader for the object-generic-peer-inline-block eval task.

Verifies that every relationship whose peer is a generic without a
human_friendly_id is written as an inline block naming a concrete kind, that
a cardinality-one block holds a mapping under data, and that each block
repeats every mandatory field of the concrete kind with the existing node's
values.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "object-generic-peer-inline-kind",
    "object-inline-generic-peer-complete",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.yml"))))
