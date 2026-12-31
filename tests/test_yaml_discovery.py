"""Guard user-file discovery separately from generated or bundled filenames."""

import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[1] / "skills"
IMPORTING = SKILLS / "infrahub-importing-data"
NETBOX = SKILLS / "infrahub-converting-netbox-device-types"


@pytest.mark.parametrize("skill", [IMPORTING, NETBOX], ids=lambda p: p.name)
def test_schema_fallback_globs(skill: Path) -> None:
    seen = set()
    for path in skill.rglob("*.md"):
        for block in re.split(r"\n\s*\n|(?=^\s*(?:[-|]|\d+\.) )", path.read_text(), flags=re.MULTILINE):
            suffixes = re.findall(r"schemas/\*(\.ya?ml)\b", block)
            if suffixes:
                seen.add(path)
                assert set(suffixes) == {".yml", ".yaml"}, (path, block)
    if skill == IMPORTING:
        assert {IMPORTING / "SKILL.md", IMPORTING / "rules/workflow-introspect-first.md"} <= seen


@pytest.mark.parametrize(
    ("skill", "subject"),
    [(IMPORTING, "schema files"), (IMPORTING, "object files"), (NETBOX, "schema files"), (NETBOX, "mapping profiles")],
)
def test_project_context_extensions(skill: Path, subject: str) -> None:
    text = (skill / "SKILL.md").read_text()
    context = text.split("## Project Context\n", 1)[1].split("\n## ", 1)[0]
    bullets = re.findall(r"^- .*(?:\n  .*)*$", context, re.MULTILINE)
    matches = [bullet for bullet in bullets if re.search(rf"\b{subject}\b", bullet.partition(":")[0])]
    assert matches, subject
    for bullet in matches:
        assert set(re.findall(r"`(\.ya?ml)`", bullet)) == {".yml", ".yaml"}, bullet
