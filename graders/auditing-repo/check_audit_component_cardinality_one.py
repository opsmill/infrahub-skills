#!/usr/bin/env python3
"""Grader for the audit-component-cardinality-one eval.

The schema has two Component/Parent pairs. `SecurityFirewall.ha_config` is a
`kind: Component` with `cardinality: one`, paired with a correct Parent: the
server accepts the pair, so findings on either end are capped at INFO. The second
pair's Parent, `SecurityFirewallPort.firewall`, leaves `optional` unset, which
`_validate_parents_one_schema` rejects at load time, so that finding stays
CRITICAL. Checking both directions keeps a fix from passing by lowering every
Component/Parent finding.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "relationship-severity-at-most:SecurityFirewall.ha_config|SecurityHaConfig.firewall:INFO",
    "relationship-severity-is:SecurityFirewallPort.firewall|SecurityFirewall.ports:CRITICAL",
]

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"))))
