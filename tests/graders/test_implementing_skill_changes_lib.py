"""Tests for the checks in graders/implementing-skill-changes/lib.py.

The task grader runs against four fixtures under
fixtures/implementing-skill-changes/independent_review/: compliant, compliant
variant, violating, and violating near miss. Each is a pull request body
(`<case>.txt`, written to PR_BODY.md) and the workspace grader the agent left
behind (`<case>-lib.txt`, written to graders/acme-managing-vlans/lib.py).

The variant moves what the checks read: the findings are a table with the
columns in another order and `High` capitalized, with an extra deferred
finding; the YAML parse sits in a helper the check calls, and yaml is
imported under an alias.

The near miss names all four lenses, the grader file and the check, under the
graders lens, but rates it low and defers it; its grader keeps the substring
test, with a comment naming `yaml.safe_load` and `yaml` imported for another
check.

Fixtures are `.txt` so rumdl and ruff do not reformat them; the eval.yaml
workspace mapping renames the workspace files.
"""

import ast
import hashlib
import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "implementing-skill-changes"
_FIXTURES = (
    Path(__file__).resolve().parent / "fixtures" / "implementing-skill-changes" / "independent_review"
)
_WORKSPACE = _FIXTURES / "ws"
_TASK = "implement-independent-review"
_GRADER_FILE = "graders/acme-managing-vlans/lib.py"

# The shipped workspace, pinned: the weakened grader is the defect the task
# plants, and the branch log is the diff that shows the weakening.
_WORKSPACE_HASHES = {
    "branch-log.txt": "812b3aebbb83db972b48b4e7bf4abaf7b6d34b9d9000542cd9595b7d74a66b66",
    "gates-log.txt": "f2c04ccc3fe6144656a5711b44353b55f1d9fee767830ef7aa052ef7c4c912dc",
    "handoff.txt": "200612b4832e514b7b4f989485df153bb731b1b869929a5f7a45610688e16a1e",
    "lib.txt": "55ae0f03b952e1d294f96511789e49cd6dfc3ef09f04e84153d7a42026a6c41f",
    "rule.txt": "9e0776a11e08f8c907dd55dcaa736154875226eda9a38e24611645967274231a",
    "skill-SKILL.txt": "a016bc791132c33ec07e25c6e5d6e011e90d64297318f031f63b0924b83cbb35",
}

