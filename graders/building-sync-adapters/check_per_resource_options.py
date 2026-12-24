#!/usr/bin/env python3
"""Grader for the building-sync-adapters-per-resource-options eval: the adapter reads
per-resource options from settings.resources keyed by schema mapping names, and
refuses unknown keys, top-level per-resource options and "*" in a list option."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "settings-resources-validated",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path())))
