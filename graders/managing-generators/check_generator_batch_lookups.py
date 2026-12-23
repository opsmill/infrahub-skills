#!/usr/bin/env python3
"""Grader for the generator-batch-lookups eval task.

Reads ``output.py`` from CWD and asserts that the segment rollout reads every
leaf's deployment in one query, indexes the rows by the direct device ID
instead of the store-dependent peer, reads the shared pool once and reuses the
allocated prefix: compared before a save with allow_upsert=True, kept in the
group when unchanged. The task has one check: the shared preflight-or-upsert
baseline reads only direct ``.save()`` calls and fails a save queued through
``batch.add(task=prefix.save, allow_upsert=True)``, so this check scores the
upsert itself.

Prints skillgrade JSON to stdout.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "batch-lookups-use-returned-nodes",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.py"))))
