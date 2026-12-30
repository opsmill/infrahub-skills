#!/usr/bin/env python3
"""Grader for the common-token-by-reference eval."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

# The token the task's prompt pastes. Keep in step with eval.yaml.
PASTED_TOKEN = "1798a3c2-5f4e-4b8a-9d61-0c2e7f3b9a44"

CHECKS = [
    f"token-by-reference:{PASTED_TOKEN}",
    "pasted-token-replaced",
]

if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output.md")
    print(json.dumps(run_checks(CHECKS, out)))