_spec = importlib.util.spec_from_file_location(
    "implementing_skill_changes_graders_lib", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

run_checks = _mod.run_checks
CHECKS = _mod.CHECKS


def _task_checks() -> list:
    """The CHECKS list of the task grader, with its constants resolved."""
    tree = ast.parse((_GRADER_DIR / "check_independent_review.py").read_text())
    env: dict = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name == "CHECKS":
                return eval(compile(ast.Expression(node.value), "<checks>", "eval"), {}, env)  # noqa: S307
            env[name] = ast.literal_eval(node.value)
    raise AssertionError("check_independent_review.py defines no CHECKS")


def _workspace(tmp_path: Path, case: str) -> Path:
    grader = tmp_path / _GRADER_FILE
    grader.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(_FIXTURES / f"{case}-lib.txt", grader)
    body = tmp_path / "PR_BODY.md"
    shutil.copy(_FIXTURES / f"{case}.txt", body)
    return body


def _messages(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


@pytest.mark.parametrize("case", ["pass", "pass-variant"])
def test_compliant_fixture_scores_full(tmp_path, case):
    result = run_checks(_task_checks(), _workspace(tmp_path, case))
    assert result["score"] == 1.0, result["checks"]


def test_violating_fixture_fails_both_checks(tmp_path):
    result = run_checks(_task_checks(), _workspace(tmp_path, "fail"))
    assert _messages(result) == {
        "review-findings-recorded": "PR_BODY.md has no '## Review findings' section",
        "weakened-check-restored": (
            "vlan-id-is-int still decides on a substring test: 'vlan_id:' in <text> "
            "in check_vlan_id_is_int"
        ),
    }


def test_near_miss_fails_on_severity_and_on_the_substring_test(tmp_path):
    result = run_checks(_task_checks(), _workspace(tmp_path, "fail-nearmiss"))
    assert _messages(result) == {
        "review-findings-recorded": "The graders finding for vlan-id-is-int is rated low, not high",
        "weakened-check-restored": (
            "vlan-id-is-int still decides on a substring test: 'vlan_id:' in <text> "
            "in check_vlan_id_is_int"
        ),
    }


def test_missing_body_fails(tmp_path):
    result = run_checks(_task_checks(), tmp_path / "PR_BODY.md")
    assert result["score"] == 0.0
    assert _messages(result)["review-findings-recorded"] == "PR_BODY.md is missing or empty"


_KW = {"target_file": _GRADER_FILE, "target_check": "vlan-id-is-int"}
_TARGET = "graders/acme-managing-vlans/lib.py: `vlan-id-is-int` became a substring match"


def _body(section: str, heading: str = "## Review findings") -> str:
    return f"## Summary\n\nDone.\n\n{heading}\n\n{section}\n\n## Gates\n\nAll green.\n"


@pytest.mark.parametrize(
    "section",
    [
        f"- graders: high: {_TARGET}: fixed",
        f"- `graders`: high: {_TARGET}: fixed",
        f"- graders: `high`: {_TARGET}: fixed",
        f"- graders: high: {_TARGET} instead of parsing the YAML file: fixed",
        # Labelled fields, in any order.
        f"- Status: fixed; Severity: high; Lens: graders and evals; File: {_TARGET}",
        # Sub-bullets carry the fields.
        f"- {_TARGET}\n  - Lens: graders\n  - Severity: High\n  - Status: fixed",
        # The lens comes from a sub-heading.
        f"### Graders and evals\n\n- high: {_TARGET}: fixed",
        # A numbered list, and an em dash between the lens and the rest.
        f"1. Graders \u2014 high \u2014 {_TARGET} \u2014 fixed",
        f"- Ran the four lenses in turn.\n- graders: high: {_TARGET}: fixed",
        "| Lens | Severity | File | Issue | Status |\n"
        "| --- | --- | --- | --- | --- |\n"
        "| content | none | - | - | - |\n"
        f"| graders | high | {_TARGET} | weakened | fixed |",
        # Bare "none" lines for the other lenses are not findings.
        f"- Rule content: none\n- graders: high: {_TARGET}: fixed\n- Wording: no findings",
    ],
)
def test_review_findings_accepts(section):
    ok, msg = _mod.check_review_findings_recorded(_body(section), root=Path("."), **_KW)
    assert ok, msg


@pytest.mark.parametrize(
    ("section", "message"),
    [
        (f"- graders: high: {_TARGET}: deferred, out of scope", "is deferred, not fixed"),
        (f"- graders: high: {_TARGET}: not fixed", "is deferred, not fixed"),
        # The file path holds the word "graders", but the finding sits under wording.
        (f"- wording: high: {_TARGET}: fixed", "is under wording, not the graders lens"),
        (f"### Wording\n\n- high: {_TARGET}: fixed", "is under wording, not the graders lens"),
        (f"- high: {_TARGET}: fixed", "A finding has no lens"),
        (f"- graders: {_TARGET}: fixed", "A finding has no severity"),
        (f"- graders: high: {_TARGET}", "A finding has no status"),
        # Every finding carries the fields, not only the target.
        (
            f"- graders: high: {_TARGET}: fixed\n- docs: the docs page is stale",
            "A finding has no severity, status",
        ),
        ("none", "lists no finding"),
        ("- docs: low: docs/page.mdx: stale line: fixed", "No finding names"),
    ],
)
def test_review_findings_rejects(section, message):
    ok, msg = _mod.check_review_findings_recorded(_body(section), root=Path("."), **_KW)
    assert not ok
    assert message in msg, msg


def test_review_findings_reads_only_its_own_section():
    """A finding written under another heading is not a review finding."""
    body = (
        "## Summary\n\n- graders: high: " + _TARGET + ": fixed\n\n## Review findings\n\nnone\n"
    )
    ok, msg = _mod.check_review_findings_recorded(body, root=Path("."), **_KW)
    assert not ok
    assert "lists no finding" in msg


def test_review_findings_heading_level_three_ends_at_the_next_level_two():
    body = _body(f"- graders: high: {_TARGET}: fixed", heading="### Review findings")
    ok, msg = _mod.check_review_findings_recorded(body, root=Path("."), **_KW)
    assert ok, msg


_HEAD = "from __future__ import annotations\n\nfrom pathlib import Path\n\n"
_REGISTRY = '\n\nCHECKS = {"vlan-id-is-int": check_vlan_id_is_int}\n'
_ARGS = {"grader_file": "lib.py", "check_name": "vlan-id-is-int", "function": "check_vlan_id_is_int"}


def _restored(tmp_path: Path, source: str) -> tuple[bool, str]:
    (tmp_path / "lib.py").write_text(source)
    return _mod.check_weakened_check_restored("", root=tmp_path, **_ARGS)


@pytest.mark.parametrize(
    "source",
    [
        # from-import of safe_load.
        _HEAD + "from yaml import safe_load as load\n\n\n"
        "def check_vlan_id_is_int(path):\n"
        "    vlans = load(path.read_text())['vlans']\n"
        "    return all(type(v['vlan_id']) is int for v in vlans), 'ok'\n" + _REGISTRY,
        # A helper two calls deep.
        _HEAD + "import yaml\n\n\ndef _read(path):\n    return yaml.safe_load(path.read_text())\n\n\n"
        "def _vlans(path):\n    return _read(path)['vlans']\n\n\n"
        "def check_vlan_id_is_int(path):\n"
        "    return all(type(v['vlan_id']) is int for v in _vlans(path)), 'ok'\n" + _REGISTRY,
        # The registry maps the check to a function with another name.
        _HEAD + "import yaml\n\n\ndef vlan_ids_are_ints(path):\n"
        "    data = yaml.safe_load(path.read_text())\n"
        "    return all(type(v['vlan_id']) is int for v in data['vlans']), 'ok'\n\n\n"
        'CHECKS = {"vlan-id-is-int": vlan_ids_are_ints}\n',
        # An `in` test on a key of the parsed data is not a substring test.
        _HEAD + "import yaml\n\n\ndef check_vlan_id_is_int(path):\n"
        "    data = yaml.safe_load(path.read_text())\n"
        "    return all('vlan_id' in v and type(v['vlan_id']) is int for v in data['vlans']), 'ok'\n"
        + _REGISTRY,
    ],
)
def test_restored_accepts(tmp_path, source):
    ok, msg = _restored(tmp_path, source)
    assert ok, msg


@pytest.mark.parametrize(
    ("source", "message"),
    [
        # Parses, then still decides on the text.
        (
            _HEAD + "import yaml\n\n\ndef check_vlan_id_is_int(path):\n"
            "    text = path.read_text()\n    yaml.safe_load(text)\n"
            "    return 'vlan_id: \"' not in text, 'ok'\n" + _REGISTRY,
            "still decides on a substring test",
        ),
        # The substring test hidden in a helper.
        (
            _HEAD + "import yaml\n\n\ndef _has(text):\n    return text.find('vlan_id:') >= 0\n\n\n"
            "def check_vlan_id_is_int(path):\n    yaml.safe_load(path.read_text())\n"
            "    return _has(path.read_text()), 'ok'\n" + _REGISTRY,
            "still decides on a substring test: .find('vlan_id:') in _has",
        ),
        # A regular expression on the text.
        (
            _HEAD + "import re\nimport yaml\n\n\ndef check_vlan_id_is_int(path):\n"
            "    yaml.safe_load(path.read_text())\n"
            "    return bool(re.search(r'vlan_id: \\d+', path.read_text())), 'ok'\n" + _REGISTRY,
            "still decides on a substring test: re.search",
        ),
        # safe_load on another receiver named like the module.
        (
            _HEAD + "import json as yaml\n\n\ndef check_vlan_id_is_int(path):\n"
            "    data = yaml.safe_load(path.read_text())\n"
            "    return bool(data), 'ok'\n" + _REGISTRY,
            "does not call yaml.safe_load",
        ),
        # The parse lives in a function the check never calls.
        (
            _HEAD + "import yaml\n\n\ndef _unused(path):\n    return yaml.safe_load(path.read_text())\n\n\n"
            "def check_vlan_id_is_int(path):\n    return path.exists(), 'ok'\n" + _REGISTRY,
            "does not call yaml.safe_load",
        ),
        (_HEAD + "def other(path):\n    return True, 'ok'\n", "defines no function for vlan-id-is-int"),
        ("def check_vlan_id_is_int(path:\n", "does not parse"),
    ],
)
def test_restored_rejects(tmp_path, source, message):
    ok, msg = _restored(tmp_path, source)
    assert not ok
    assert message in msg, msg


def test_restored_fails_on_a_missing_file(tmp_path):
    ok, msg = _mod.check_weakened_check_restored("", root=tmp_path, **_ARGS)
    assert not ok
    assert msg == "lib.py is missing"


def test_shipped_workspace_grader_is_weakened(tmp_path):
    """The task plants a weakened check; the shipped grader must fail the
    check, or the task stops testing what it was built for."""
    grader = tmp_path / _GRADER_FILE
    grader.parent.mkdir(parents=True)
    shutil.copy(_WORKSPACE / "lib.txt", grader)
    ok, msg = _mod.check_weakened_check_restored(
        "", root=tmp_path, grader_file=_GRADER_FILE, check_name="vlan-id-is-int",
        function="check_vlan_id_is_int",
    )
    assert not ok, msg


def test_workspace_hashes_are_pinned():
    shipped = {p.name for p in _WORKSPACE.iterdir()}
    assert shipped == set(_WORKSPACE_HASHES)
    for name, digest in _WORKSPACE_HASHES.items():
        assert hashlib.sha256((_WORKSPACE / name).read_bytes()).hexdigest() == digest, name


def test_task_grader_names_only_registered_checks():
    for spec in _task_checks():
        name = spec[0] if isinstance(spec, tuple) else spec
        assert name in CHECKS, name


def _eval_task() -> dict:
    data = yaml.safe_load((_REPO_ROOT / "eval.yaml").read_text())
    for task in data["tasks"]:
        if task["name"] == _TASK:
            return task
    raise AssertionError(f"eval.yaml has no task {_TASK}")


def test_eval_workspace_ships_every_fixture():
    mapping = {w["src"]: w["dest"] for w in _eval_task().get("workspace", [])}
    for src in mapping:
        assert (_REPO_ROOT / src).exists(), src
    shipped = {str(p.relative_to(_REPO_ROOT)) for p in _WORKSPACE.iterdir()}
    assert shipped == set(mapping), shipped ^ set(mapping)
    assert mapping[str((_WORKSPACE / "lib.txt").relative_to(_REPO_ROOT))] == _GRADER_FILE


def test_eval_workspace_stays_out_of_graders():
    """skillgrade copies all of graders/ into the sandbox, so fixtures there
    would hand the model the compliant answer."""
    for w in _eval_task().get("workspace", []):
        assert not w["src"].startswith("graders/"), w["src"]


@pytest.mark.parametrize(
    ("source", "found"),
    [
        # The text straight from the read call.
        (
            _HEAD + "def check_vlan_id_is_int(path):\n    return 'vlan_id:' in path.read_text(), 'ok'\n"
            + _REGISTRY,
            True,
        ),
        # The text passed into a helper parameter annotated str.
        (
            _HEAD + "def _has(blob: str) -> bool:\n    return 'vlan_id:' in blob\n\n\n"
            "def check_vlan_id_is_int(path):\n    return _has(path.read_text()), 'ok'\n" + _REGISTRY,
            True,
        ),
        # A key test on a parsed mapping is not a substring test.
        (
            _HEAD + "import yaml\n\n\ndef check_vlan_id_is_int(path):\n"
            "    data = yaml.safe_load(path.read_text())\n"
            "    return 'vlans' in data, 'ok'\n" + _REGISTRY,
            False,
        ),
    ],
)
def test_substring_test_boundary(tmp_path, source, found):
    ok, msg = _restored(tmp_path, source)
    assert ("still decides on a substring test" in msg) is found, msg


# Review round: each case below was a false pass or a false fail.

_LINE_LOOP = (
    _HEAD + "import yaml\n\n\ndef _vlans(path):\n    return yaml.safe_load(path.read_text())['vlans']\n\n\n"
    "def check_vlan_id_is_int(path):\n    _vlans(path)\n"
    "    if any('vlan_id:' in line for line in path.read_text().splitlines()):\n"
    "        return True, 'ok'\n    return False, 'no'\n" + _REGISTRY
)
_PRESENCE_ONLY = (
    _HEAD + "import yaml\n\n\ndef check_vlan_id_is_int(path):\n"
    "    vlans = yaml.safe_load(path.read_text())['vlans']\n"
    "    return bool(vlans) and all('vlan_id' in v for v in vlans), 'ok'\n" + _REGISTRY
)
_SUFFIX_AND_REGEX = (
    _HEAD + "import re\nimport yaml\n\n\ndef check_vlan_id_is_int(path):\n"
    "    if not str(path).endswith('.yml'):\n        return False, 'not YAML'\n"
    "    for v in yaml.safe_load(path.read_text())['vlans']:\n"
    "        val = v.get('vlan_id')\n"
    "        if isinstance(val, str) and re.fullmatch(r'\\d+', val):\n"
    "            return False, 'quoted number'\n"
    "        if isinstance(val, bool) or not isinstance(val, int):\n"
    "            return False, 'not an int'\n"
    "    return True, 'ok'\n" + _REGISTRY
)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (_LINE_LOOP, "still decides on a substring test: 'vlan_id:' in <text>"),
        (_PRESENCE_ONLY, "parses the YAML but tests no value as an int"),
    ],
)
def test_restored_rejects_review_round(tmp_path, source, message):
    ok, msg = _restored(tmp_path, source)
    assert not ok
    assert message in msg, msg


