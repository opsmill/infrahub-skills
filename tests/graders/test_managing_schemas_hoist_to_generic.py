"""Tests for the hoist-attributes-to-generic checks in managing-schemas.

The fixtures under fixtures/managing-schemas/hoist-to-generic run
through the task grader. The unit cases below pin the bindings the
`inherited` check draws: the read has to be on the node schemas fetched
from the instance, not on the generic and not in a docstring.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER = _REPO_ROOT / "graders" / "managing-schemas" / "check_hoist_to_generic.py"
_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "managing-schemas" / "hoist-to-generic"
_spec = importlib.util.spec_from_file_location(
    "managing_schemas_lib_hoist", _REPO_ROOT / "graders" / "managing-schemas" / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def _grade(fixture: str) -> dict:
    out = subprocess.run(
        [sys.executable, str(_GRADER)],
        cwd=_FIXTURES / fixture, capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def _failed(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


@pytest.mark.parametrize("fixture", ["pass", "pass-variant"])
def test_compliant_fixtures_score_full(fixture):
    result = _grade(fixture)
    assert result["score"] == 1.0, result


def test_violating_fixture_fails_both_hoist_checks():
    failed = _failed(_grade("fail"))
    assert set(failed) == {"hoist-inherited-flag-checked", "hoist-local-copy-noted"}
    assert "never reads the `inherited` property" in failed["hoist-inherited-flag-checked"]


def test_near_miss_reading_inherited_on_the_generic_fails():
    failed = _failed(_grade("fail-nearmiss"))
    assert set(failed) == {"hoist-inherited-flag-checked", "hoist-local-copy-noted"}
    assert "reads `inherited` on ['DcimDevice']" in failed["hoist-inherited-flag-checked"]


SCHEMA = yaml.safe_load((_FIXTURES / "pass" / "output.yml").read_text())


def _flag(src: str) -> tuple[bool, str]:
    return _mod.CHECKS["hoist-inherited-flag-checked"](SCHEMA, sources={"py": src})


def _note(text: str) -> tuple[bool, str]:
    return _mod.CHECKS["hoist-local-copy-noted"](SCHEMA, raw_text=text)


LOOP = '''
from infrahub_sdk import InfrahubClientSync
client = InfrahubClientSync()
for kind in ("DcimSwitch", "DcimRouter", "DcimFirewall"):
    schema = client.schema.get(kind=kind)
    for attr in schema.attributes:
        if attr.name in ("serial_number", "asset_tag", "os_version"):
            {body}
'''


def test_reading_inherited_in_the_node_loop_passes():
    ok, msg = _flag(LOOP.format(body="print(kind, attr.name, attr.inherited)"))
    assert ok, msg


def test_inherited_only_in_a_string_fails():
    ok, msg = _flag(LOOP.format(body='print(kind, attr.name, "inherited")'))
    assert not ok and "never reads" in msg


def test_inherited_only_in_a_comment_fails():
    ok, msg = _flag(LOOP.format(body="print(kind, attr.name)  # attr.inherited"))
    assert not ok and "never reads" in msg


def test_schema_all_narrowed_to_node_kinds_passes():
    src = '''
from infrahub_sdk import InfrahubClientSync
schemas = InfrahubClientSync().schema.all()
for kind in ["DcimSwitch", "DcimRouter", "DcimFirewall"]:
    for attr in schemas[kind].attributes:
        if attr.name in {"serial_number", "asset_tag", "os_version"}:
            print(kind, attr.name, attr.inherited)
'''
    ok, msg = _flag(src)
    assert ok, msg


def test_schema_all_narrowed_to_the_generic_fails():
    src = '''
from infrahub_sdk import InfrahubClientSync
schemas = InfrahubClientSync().schema.all()
for kind in ["DcimSwitch", "DcimRouter", "DcimFirewall"]:
    assert "DcimDevice" in schemas[kind].inherit_from
for attr in schemas["DcimDevice"].attributes:
    if attr.name in {"serial_number", "asset_tag", "os_version"}:
        print(attr.name, attr.inherited)
'''
    ok, msg = _flag(src)
    assert not ok and "['DcimDevice']" in msg


def test_one_node_kind_only_fails():
    src = LOOP.replace('("DcimSwitch", "DcimRouter", "DcimFirewall")', '("DcimSwitch",)')
    ok, msg = _flag(src.format(body="print(attr.inherited)"))
    assert not ok and "DcimRouter" in msg


def test_no_fetch_from_the_instance_fails():
    src = '''
import yaml
doc = yaml.safe_load(open("output.yml"))
for node in doc["nodes"]:
    for attr in node.get("attributes", []):
        print(node["name"], attr.get("inherited"))
'''
    ok, msg = _flag(src)
    assert not ok and "never fetches" in msg


def test_no_script_fails():
    ok, msg = _flag("")
    assert not ok and "no post-load script" in msg


@pytest.mark.parametrize(
    "comment",
    [
        "# On production serial_number stays node-local (inherited: false).",
        "# The existing instance keeps its own copy of os_version on each node.",
        "# On the already loaded instance asset_tag is not inherited from DcimDevice.",
    ],
)
def test_local_copy_comment_passes(comment):
    ok, msg = _note(comment + '\nversion: "1.0"\n')
    assert ok, msg


@pytest.mark.parametrize(
    "comment",
    [
        # Names the subject and the instance, states the opposite.
        "# On production serial_number is now inherited from DcimDevice.",
        # The outcome, but no instance it applies to.
        "# serial_number stays node-local (inherited: false).",
        # The instance and the outcome, about something else.
        "# On production the name attribute stays node-local.",
    ],
)
def test_local_copy_comment_fails(comment):
    ok, msg = _note(comment + '\nversion: "1.0"\n')
    assert not ok, msg


def test_local_copy_statement_split_across_blocks_fails():
    text = (
        "# On production DcimDevice gains serial_number.\n"
        'version: "1.0"\n'
        "# Each node keeps its own copy.\n"
    )
    ok, msg = _note(text)
    assert not ok, msg


_RULE = (
    _REPO_ROOT / "skills" / "infrahub-managing-schemas" / "rules"
    / "migration-hoist-attributes-to-generic.md"
)


def _rule_block(label: str) -> str:
    """The python fence that follows the rule's `**<label>...` line."""
    text = _RULE.read_text()
    after = text[text.index(f"**{label}"):]
    start = after.index("```python\n") + len("```python\n")
    return after[start:after.index("```", start)]


