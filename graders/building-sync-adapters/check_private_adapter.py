#!/usr/bin/env python3
"""Grader for the building-sync-adapters-private-adapter eval: a private adapter in
the customer's repository has a CI job that runs its tests with infrahub-sync
installed on changes to the config and generated models, resolves its Infrahub
branch in infrahub-sync's order, and has a doc whose settings table matches the code."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "private-ci-covers-config-and-models",
    "private-branch-order",
    "private-doc-settings-match",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path())))
