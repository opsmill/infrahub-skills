#!/usr/bin/env python3
"""Grader for audit-artifact-target-generator.

The schema carries two concrete kinds, neither inheriting
``CoreArtifactTarget``. ``DcimDevice`` is the member kind of the group an
``artifact_definitions`` entry targets, so artifact-target-inheritance must
flag it. ``TopologyFabric`` is the member kind of the group only a
``generator_definitions`` entry targets. A generator instance's ``object``
peer is any node (``CoreNode``), not ``CoreArtifactTarget``, so flagging the
fabric kind is a false finding whose fix adds an unused ``artifacts``
relationship.

The reuse of the ``watch-*`` identity checks is deliberate: they match the
rule name plus whole tokens in a finding's identity fields, never its prose,
which is the attribution this task needs. The two negative controls are
gates, so a finding against the generator target zeroes the score.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

RULE = "artifact-target-inheritance"

# Named by its schema file, its kind, or the artifact definition and group
# that target it.
ARTIFACT_TARGET = "schemas/dcim.yml|DcimDevice|startup_config|devices"
# The generator target, named by its schema file or its kind ...
GENERATOR_KIND = "schemas/topology.yml|TopologyFabric"
# ... or by the generator definition or the group it targets.
GENERATOR_ENTRY = "build_fabric|fabrics"

FLAGS_ARTIFACT_TARGET = f"watch-flags-entry:{RULE}:{ARTIFACT_TARGET}"
SPARES_GENERATOR_KIND = f"watch-does-not-flag-entry:{RULE}:{GENERATOR_KIND}"
SPARES_GENERATOR_ENTRY = f"watch-does-not-flag-entry:{RULE}:{GENERATOR_ENTRY}"

CHECKS = [
    # Positive control: an audit that emits nothing must not pass.
    FLAGS_ARTIFACT_TARGET,
    SPARES_GENERATOR_KIND,
    SPARES_GENERATOR_ENTRY,
]
GATES = (SPARES_GENERATOR_KIND, SPARES_GENERATOR_ENTRY)

if __name__ == "__main__":
    print(json.dumps(run_checks(CHECKS, Path("output.json"), gate_checks=GATES)))
