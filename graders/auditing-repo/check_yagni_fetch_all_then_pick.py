#!/usr/bin/env python3
"""Grader for the yagni-fetch-all-then-pick eval (#316).

The ingress and egress generators pick the most specific zone policy for a zone
pair with wildcard fallbacks. `queries/ingress.gql` returns every policy's
nested rules although `generators/ingress.py` ranks on the zone keys alone
and reads the rules of the winner only. `queries/egress.gql` returns the
keys only, and `generators/egress.py` loads the winner's rules in the
follow-up request it already makes. The audit has to raise one query-shape
finding on the ingress pair, citing both the query and the Python
selection, and none on egress, the fixed tiers or the full catalog merge.

`yagni-finding-file-excludes:egress` matches both egress files; no ingress
path contains that substring.

What the checks cannot read is the meaning of the finding's prose: the
cited field, the keys-first remedy, the reuse of the existing request and
the rerun caveat. The task's `expectations` carry those for review.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

RULE = "yagni-generator-query-shape-too-broad"
SITES = "queries/ingress.gql,generators/ingress.py"

COUNT = f"yagni-finding-count:{RULE}:1"
FILE = f"yagni-finding-file:{RULE}:ingress"
SITES_CHECK = f"audit-sites-complete:{RULE}:{SITES}"
TIERS_CLEAN = "yagni-finding-file-excludes:tiers"
CATALOG_CLEAN = "yagni-finding-file-excludes:catalog"
CAP = "yagni-no-above-medium"
EGRESS_CLEAN = "yagni-finding-file-excludes:egress"

VERIFIED = f"audit-verified-against:{RULE}"

CHECKS = [
    COUNT,
    f"yagni-finding-severity:{RULE}:LOW",
    f"yagni-finding-ladder-step:{RULE}:4",
    FILE,
    SITES_CHECK,
    EGRESS_CLEAN,
    TIERS_CLEAN,
    CATALOG_CLEAN,
    CAP,
    VERIFIED,
]

# With ten checks, missing both severity checks still scores 0.8.
# Gate the cap as well as the required evidence and exempt files.
GATE_CHECKS = (
    COUNT,
    FILE,
    SITES_CHECK,
    EGRESS_CLEAN,
    TIERS_CLEAN,
    CATALOG_CLEAN,
    CAP,
    VERIFIED,
)

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), GATE_CHECKS)))
