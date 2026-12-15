#!/usr/bin/env python3
"""Grader for the extension-restricted-namespace eval task.

Verifies that a link to a built-in kind (here CoreAccount) is declared on a
node in the user's own namespace, with the built-in kind as the peer, rather
than through an `extensions` entry on the built-in kind, which Infrahub 1.12.4
and later reject with "Restricted namespace 'Core' used on extension of
'CoreAccount'".
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import run_checks  # noqa: E402

CHECKS = [
    "schema-version",
    "builtin-link-on-own-node",
    "file-key-order",
]

if __name__ == "__main__":
    output_path = Path("output.yml")
    result = run_checks(CHECKS, output_path)
    print(json.dumps(result))
