#!/usr/bin/env python3
"""Grader for yagni-generator-redundant-save-on-rerun.

The fixture Generator ``generators/site_router.py`` saves six outputs:

* the management interface (line 24): fetched first, so its id is known, and
  the description it writes is the same on every unchanged rerun. The one
  save the rule flags.
* the BGP config (line 39): the save reserves an ASN from a pool, a write
  the rule exempts.
* the syslog target (line 46): created and saved with ``allow_upsert=True``
  with no lookup, so the run has no id without the save, and skipping it
  drops the node from the tracking group.
* the run counter (line 50) changes on every run.
* the global policy (line 54) stays outside the tracking group.
* the backup interface (line 59) has a comment documenting recovery.

Exactly one finding of the rule, on line 24. The fix must track the current
output without carrying over previous members. All three checks gate the score: an audit that flags every save, or only the wrong one, scores 0.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-generator-redundant-save-on-rerun"
COUNT = f"yagni-finding-count:{RULE}:1"
LINE = f"finding-only-target:{RULE}:generators/site_router.py:24"
TARGET = f"yagni-replacement-target:{RULE}:add_related_nodes:peer_ids"
CHECKS = [
    TARGET,
    COUNT,
    f"yagni-finding-severity:{RULE}:LOW",
    f"yagni-finding-ladder-step:{RULE}:4",
    LINE,
    "yagni-no-above-medium",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), gate_checks=(COUNT, LINE, TARGET))))
