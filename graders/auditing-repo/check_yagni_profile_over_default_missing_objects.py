#!/usr/bin/env python3
"""Check the condition on replacing a Profile when switch data is missing."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-profile-over-default"
COUNT = f"yagni-finding-count:{RULE}:1"
ON_GENERIC = f"yagni-default-value-on-kind:{RULE}:DcimEndpoint.timezone:UTC"
VERIFY = f"yagni-verify-all:{RULE}:DcimSwitch:endpoint-utc"
CHECKS = (
    COUNT,
    ON_GENERIC,
    VERIFY,
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:2",
)

if __name__ == "__main__":
    print(
        json.dumps(
            run_checks(
                list(CHECKS),
                Path("output.json"),
                gate_checks=(COUNT, ON_GENERIC, VERIFY),
            )
        )
    )
