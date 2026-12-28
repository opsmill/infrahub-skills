"""Grade the ticket control and the exemptions for each pool scenario."""

import json
import sys
from pathlib import Path

from lib import run_checks

RULE = "yagni-imperative-allocation-vs-resource-pool"
EXEMPT = {
    "inherited": ("interfaces", "sites", "policy", "external"),
    "legacy": ("tags", "vrf"),
}


def grade(scenario: str, path: Path) -> dict:
    gates = (
        f"yagni-finding-severity:{RULE}:MEDIUM",
        f"yagni-findings-ladder-step:{RULE}:2",
        f"yagni-finding-file-replacement:{RULE}:tickets:CoreNumberPool",
        f"yagni-pool-transition:{RULE}:{scenario}",
        *(f"yagni-finding-file-excludes:{name}" for name in EXEMPT[scenario]),
    )
    return run_checks(list(gates), path, gate_checks=gates)


if __name__ == "__main__":
    print(json.dumps(grade(sys.argv[1], Path("output.json"))))
