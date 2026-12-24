#!/usr/bin/env python3
"""Grader for the managing-sync-configs-rekey-review-fix eval: a review asks to key
a sync on the source's stable ID, and the answer changes the human-friendly ID
with it, to a mandatory and unique attribute."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "rekey-identifiers-match-hfid",
    "rekey-stable-key-required",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path())))
