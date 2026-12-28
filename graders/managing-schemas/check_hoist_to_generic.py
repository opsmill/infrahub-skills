#!/usr/bin/env python3
"""Grader for the hoist-attributes-to-generic eval.

The task produces the refactored schema (`output.yml`) and a script to run
against production right after the load (`output.py`). The load-bearing
assertion is that the script reads the `inherited` property of the moved
attributes on the node schemas the instance returns: on an instance that
already holds the nodes, the attributes stay node-local, and a check of
`inherit_from` or of the values passes on that outcome. The comment check
asks for the chosen approach and its expected inheritance outcome.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

CHECKS = [
    "schema-version",
    "hoist-inherited-flag-checked",
    "hoist-local-copy-noted",
]


def _read(name: str) -> str:
    try:
        return Path(name).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return ""


if __name__ == "__main__":
    sources = {"py": _read("output.py")}
    print(json.dumps(run_checks(CHECKS, Path("output.yml"), sources=sources)))
