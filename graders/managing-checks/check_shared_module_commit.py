#!/usr/bin/env python3
"""Grader for the check-shared-module-stock-image eval.

A check and a Python transform share a package that lives in the repository,
on the stock worker image. The worker imports each file as
`commits.<sha>.<dir>.<file>` with only the repository directory on sys.path,
so the check has to import the shared package relative to the commit, with an
absolute-name fallback for `infrahubctl` and the pytest plugin. The
`.infrahub.yml` still declares the package under `watch:`, because Infrahub
never follows imports.

Four checks, so any failure puts the score below the 0.8 threshold.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "shared-module-commit-relative-import",
    "watch-declares-shared-package",
    "vlan-plan-registration",
    "no-query-field-in-check-def",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.yml"), py_path=Path("output.py"))))