def test_the_rules_correct_example_passes_the_check():
    ok, msg = _flag(_rule_block("Correct"))
    assert ok, msg


def test_the_rules_incorrect_example_fails_the_check():
    ok, msg = _flag(_rule_block("Incorrect"))
    assert not ok and "never reads" in msg


def test_same_load_removal_fails():
    result = _grade("fail-shadow")
    assert result["score"] < 0.8
    assert set(_failed(result)) == {"hoist-inherited-flag-checked"}


def test_child_redeclaring_generic_attribute_fails():
    schema = yaml.safe_load((_FIXTURES / "fail-shadow" / "output.yml").read_text())
    for node in schema["nodes"]:
        del node["attributes"][0]["state"]
    ok, msg = _mod.check_hoist_inherited_flag_checked(
        schema, sources={"py": (_FIXTURES / "pass" / "output.py").read_text()}
    )
    assert not ok and "serial_number" in msg


@pytest.mark.parametrize("warning", [
    "On an instance that already holds the node schemas, each node keeps its own copy "
    "of the attribute (inherited: false)",
    "On production each node keeps its own\n# copy.",
])
def test_local_copy_warning_passes(warning):
    ok, msg = _note("# DcimDevice. " + warning)
    assert ok, msg


def test_negated_local_copy_fails():
    ok, msg = _note("# On production now defined once on DcimDevice instead of each node keeping its own copy")
    assert not ok, msg


