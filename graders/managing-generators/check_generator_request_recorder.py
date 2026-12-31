#!/usr/bin/env python3
"""Grade recorder setup in the Generator measurement script."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = ["generator-request-recorder-before-construction"]


if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.py"))))