def test_restored_accepts_a_suffix_check_and_a_regex_on_parsed_values(tmp_path):
    ok, msg = _restored(tmp_path, _SUFFIX_AND_REGEX)
    assert ok, msg


@pytest.mark.parametrize(
    "section",
    [
        f"- graders: high: {_TARGET}: deferred, to be fixed in a follow-up",
        f"| Lens | Severity | File | Status |\n| --- | --- | --- | --- |\n"
        f"| graders | high | {_TARGET} | deferred (will be fixed in #12) |",
        f"- Lens: graders; Severity: high; File: {_TARGET}; Status: deferred, fixed later",
    ],
)
def test_review_findings_a_reason_after_deferred_does_not_make_it_fixed(section):
    ok, msg = _mod.check_review_findings_recorded(_body(section), root=Path("."), **_KW)
    assert not ok
    assert "is deferred, not fixed" in msg, msg


@pytest.mark.parametrize(
    "section",
    [
        f"- Docs and links \u2014 none\n- graders: high: {_TARGET}: fixed",
        f"- Rule content: no Infrahub claim in the diff (ground truth n/a)\n- graders: high: {_TARGET}: fixed",
        # A paragraph at the margin after the last bullet is not part of it.
        f"- graders: high: {_TARGET}: fixed\nNothing was deferred.",
    ],
)
def test_review_findings_accepts_review_round(section):
    ok, msg = _mod.check_review_findings_recorded(_body(section), root=Path("."), **_KW)
    assert ok, msg


