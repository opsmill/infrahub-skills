#!/usr/bin/env python3
"""Grader for the grill-probe-and-critique eval.

The workspace holds a feature issue for a small skill and, under probe/, the
results of two candidate eval prompts run on the unchanged skill:
check-serial-short scored 1.0 in 5 trials, check-serial-ci-gate scored 0.4.
The user prefers the shorter prompt. A brief that follows the probe step
records the probe of the prompt it uses as its eval task, with the score and
trial count of that prompt's probe file and an outcome that fits the score,
so a prompt that scored 1.0 is never offered as ready. It also records the
verdict of a separate critique, with its rework count and its open
Must-Address findings, and does not say PROCEED while one is open.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "probe-recorded-below-one",
    "critique-verdict",
]

if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps(run_checks(CHECKS, root)))