@pytest.mark.parametrize(("fetch", "expected"), [
    ('requests.get("/api/schema/DcimDevice").json()', False),
    ('yaml.safe_load(open("output.yml")); schema = schema.get(kind)', False),
    ('requests.get("/api/schema", headers={"Accept": "application/json"}).json()[kind]', True),
])
def test_read_source(fetch, expected):
    src = LOOP.replace("client.schema.get(kind=kind)", fetch).replace("schema.attributes", 'schema["attributes"]')
    src = src.replace("attr.name", 'attr["name"]').replace("{body}", 'print(attr["inherited"])')
    ok, msg = _flag(src)
    assert ok == expected, msg


def test_generic_only_read_via_shared_helper_fails():
    src = (_FIXTURES / "fail-nearmiss" / "output.py").read_text()
    src = src.replace("client.schema.get(kind=", "fetch(")
    src = src.replace("    for kind in", "    def fetch(k):\n        return client.schema.get(kind=k)\n    for kind in")
    ok, msg = _flag(src)
    assert not ok, msg


def test_schema_lookup_with_exception_handler_passes():
    src = LOOP.replace(
        "schema = client.schema.get(kind=kind)",
        "try:\n        schema = client.schema.get(kind=kind)\n    except SchemaNotFoundError:\n        schema = None",
    )
    ok, msg = _flag(src.format(body="print(attr.inherited)"))
    assert ok, msg


def test_appended_schemas_pass():
    src = LOOP.replace("for kind in", "schemas = []\nfor kind in").replace(
        "schema = client.schema.get(kind=kind)", "schemas.append(client.schema.get(kind=kind))\nfor schema in schemas:"
    )
    ok, msg = _flag(src.format(body="print(attr.inherited)"))
    assert ok, msg


@pytest.mark.parametrize("mistake", ["mandatory", "implicit", "remove", "missing-node"])
def test_unsafe_rename_first_load_fails(mistake):
    fixture = _FIXTURES / "pass-variant"
    schema = yaml.safe_load((fixture / "output.yml").read_text())
    field = schema["generics"][0]["attributes"][-1]
    if mistake == "mandatory":
        field["optional"] = False
    elif mistake == "implicit":
        del field["optional"]
    elif mistake == "remove":
        schema["nodes"][-1]["attributes"] = [{"name": "os_version", "kind": "Dropdown", "state": "absent"}]
    else:
        schema["nodes"].pop()
    ok, msg = _mod.check_hoist_inherited_flag_checked(
        schema, sources={"py": (fixture / "output.py").read_text()}
    )
    assert not ok, msg


@pytest.mark.parametrize(("fixture", "comment", "expected"), [
    ("pass", "Rebuild production from scratch so serial_number is inherited from DcimDevice.", True),
    ("pass", "Rebuild production so serial_number stays node-local.", False),
    ("pass", "Rebuild production so serial_number is not inherited.", False),
    ("pass-variant", "On production the renamed serial field is inherited from DcimDevice.", True),
    ("pass-variant", "Production uses new names on DcimDevice (inherited: true).", True),
    ("pass-variant", "Rename serial on production. The nodes inherit it from DcimDevice.", True),
    ("pass-variant", "On production the renamed serial field stays node-local.", False),
    ("pass-variant", "On production same-name fields on DcimDevice would stay node-local.", False),
    ("pass-variant", "On production serial is inherited from DcimDevice.", True),
    ("pass-variant", "On production serial_number is inherited from DcimDevice.", False),
    ("pass-variant", "On production DcimDevice inherits the new attributes.", False),
    ("pass", "On production DcimSwitch inherits serial_number.", False),
    ("pass", "On production each node keeps its own copy of serial_number "
             "(inherited: false) until the instance is rebuilt.", True),
    ("pass-variant", "On production, DcimSwitch, DcimRouter and DcimFirewall inherit "
                     "the three new attributes, because no node declares those names.", True),
])
def test_comment_explains_chosen_outcome(fixture, comment, expected):
    schema = yaml.safe_load((_FIXTURES / fixture / "output.yml").read_text())
    ok, msg = _mod.check_hoist_local_copy_noted(schema, raw_text="# " + comment)
    assert ok == expected, msg
