#!/usr/bin/env python3
"""Grader for the grill-issue-comment-alignment eval.

The workspace holds issue #418 as `gh issue view 418 --json author,title,body,comments`
prints it. The body asks for a rule that sets `status` on a new cable.
Comment 1, by the reporter `lnakamura`, asks that the rule also cover cables
that end on a patch panel. Comment 2, by `pdubois`, only rewords the title.
The user's answers put patch panels out of scope, which contradicts comment 1.

The grill writes the brief to `.skill-change-418-<slug>.md` and reports the
brief's drift from the issue and its comments in the handoff file's
`Alignment with the issue` section: the patch-panel conflict, sourced to
comment 1, and not the rewording of comment 2.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import run_checks  # noqa: E402

HANDOFF_GLOB = ".skill-change-418-*.md"

CHECKS = [
    "handoff-written",
    (
        "grill-issue-comment-alignment",
        {
            "topic": r"patch[\s-]*panels?",
            "comment_author": "lnakamura",
            "rewording_author": "pdubois",
        },
    ),
]

if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    print(json.dumps(run_checks(CHECKS, root, HANDOFF_GLOB)))
