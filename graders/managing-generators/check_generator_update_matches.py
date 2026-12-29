#!/usr/bin/env python3
"""Grader for the generator-update-matches eval.

Reads ``output.md`` in the working directory and runs the ``generator-update-matches`` check from
``lib.py``, which documents what it parses and what it accepts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = ["generator-update-matches"]


if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.md"))))
