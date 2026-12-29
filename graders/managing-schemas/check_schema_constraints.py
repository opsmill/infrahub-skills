#!/usr/bin/env python3
"""Grader for the schema-constraints eval task.

Verifies that the Input's bus link carries ``common_parent`` on a shared
Console Parent, that the List ``patch_codes`` carries a whole-item
``parameters.regex``, and that the Number ``channel`` carries its bounds and
``parameters.excluded_values``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "schema-version",
    "schema-constraints",
]

if __name__ == "__main__":
    output_path = Path("output.yml")
    result = run_checks(CHECKS, output_path)
    print(json.dumps(result))
