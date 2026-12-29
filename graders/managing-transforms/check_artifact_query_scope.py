#!/usr/bin/env python3
"""Grader for the transform-artifact-query-scope eval.

Backs ``skills/infrahub-managing-transforms/rules/queries-scope-to-artifact-target.md``:
an artifact's stored query reads only what the rendered target uses, so a
change to a shared collection does not select every target. The query and
template are run offline against a fixture graph; the plan is read for live
renders with opposite expectations and a VLAN-only Proposed Change.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "artifact-query-scope",
    "artifact-template-scoped-render",
    "artifact-scope-render-plan",
    "artifact-scope-proposed-change-plan",
]

if __name__ == "__main__":
    print(
        json.dumps(
            run_checks(
                CHECKS,
                {"gql": Path("output.gql"), "j2": Path("output.j2"), "md": Path("output.md"), "yml": Path("output.yml")},
            )
        )
    )
