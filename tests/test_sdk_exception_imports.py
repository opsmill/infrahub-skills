"""Check SDK exception imports in the examples a reader can copy."""

import ast
import re
from pathlib import Path

from infrahub_sdk import exceptions
from markdown_it import MarkdownIt

SKILLS = Path(__file__).resolve().parents[1] / "skills"


def test_sdk_exception_imports_in_skill_examples() -> None:
    markdown = MarkdownIt()
    imports = []
    for path in sorted(SKILLS.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        if "infrahub_sdk" not in text:
            continue
        for block in markdown.parse(text):
            if block.type not in {"fence", "code_block"}:
                continue
            # Other blocks can contain shell commands or incomplete Python.
            if not re.search(r"from\s+infrahub_sdk\s*\.\s*exceptions\s+import\b", block.content):
                continue
            for node in ast.walk(ast.parse(block.content, filename=str(path))):
                if isinstance(node, ast.ImportFrom) and node.module == "infrahub_sdk.exceptions":
                    line = block.map[0] + node.lineno + (block.type == "fence")
                    for alias in node.names:
                        imports.append((path.relative_to(SKILLS), line, alias.name))

    assert imports, "No SDK exception imports found in skill code blocks"
    missing = [f"{path}:{line}: {name}" for path, line, name in imports if not hasattr(exceptions, name)]
    assert not missing, f"Missing from infrahub_sdk.exceptions: {missing}"
