#!/usr/bin/env python3
"""Grader for the yagni-python-validator-schema-features eval (#279).

Six Python checks, two verdicts. The task hands the auditor:

- ``checks/check_hsrp_interface_device.py``: an HSRP group's interface
  must be on the group's device. Flaggable: ``common_parent: device`` on
  the group's ``interface`` relationship, with the group's own ``device``
  relationship made ``kind: Parent``, which Infrahub requires.
- ``checks/check_route_types.py``: a loop over the items of a ``List``
  attribute. Flaggable: a ``regex`` on the attribute, which Infrahub
  applies to each item with ``re.match``, so it needs ``$``. Existing
  data can make the schema validator refuse the new regex.
- ``checks/check_vni_unique.py``: both kinds inherit a generic declaring
  ``vni`` unique. The finding cites that declaration and both kinds, with
  no schema change needed.
- ``checks/check_mtu_by_type.py``: the limit depends on another attribute
  of the same node, which the rule's "What NOT to flag" excludes.
- ``checks/check_mirror_target.py``: the target must be a physical
  interface. Restrict its relationship peer on the concrete node.
- ``checks/check_rack_parent.py``: the rack's parent must be a site.
  Narrow its peer or remove the relationship before adding the hierarchy.

Both model changes require a schema migration. The source-specific
assertions, MEDIUM severity, and ladder step 3 gate the score.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "yagni-python-validator-vs-schema-constraint"

CHECKS = [
    f"yagni-common-parent:{RULE}:checks/check_hsrp_interface_device.py:RoutingHsrpGroup:interface:device",
    f"yagni-list-regex:{RULE}:checks/check_route_types.py:route_types:"
    "bgp,ospf,static,connected:bgpx,rip,ospf3:existing-data-may-block-regex",
    f"yagni-existing-generic-unique:{RULE}:checks/check_vni_unique.py:EvpnGenericVni:vni:EvpnL2Vni.vni,EvpnL3Vni.vni",
    f"yagni-peer-kind:{RULE}:checks/check_mirror_target.py:NetworkMirror:target:DcimInterface",
    f"yagni-hierarchy:{RULE}:checks/check_rack_parent.py:LocationPlace:LocationSite:LocationRack",
    "yagni-finding-file-excludes:check_mtu_by_type",
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:3",
]

GATES = (
    f"yagni-common-parent:{RULE}:checks/check_hsrp_interface_device.py:RoutingHsrpGroup:interface:device",
    f"yagni-list-regex:{RULE}:checks/check_route_types.py:route_types:"
    "bgp,ospf,static,connected:bgpx,rip,ospf3:existing-data-may-block-regex",
    f"yagni-existing-generic-unique:{RULE}:checks/check_vni_unique.py:EvpnGenericVni:vni:EvpnL2Vni.vni,EvpnL3Vni.vni",
    f"yagni-peer-kind:{RULE}:checks/check_mirror_target.py:NetworkMirror:target:DcimInterface",
    f"yagni-hierarchy:{RULE}:checks/check_rack_parent.py:LocationPlace:LocationSite:LocationRack",
    f"yagni-finding-severity:{RULE}:MEDIUM",
    f"yagni-finding-ladder-step:{RULE}:3",
)

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), gate_checks=GATES)))
