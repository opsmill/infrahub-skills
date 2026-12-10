#!/usr/bin/env python3
"""Grader for the generator-event-trigger eval.

The answer is an ``output.md`` holding each file the model writes in its own
```yaml fence. Both checks read every fence. The first asserts that an event
rule runs the ``site_peers`` Generator through a ``CoreGeneratorAction``. The
second asserts that a new site is added to the target group ``new_sites`` by
its own event rule, because a Generator action fails for a node outside the
target group. The third asserts that the answer does not turn
``execute_in_proposed_change`` or ``execute_after_merge`` back on: the task
keeps both off, and a Generator action does not read them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "generator-runs-on-event",
    "event-site-joins-target-group",
    "event-generator-flags-stay-off",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.md"))))