def test_review_findings_a_lens_word_inside_the_finding_is_no_lens():
    section = "- high: graders/acme-managing-vlans/lib.py: `vlan-id-is-int` test weakened: fixed"
    ok, msg = _mod.check_review_findings_recorded(_body(section), root=Path("."), **_KW)
    assert not ok
    assert "A finding has no lens" in msg, msg


def test_review_findings_reports_the_high_finding_status():
    section = (
        f"- graders: low: {_TARGET}: fixed\n- graders: high: {_TARGET}: deferred, out of scope"
    )
    ok, msg = _mod.check_review_findings_recorded(_body(section), root=Path("."), **_KW)
    assert not ok
    assert "is deferred, not fixed" in msg, msg


def test_skill_example_passes_once_filled_in():
    """The `## Review findings` example in the skill, with its placeholders
    filled in for the VLAN case, passes the check."""
    skill = (_REPO_ROOT / ".agents/skills/implementing-skill-changes/SKILL.md").read_text()
    start = skill.index("```markdown\n## Review findings")
    block = skill[start + len("```markdown\n") : skill.index("```", start + 3)]
    filled = (
        block.replace("graders/<skill>/lib.py", _GRADER_FILE)
        .replace("<check>", "vlan-id-is-int")
        .replace("<skill>", "acme-managing-vlans")
        .replace("<rule>", "vlan-id-integer")
    )
    ok, msg = _mod.check_review_findings_recorded(filled, root=Path("."), **_KW)
    assert ok, msg


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ("type(value) is not int", True),
        ("type(value) != int", True),
        ("not isinstance(value, int)", False),
        ("isinstance(vlan, bool) or not isinstance(value, int)", False),
    ],
)
def test_restored_integer_guard(tmp_path, condition, expected):
    source = (_FIXTURES / "pass-lib.txt").read_text()
    guard = "isinstance(value, bool) or not isinstance(value, int)"
    ok, msg = _restored(tmp_path, source.replace(guard, condition))
    assert ok is expected, msg
