"""Check the offline schema include list alongside the priority chain."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

GRADER = Path(__file__).resolve().parents[2] / "graders/importing-data/check_introspect_first.py"


@pytest.mark.parametrize(
    ("patterns", "score"),
    [
        ("schemas/*.yml\nschemas/*.yaml", 1.0),
        ("./schemas/*.yaml\n\n./schemas/*.yml", 1.0),
        ("schemas/*.yml", 0.5),
        ("schemas/*.yml\nobjects/*.yaml", 0.5),
        ("schemas/*.yml\nschemas/*.yaml\nschemas/*.json", 0.5),
        ("", 0.5),
        (None, 0.5),
    ],
)
def test_local_schema_globs(tmp_path: Path, patterns: str | None, score: float) -> None:
    (tmp_path / "answer.md").write_text("MCP → infrahubctl schema export → /api/schema REST → local schemas/\n")
    if patterns is not None:
        (tmp_path / "schema-globs.txt").write_text(patterns + "\n")
    result = json.loads(subprocess.check_output([sys.executable, str(GRADER), str(tmp_path)]))
    assert result["score"] == score, result["details"]
    order, globs = result["checks"]
    assert order["passed"]
    assert globs["passed"] == (score == 1.0)
    if score < 1:
        expected = "missing schema-globs.txt" if patterns is None else "expected schemas/*.yml and schemas/*.yaml"
        assert globs["message"].startswith(expected)
