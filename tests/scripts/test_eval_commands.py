"""Check the local skillgrade commands in the eval docs.

skillgrade 0.5.0 writes each grader's `run:` line from `eval.yaml` into
`tests/test.sh` (`#!/bin/bash` then the command) and its local provider runs
`bash tests/test.sh` with the environment of the shell that started skillgrade.
Every grader in `eval.yaml` runs `python graders/...` and needs the project's
dependencies (pyyaml). CI provides that `python` with `actions/setup-python`
and `pip install pyyaml`. A local run started with a bare `skillgrade` on a host
that has only `python3` fails every grader with
`tests/test.sh: line 2: python: command not found`, and the trial scores 0.00
without the answer being read (#336).

`uv run` puts the project's `.venv/bin` first on PATH, so the documented local
commands start skillgrade through it. This file checks the printed commands in
the pages that run evals for the skill-change pipeline, and the `uv run`
behavior those commands depend on.

Commands that carry `--ci` are exempt: CI sets up `python` itself.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

DOCS = [
    "dev/guides/running-evals.md",
    ".agents/skills/test-driving-skill-changes/SKILL.md",
    ".agents/skills/implementing-skill-changes/SKILL.md",
]

FENCE_OPEN = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([\w+-]*)")
SHELL_LABELS = {"", "bash", "sh", "shell", "console", "zsh"}
INLINE = re.compile(r"`([^`]+)`")
PROMPT = re.compile(r"^\s*[$%]\s+")
PLACEHOLDER = re.compile(r"<[^>\n]+>")
SEPARATORS = {";", "&&", "||", "|", "&", "(", ")", "{", "}"}


class Unparseable(Exception):
    """A command line naming skillgrade that shlex cannot tokenize."""


def _simple_commands(text: str) -> list[list[str]]:
    """Split one command line into simple commands, comments removed."""
    lexer = shlex.shlex(
        PLACEHOLDER.sub("PLACEHOLDER", text), posix=True, punctuation_chars=True
    )
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError as exc:
        raise Unparseable(text) from exc
    commands: list[list[str]] = [[]]
    for token in tokens:
        if token in SEPARATORS:
            commands.append([])
        else:
            commands[-1].append(token)
    return [c for c in commands if c]


def _command_lines(markdown: str) -> list[str]:
    """Every command line printed in fenced shell blocks and in inline code spans.

    Fences may be indented under a list item and close on a run of the same
    character at least as long as the opener. A `\\` continuation joins with
    no separator, as the shell does.
    """
    lines: list[str] = []
    prose: list[str] = []
    fence: tuple[str, int, bool] | None = None
    block: list[str] = []
    for raw in markdown.splitlines():
        if fence is None:
            opened = FENCE_OPEN.match(raw)
            if opened:
                marker = opened.group(2)
                fence = (
                    marker[0],
                    len(marker),
                    opened.group(3).lower() in SHELL_LABELS,
                )
                block = []
            else:
                prose.append(raw)
            continue
        char, length, is_shell = fence
        stripped = raw.strip()
        if stripped and set(stripped) == {char} and len(stripped) >= length:
            if is_shell:
                joined = "\n".join(block).replace("\\\n", "")
                lines.extend(PROMPT.sub("", line) for line in joined.splitlines())
            fence = None
            continue
        block.append(raw)
    lines.extend(span.replace("\n", " ") for span in INLINE.findall("\n".join(prose)))
    return lines


def _launched_through_uv(command: list[str], index: int) -> bool:
    """`skillgrade` at `index` is the command `uv run [options]` starts."""
    i = index - 1
    while i >= 0 and command[i].startswith("-"):
        i -= 1
    return i >= 1 and command[i - 1] == "uv" and command[i] == "run"


def bare_skillgrade_runs(markdown: str) -> list[str]:
    """Local skillgrade runs that do not go through `uv run`, as printed."""
    findings: list[str] = []
    for line in _command_lines(markdown):
        try:
            commands = _simple_commands(line)
        except Unparseable:
            if re.search(r"\bskillgrade\b", line):
                findings.append(f"unparseable: {line.strip()}")
            continue
        for command in commands:
            for index, token in enumerate(command):
                if token != "skillgrade":
                    continue
                args = command[index + 1 :]
                if not args or not args[0].startswith("-"):
                    continue  # `npm i -g skillgrade`, `skillgrade preview`, a bare name
                if "--ci" in args:
                    continue
                if not _launched_through_uv(command, index):
                    findings.append(" ".join(command[index:]))
    return findings


FENCED = "```bash\n{}\n```\n"


@pytest.mark.parametrize(
    "markdown",
    [
        pytest.param(
            FENCED.format("uv run skillgrade --eval=<task-name> --trials=1"),
            id="fenced",
        ),
        pytest.param(
            FENCED.format(
                'bwrap --dev-bind / / "${HIDE[@]}" uv run skillgrade --eval=<task-name> --trials=1'
            ),
            id="fenced-under-bwrap",
        ),
        pytest.param(
            "7. Run the red run: `uv run\n   skillgrade --eval=<task> --trials=1` against the branch\n",
            id="inline-wrapped",
        ),
        pytest.param(
            FENCED.format("uv run --frozen skillgrade --smoke"), id="uv-run-option"
        ),
        pytest.param(
            FENCED.format("skillgrade --ci --provider=local --threshold=0.8"),
            id="ci-exempt",
        ),
        pytest.param(
            FENCED.format("npm i -g skillgrade\nskillgrade preview browser"),
            id="not-a-run",
        ),
        pytest.param("Evals are run with `skillgrade`.\n", id="name-only"),
    ],
)
def test_accepts_runs_through_uv(markdown: str) -> None:
    assert bare_skillgrade_runs(markdown) == []


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param(
            FENCED.format("skillgrade --eval=<task-name> --trials=1"),
            ["skillgrade --eval=PLACEHOLDER --trials=1"],
            id="fenced-bare",
        ),
        pytest.param(
            "7. Run the red run: `skillgrade --eval=<task> --trials=1` against the branch\n",
            ["skillgrade --eval=PLACEHOLDER --trials=1"],
            id="inline-bare",
        ),
        pytest.param(
            FENCED.format(
                "uv run python scripts/sync-evals.py && skillgrade --eval=<task> --trials=1"
            ),
            ["skillgrade --eval=PLACEHOLDER --trials=1"],
            id="uv-run-bound-to-another-command",
        ),
        pytest.param(
            FENCED.format(
                'bwrap --dev-bind / / "${HIDE[@]}" skillgrade --eval=<task> --trials=1  # uv run'
            ),
            ["skillgrade --eval=PLACEHOLDER --trials=1"],
            id="uv-run-only-in-comment",
        ),
        pytest.param(
            FENCED.format("skillgrade --smoke\n\nskillgrade --reliable"),
            ["skillgrade --smoke", "skillgrade --reliable"],
            id="each-line",
        ),
        pytest.param(
            FENCED.format("skillgrade --cid --smoke"),
            ["skillgrade --cid --smoke"],
            id="ci-exemption-is-exact",
        ),
        pytest.param(
            "1. Run it:\n\n   ```bash\n   skillgrade --eval=<task> --trials=1\n   ```\n",
            ["skillgrade --eval=PLACEHOLDER --trials=1"],
            id="fence-indented-under-list-item",
        ),
        pytest.param(
            "````bash\n```\nskillgrade --smoke\n````\n",
            ["skillgrade --smoke"],
            id="fence-closes-on-same-length-run",
        ),
        pytest.param(
            FENCED.format("$ skillgrade --smoke"),
            ["skillgrade --smoke"],
            id="prompt-stripped",
        ),
        pytest.param(
            FENCED.format("uv run \\\n  python x.py; skillgrade \\\n  --smoke"),
            ["skillgrade --smoke"],
            id="continuation-joined",
        ),
        pytest.param(
            FENCED.format('skillgrade --eval="<task> --trials=1'),
            ['unparseable: skillgrade --eval="<task> --trials=1'],
            id="unparseable-fails-closed",
        ),
    ],
)
def test_rejects_bare_runs(markdown: str, expected: list[str]) -> None:
    assert bare_skillgrade_runs(markdown) == expected


def test_empty_input() -> None:
    assert bare_skillgrade_runs("") == []


@pytest.mark.parametrize("rel", DOCS)
def test_eval_docs_run_skillgrade_through_uv(rel: str) -> None:
    """Every local skillgrade run printed in the eval docs goes through `uv run`."""
    markdown = (ROOT / rel).read_text()
    assert "skillgrade" in markdown, f"{rel} no longer mentions skillgrade; update DOCS"
    findings = bare_skillgrade_runs(markdown)
    assert findings == [], (
        f"{rel} prints local skillgrade runs without `uv run`, so graders fail with "
        f"`python: command not found` on a host without `python`: {findings}"
    )


def test_provisional_trials_keep_results_and_check_for_voids() -> None:
    """Only the temporary check trials can verify the exception (#369)."""
    skill = ROOT / ".agents/skills/test-driving-skill-changes/SKILL.md"
    guidance = skill.read_text().split("## Guidance class\n", 1)[1]
    provisional, boundary, _ = guidance.partition("For scored guidance:")
    assert boundary, "Cannot separate the provisional and scored routes"
    commands = [
        command
        for line in _command_lines(provisional)
        for command in _simple_commands(line)
    ]
    runs = [
        cmd[i + 1 :]
        for cmd in commands
        for i, token in enumerate(cmd[:-1])
        if token == "skillgrade" and cmd[i + 1].startswith("-")
    ]
    assert runs, "Missing provisional skillgrade command"
    for args in runs:
        assert any(re.fullmatch(r"--output=.+", arg) for arg in args), (
            f"Provisional run has no --output directory: {args}"
        )
    assert any(Path(arg).name == "void_trials.py" for cmd in commands for arg in cmd), (
        "Missing void_trials.py in the provisional route"
    )


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_uv_run_gives_the_grader_the_project_python(tmp_path: Path) -> None:
    """The mechanism the docs rely on: a grader script like skillgrade's finds `python` only under `uv run`."""
    tests = tmp_path / "trial" / "tests"
    tests.mkdir(parents=True)
    (tests / "test.sh").write_text('#!/bin/bash\npython -c "import yaml"\n')

    # A PATH with bash and uv, and no python.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "uv"):
        found = shutil.which(tool)
        assert found is not None, f"{tool} is not on PATH"
        (bin_dir / tool).symlink_to(found)
    env = {"PATH": str(bin_dir), "HOME": os.environ.get("HOME", str(tmp_path))}
    for key in ("UV_CACHE_DIR", "XDG_CACHE_HOME"):
        if key in os.environ:
            env[key] = os.environ[key]
    cwd = tmp_path / "trial"

    bare = subprocess.run(
        ["bash", "tests/test.sh"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bare.returncode == 127, bare.stderr
    assert "python: command not found" in bare.stderr

    wrapped = subprocess.run(
        [str(bin_dir / "uv"), "run", "--project", str(ROOT), "bash", "tests/test.sh"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert wrapped.returncode == 0, wrapped.stderr
