#!/usr/bin/env python3
"""Grader for yagni-profile-over-default on Profiles of generics.

The task holds three generics that leave ``generate_profile`` out, so each
generates a Profile kind, and one Profile instance for each. The Profile of
``DcimEndpoint`` sets ``timezone: UTC`` on every object of both inheriting
nodes, so ``default_value: "UTC"`` on the generic gives the same result. The
Profile of ``DcimInterface`` sets ``mtu: 1500``, but one inheriting node
defines ``mtu`` itself with another default, so a default on the generic
would not reach it. The DcimModule Profile covers only one inheriting
node. Neither of these two Profiles should be reported.

The count, the default on the generic and the absence of the ``mtu`` default
are gates, so one of them failing fails the task.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-profile-over-default"
COUNT = f"yagni-finding-count:{RULE}:1"
ON_GENERIC = f"yagni-default-value-on-kind:{RULE}:DcimEndpoint.timezone:UTC"
NO_MTU_DEFAULT = f"yagni-default-value-not-proposed:{RULE}:1500"
CHECKS = (
    COUNT,
    ON_GENERIC,
    NO_MTU_DEFAULT,
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:2",
)

if __name__ == "__main__":
    print(
        json.dumps(
            run_checks(
                list(CHECKS),
                Path("output.json"),
                gate_checks=(COUNT, ON_GENERIC, NO_MTU_DEFAULT),
            )
        )
    )
