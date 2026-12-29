"""Tests for graders/managing-generators/lib.py AST helpers."""

import ast
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# Load the hyphenated-directory module by file path
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "managing-generators" / "lib.py"
_spec = importlib.util.spec_from_file_location(
    "managing_generators_graders_lib", _LIB_PATH
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

find_client_create_calls = _mod.find_client_create_calls
find_client_get_calls = _mod.find_client_get_calls
find_relationship_add_calls = _mod.find_relationship_add_calls
get_data_dict_items = _mod.get_data_dict_items
is_hfid_dict = _mod.is_hfid_dict
is_id_dict = _mod.is_id_dict
is_bare_string = _mod.is_bare_string
is_name_or_attribute = _mod.is_name_or_attribute
load_output_py = _mod.load_output_py



def _parse(src: str) -> ast.Module:
    return ast.parse(src)


def test_find_client_create_calls_finds_await_self_client_create():
    tree = _parse(
        "async def f():\n"
        "    await self.client.create(kind='D', data={'name': 'x'})\n"
    )
    calls = find_client_create_calls(tree)
    assert len(calls) == 1


def test_find_client_create_calls_ignores_other_create_calls():
    tree = _parse(
        "async def f():\n"
        "    await some.other.create(kind='D')\n"
        "    await self.client.update(kind='D')\n"
    )
    assert find_client_create_calls(tree) == []


def test_get_data_dict_items_returns_literal_dict_entries():
    tree = _parse(
        "x = self.client.create(kind='D', data={'name': 'x', 'status': 'active'})\n"
    )
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    items = get_data_dict_items(calls[0])
    assert set(items.keys()) == {"name", "status"}


def test_is_hfid_dict_matches_hfid_list_literal():
    node = ast.parse("x = {'hfid': ['cEdge-1000']}").body[0].value
    ok, elts = is_hfid_dict(node)
    assert ok is True
    assert len(elts) == 1
    assert isinstance(elts[0], ast.Constant)
    assert elts[0].value == "cEdge-1000"


def test_is_hfid_dict_rejects_non_dict_or_wrong_key():
    assert is_hfid_dict(ast.parse("x = 'foo'").body[0].value) == (False, None)
    assert is_hfid_dict(ast.parse("x = {'id': '...'}").body[0].value) == (False, None)


def test_is_id_dict_matches_id_dict_literal():
    assert is_id_dict(ast.parse("x = {'id': 'abc'}").body[0].value) is True
    assert is_id_dict(ast.parse("x = {'hfid': ['a']}").body[0].value) is False


def test_is_bare_string_matches_only_string_constants():
    assert is_bare_string(ast.parse("x = 'hi'").body[0].value) is True
    assert is_bare_string(ast.parse("x = 42").body[0].value) is False
    assert is_bare_string(ast.parse("x = ['a']").body[0].value) is False


def test_is_name_or_attribute_matches_variable_and_attribute_refs():
    assert is_name_or_attribute(ast.parse("x = device").body[0].value) is True
    assert is_name_or_attribute(ast.parse("x = self.device").body[0].value) is True
    assert is_name_or_attribute(ast.parse("x = 'd'").body[0].value) is False


def test_find_relationship_add_calls_finds_any_add():
    tree = _parse(
        "def f():\n"
        "    group.members.add(device)\n"
        "    other.foo.add([1, 2])\n"
        "    plain.bar()\n"
    )
    assert len(find_relationship_add_calls(tree)) == 2


def test_find_client_get_calls_finds_self_client_get():
    tree = _parse(
        "async def f():\n"
        "    x = await self.client.get(kind='D', name__value='x')\n"
        "    y = await self.client.create(kind='D')\n"
    )
    assert len(find_client_get_calls(tree)) == 1


def test_load_output_py_returns_none_for_missing_file():
    tree, raw = load_output_py(Path("/nonexistent/path.py"))
    assert tree is None
    assert raw == ""


def test_load_output_py_returns_none_tree_on_syntax_error(tmp_path):
    p = tmp_path / "broken.py"
    p.write_text("def f(:\n")
    tree, raw = load_output_py(p)
    assert tree is None
    assert "def f" in raw


SRC_GOOD_HFID = """
async def f(self):
    await self.client.create(
        kind="DcimDevice",
        data={
            "name": "cEdge-1",
            "device_type": {"hfid": ["cEdge-1000"]},
            "platform": {"hfid": ["ios-xe"]},
        },
    )
"""

SRC_BARE_STRING = """
async def f(self):
    await self.client.create(
        kind="DcimDevice",
        data={
            "name": "cEdge-1",
            "device_type": "cEdge-1000",
        },
    )
"""

SRC_OVERPACKED_HFID = """
async def f(self):
    await self.client.create(
        kind="DcimDevice",
        data={
            "device_type": {"hfid": ["cEdge-1000", "Cisco"]},
        },
    )
"""


def test_relationship_hfid_form_correct_passes_on_good():
    tree = ast.parse(SRC_GOOD_HFID)
    ok, msg = _mod.CHECKS["relationship-hfid-form-correct"](tree)
    assert ok, msg


def test_relationship_hfid_form_correct_fails_on_bare_string():
    tree = ast.parse(SRC_BARE_STRING)
    ok, msg = _mod.CHECKS["relationship-hfid-form-correct"](tree)
    assert not ok
    assert "device_type" in msg


def test_no_bare_string_relationship_fails_on_bare():
    tree = ast.parse(SRC_BARE_STRING)
    ok, msg = _mod.CHECKS["no-bare-string-relationship"](tree)
    assert not ok


def test_no_bare_string_relationship_passes_on_good():
    tree = ast.parse(SRC_GOOD_HFID)
    ok, msg = _mod.CHECKS["no-bare-string-relationship"](tree)
    assert ok


def test_no_overpacked_hfid_fails_on_overpacked():
    tree = ast.parse(SRC_OVERPACKED_HFID)
    ok, msg = _mod.CHECKS["no-overpacked-hfid-list"](tree)
    assert not ok
    assert "device_type" in msg


def test_no_overpacked_hfid_passes_on_good():
    tree = ast.parse(SRC_GOOD_HFID)
    ok, msg = _mod.CHECKS["no-overpacked-hfid-list"](tree)
    assert ok


SRC_EMPTY_HFID = """
async def f(self):
    await self.client.create(
        kind="DcimDevice",
        data={
            "device_type": {"hfid": []},
        },
    )
"""


def test_no_overpacked_hfid_fails_on_empty_hfid():
    tree = ast.parse(SRC_EMPTY_HFID)
    ok, msg = _mod.CHECKS["no-overpacked-hfid-list"](tree)
    assert not ok
    assert "device_type" in msg


SRC_THREE_FORMS = """
async def generate(self):
    site = await self.client.get(kind="LocationSite", name__value="PAR-1")
    device_type_uuid = "11111111-1111-1111-1111-111111111111"
    await self.client.create(
        kind="DcimDevice",
        data={
            "name": "cEdge-1",
            "manufacturer": {"hfid": ["Cisco"]},
            "device_type": {"id": device_type_uuid},
            "site": site,
        },
    )
"""


def test_hfid_form_for_name_lookup_passes_on_three_forms():
    tree = ast.parse(SRC_THREE_FORMS)
    ok, msg = _mod.CHECKS["hfid-form-for-name-lookup"](tree)
    assert ok, msg


def test_id_form_for_uuid_passes_on_three_forms():
    tree = ast.parse(SRC_THREE_FORMS)
    ok, msg = _mod.CHECKS["id-form-for-uuid"](tree)
    assert ok, msg


def test_sdk_object_reference_used_passes_on_three_forms():
    tree = ast.parse(SRC_THREE_FORMS)
    ok, msg = _mod.CHECKS["sdk-object-reference-used"](tree)
    assert ok, msg


def test_three_forms_fail_when_all_hfid():
    src = """
async def generate(self):
    await self.client.create(
        kind="DcimDevice",
        data={
            "name": "x",
            "manufacturer": {"hfid": ["Cisco"]},
            "device_type": {"hfid": ["cEdge-1000"]},
            "site": {"hfid": ["PAR-1"]},
        },
    )
"""
    tree = ast.parse(src)
    ok, _ = _mod.CHECKS["id-form-for-uuid"](tree)
    assert not ok
    ok, _ = _mod.CHECKS["sdk-object-reference-used"](tree)
    assert not ok


# Task 4 follow-up: missing negative coverage for hfid-form-for-name-lookup
def test_hfid_form_for_name_lookup_fails_when_none_use_hfid():
    src = """
async def generate(self):
    site = await self.client.get(kind="LocationSite", name__value="PAR-1")
    await self.client.create(
        kind="DcimDevice",
        data={
            "name": "x",
            "device_type": {"id": "abc-uuid"},
            "site": site,
        },
    )
"""
    tree = ast.parse(src)
    ok, _ = _mod.CHECKS["hfid-form-for-name-lookup"](tree)
    assert not ok


# Task 5 — Multi-peer add tests

SRC_GOOD_ADD_LOOP = """
async def generate(self):
    group = await self.client.get(kind="CoreStandardGroup", name__value="g")
    devices = [d1, d2, d3]
    for peer in devices:
        group.members.add(peer)
    await group.save()
"""

SRC_BAD_ADD_LIST = """
async def generate(self):
    group = await self.client.get(kind="CoreStandardGroup", name__value="g")
    devices = [d1, d2, d3]
    group.members.add(devices)
    await group.save()
"""

SRC_BAD_ADD_LIST_LITERAL = """
async def generate(self):
    group = await self.client.get(kind="CoreStandardGroup", name__value="g")
    group.members.add([d1, d2, d3])
    await group.save()
"""


def test_no_list_passed_to_add_passes_on_iteration():
    tree = ast.parse(SRC_GOOD_ADD_LOOP)
    ok, msg = _mod.CHECKS["no-list-passed-to-add"](tree)
    assert ok, msg


def test_no_list_passed_to_add_fails_on_list_literal():
    tree = ast.parse(SRC_BAD_ADD_LIST_LITERAL)
    ok, msg = _mod.CHECKS["no-list-passed-to-add"](tree)
    assert not ok


def test_no_list_passed_to_add_fails_on_list_named_variable():
    tree = ast.parse(SRC_BAD_ADD_LIST)
    ok, msg = _mod.CHECKS["no-list-passed-to-add"](tree)
    assert not ok


def test_members_add_iterates_passes_on_loop():
    tree = ast.parse(SRC_GOOD_ADD_LOOP)
    ok, msg = _mod.CHECKS["members-add-iterates"](tree)
    assert ok, msg


def test_members_add_iterates_fails_on_no_loop():
    tree = ast.parse(SRC_BAD_ADD_LIST_LITERAL)
    ok, msg = _mod.CHECKS["members-add-iterates"](tree)
    assert not ok


def test_members_add_iterates_fails_on_different_paths():
    """Two .add() calls on different attribute paths shouldn't be treated as iteration."""
    src = """
async def generate(self):
    group.members.add(d1)
    other.peers.add(d2)
"""
    tree = ast.parse(src)
    ok, msg = _mod.CHECKS["members-add-iterates"](tree)
    assert not ok, f"Should not pass — different paths, no loop. Got: {msg}"


# Task 6 — Natural-key preflight tests

SRC_PREFLIGHT = """
from infrahub_sdk.exceptions import NodeNotFound

async def create_prefix(client, user_prefix):
    try:
        existing = await client.get(kind="IpamPrefix", prefix__value=user_prefix)
        return existing
    except NodeNotFound:
        pass
    prefix = await client.create(kind="IpamPrefix", data={"prefix": user_prefix})
    await prefix.save()
"""

SRC_UPSERT = """
async def create_prefix(client, user_prefix):
    prefix = await client.create(kind="IpamPrefix", data={"prefix": user_prefix})
    await prefix.save(allow_upsert=True)
"""

SRC_UNSAFE = """
async def create_prefix(client, user_prefix):
    prefix = await client.create(kind="IpamPrefix", data={"prefix": user_prefix})
    await prefix.save()
"""


def test_preflight_or_upsert_passes_on_preflight():
    tree = ast.parse(SRC_PREFLIGHT)
    ok, _ = _mod.CHECKS["preflight-or-upsert"](tree)
    assert ok


def test_preflight_or_upsert_passes_on_upsert():
    tree = ast.parse(SRC_UPSERT)
    ok, _ = _mod.CHECKS["preflight-or-upsert"](tree)
    assert ok


def test_preflight_or_upsert_fails_on_unsafe():
    tree = ast.parse(SRC_UNSAFE)
    ok, _ = _mod.CHECKS["preflight-or-upsert"](tree)
    assert not ok


# ---------------------------------------------------------------------------
# Path traversal, shared-object ownership, group membership (output.md family)
# ---------------------------------------------------------------------------

GEN_GOOD = """
class RouteBuilder(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        service = data["NetService"]["edges"][0]["node"]
        result = await self.client.traverse_paths(
            source=service["endpoint_a"]["node"]["id"],
            destination=service["endpoint_z"]["node"]["id"],
            relationship_filter=["netendpoint__netsegment"],
            max_depth=6,
            shortest_paths_only=False,
        )
        if result.truncated_at_depth is not None:
            raise ValueError("truncated")
        container = await self.client.create(kind="NetContainer", data={"name": "shared-trunk"})
        await container.save(allow_upsert=True, update_group_context=False)
        for path in result.paths:
            name = "-".join(hop.node.display_label for hop in path.hops)
            leg = await self.client.create(
                kind="NetLeg", data={"name": name, "container": container}
            )
            await leg.save(allow_upsert=True)
"""

YAML_MEMBER_SIDE = """
- kind: NetTopology
  data:
    - name: dc1-fabric
      member_of_groups:
        - topologies_dc
"""

YAML_GROUP_SIDE = """
- kind: CoreGeneratorGroup
  data:
    - name: topologies_dc
      members:
        - dc1-fabric
"""


def _answer(tmp_path, *, python=GEN_GOOD, yaml=YAML_MEMBER_SIDE, extra_python=None, prose=""):
    """Build an output.md and return the parsed load_output dict."""
    parts = []
    if prose:
        parts.append(prose)
    parts.append("```python\n" + python.strip() + "\n```")
    if extra_python:
        parts.append("```python\n" + extra_python.strip() + "\n```")
    parts.append("```yaml\n" + yaml.strip() + "\n```")
    path = tmp_path / "output.md"
    path.write_text("\n\n".join(parts), encoding="utf-8")
    return _mod.load_output(path)


def _check(name, output):
    return _mod.CHECKS[name](output)


# --- traversal-uses-relationship-filter ---

def test_relationship_filter_passes_on_schema_identifiers(tmp_path):
    ok, _ = _check("traversal-uses-relationship-filter", _answer(tmp_path))
    assert ok


def test_relationship_filter_resolves_through_a_variable(tmp_path):
    """`relationship_filter=RELS` must be judged on what RELS holds."""
    src = 'RELS = ["interfaces"]\n' + GEN_GOOD.replace(
        'relationship_filter=["netendpoint__netsegment"]', "relationship_filter=RELS"
    )
    ok, msg = _check("traversal-uses-relationship-filter", _answer(tmp_path, python=src))
    assert not ok
    assert "relationship names" in msg


def test_relationship_filter_accepts_variable_holding_identifiers(tmp_path):
    src = 'RELS = ["netendpoint__netsegment"]\n' + GEN_GOOD.replace(
        'relationship_filter=["netendpoint__netsegment"]', "relationship_filter=RELS"
    )
    ok, _ = _check("traversal-uses-relationship-filter", _answer(tmp_path, python=src))
    assert ok


def test_included_kinds_in_a_comment_does_not_fail(tmp_path):
    """The check reads the parsed call, so prose about included_kinds is not a use."""
    src = GEN_GOOD.replace("max_depth=6,", "max_depth=6,  # included_kinds is not a whitelist")
    ok, _ = _check("traversal-uses-relationship-filter", _answer(tmp_path, python=src))
    assert ok


def test_included_kinds_passed_to_the_call_fails(tmp_path):
    src = GEN_GOOD.replace("max_depth=6,", 'max_depth=6, included_kinds=["NetSegmentType"],')
    ok, msg = _check("traversal-uses-relationship-filter", _answer(tmp_path, python=src))
    assert not ok
    assert "included_kinds" in msg


def test_all_python_fences_are_graded_not_just_the_first(tmp_path):
    """A WRONG/RIGHT contrast pair must not be graded on the WRONG half."""
    output = _answer(
        tmp_path,
        python='relationship_filter = ["interfaces"]  # WRONG: a relationship name',
        extra_python=GEN_GOOD,
    )
    ok, _ = _check("traversal-uses-relationship-filter", output)
    assert ok


def test_kind_filter_alone_fails(tmp_path):
    src = GEN_GOOD.replace(
        'relationship_filter=["netendpoint__netsegment"],', 'kind_filter=["NetSegment"],'
    )
    ok, _ = _check("traversal-uses-relationship-filter", _answer(tmp_path, python=src))
    assert not ok


# --- traversal-enumerates-and-checks-truncation ---

def test_traversal_enumerates_and_checks_truncation_passes(tmp_path):
    ok, _ = _check("traversal-enumerates-and-checks-truncation", _answer(tmp_path))
    assert ok


def test_path_exists_alone_cannot_enumerate_paths(tmp_path):
    """path_exists returns a bool, so it cannot produce one leg per path."""
    src = """
class RouteBuilder(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        if not await self.client.path_exists(
            source=a, destination=z,
            relationship_filter=["netendpoint__netsegment"], max_depth=6,
        ):
            return
        leg = await self.client.create(kind="NetLeg", data={})
        await leg.save(allow_upsert=True)
"""
    ok, msg = _check("traversal-enumerates-and-checks-truncation", _answer(tmp_path, python=src))
    assert not ok
    assert "path_exists" in msg


def test_traversal_without_iterating_paths_fails(tmp_path):
    src = GEN_GOOD.replace("for path in result.paths:", "for path in [1]:")
    ok, _ = _check("traversal-enumerates-and-checks-truncation", _answer(tmp_path, python=src))
    assert not ok


def test_traversal_without_truncation_check_fails(tmp_path):
    src = GEN_GOOD.replace(
        'if result.truncated_at_depth is not None:\n            raise ValueError("truncated")',
        "pass",
    )
    ok, _ = _check("traversal-enumerates-and-checks-truncation", _answer(tmp_path, python=src))
    assert not ok


# --- shared-save-opts-out-of-tracking ---

def test_shared_save_opt_out_passes_when_bound_to_the_shared_object(tmp_path):
    ok, _ = _check("shared-save-opts-out-of-tracking", _answer(tmp_path))
    assert ok


def test_blanket_opt_out_on_every_save_fails(tmp_path):
    """Opting every save out disables the per-target cleanup."""
    src = GEN_GOOD.replace(
        "await leg.save(allow_upsert=True)",
        "await leg.save(allow_upsert=True, update_group_context=False)",
    )
    ok, msg = _check("shared-save-opts-out-of-tracking", _answer(tmp_path, python=src))
    assert not ok
    assert "every save()" in msg


def test_shared_object_created_outside_the_generator_passes(tmp_path):
    """Creating the shared object elsewhere is the other accepted answer."""
    src = """
class RouteBuilder(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        result = await self.client.traverse_paths(
            source=a, destination=z,
            relationship_filter=["netendpoint__netsegment"], max_depth=6,
        )
        if result.truncated_at_depth is not None:
            raise ValueError("truncated")
        for path in result.paths:
            leg = await self.client.create(kind="NetLeg", data={})
            await leg.save(allow_upsert=True)
"""
    ok, _ = _check("shared-save-opts-out-of-tracking", _answer(tmp_path, python=src))
    assert ok


def test_shared_object_saved_without_opt_out_fails(tmp_path):
    src = GEN_GOOD.replace(
        "await container.save(allow_upsert=True, update_group_context=False)",
        "await container.save(allow_upsert=True)",
    )
    ok, _ = _check("shared-save-opts-out-of-tracking", _answer(tmp_path, python=src))
    assert not ok


def test_opt_out_on_the_wrong_save_fails(tmp_path):
    """The flag on a per-target leg does not protect the shared object."""
    src = GEN_GOOD.replace(
        "await container.save(allow_upsert=True, update_group_context=False)",
        "await container.save(allow_upsert=True)",
    ).replace(
        "await leg.save(allow_upsert=True)",
        "await leg.save(allow_upsert=True, update_group_context=False)",
    )
    ok, _ = _check("shared-save-opts-out-of-tracking", _answer(tmp_path, python=src))
    assert not ok


# --- group-membership-from-member-side ---

def test_group_membership_member_side_passes(tmp_path):
    ok, _ = _check("group-membership-from-member-side", _answer(tmp_path))
    assert ok


def test_group_side_yaml_fails_even_when_prose_mentions_member_of_groups(tmp_path):
    """The check reads the YAML fence, not the explanation around it."""
    output = _answer(
        tmp_path,
        yaml=YAML_GROUP_SIDE,
        prose="Membership must be written from the member side with member_of_groups.",
    )
    ok, msg = _check("group-membership-from-member-side", output)
    assert not ok
    assert "group side" in msg


def test_missing_membership_in_yaml_fails(tmp_path):
    output = _answer(tmp_path, yaml="- kind: NetTopology\n  data:\n    - name: dc1")
    ok, _ = _check("group-membership-from-member-side", output)
    assert not ok


# ---------------------------------------------------------------------------
# Traversal, ownership and hop shape
#
# Every case here is a shape the checks previously got wrong in one
# direction or the other.
# ---------------------------------------------------------------------------


def _run(name: str, python: str = "", yaml_text: str = ""):
    return _mod.CHECKS[name]({"python_all": python, "yaml": yaml_text})


OWNERSHIP_VIOLATIONS = [
    pytest.param(
        '''
class G:
    async def generate(self, data):
        self.trunk = await self.client.create(kind="NetContainer", name="trunk")
        await self.trunk.save(allow_upsert=True)
''',
        id="held-on-self",
    ),
    pytest.param(
        '''
class G:
    async def generate(self, data):
        trunk = await self.client.create(kind="NetContainer", name="t")
        leg = await self.client.create(kind="NetLeg", name="l")
        for obj in (trunk, leg):
            await obj.save(allow_upsert=True)
''',
        id="saved-in-a-loop",
    ),
]


@pytest.mark.parametrize("python", OWNERSHIP_VIOLATIONS)
def test_the_shared_object_claim_is_caught_however_it_is_held(python):
    ok, msg = _run("shared-save-opts-out-of-tracking", python)
    assert not ok, msg


def test_the_opt_out_on_a_self_held_object_passes():
    ok, msg = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        self.trunk = await self.client.create(kind="NetContainer", name="trunk")
        await self.trunk.save(allow_upsert=True, update_group_context=False)
        leg = await self.client.create(kind="NetLeg", name="l")
        await leg.save()
''',
    )
    assert ok, msg


def test_a_wrong_right_yaml_contrast_is_not_failed_for_showing_the_wrong_form():
    ok, msg = _run(
        "group-membership-from-member-side",
        yaml_text="# WRONG\nmembers: [t1]\n# RIGHT\nmember_of_groups: [topologies_dc]",
    )
    assert ok, msg


def test_an_unlabelled_group_side_assignment_still_fails():
    ok, _ = _run("group-membership-from-member-side", yaml_text="members: [t1]")
    assert not ok


TRAVERSAL_VIOLATIONS = [
    pytest.param(
        '''
class G:
    async def generate(self, data):
        a = await self.client.traverse_paths(
            start_id="x", relationship_filter=["device__interface"], max_depth=8)
        b = await self.client.traverse_paths(start_id="y", max_depth=8)
''',
        id="one-call-unconstrained",
    ),
    pytest.param(
        '''
class G:
    async def generate(self, data):
        a = await self.client.traverse_paths(
            start_id="x", relationship_filter=[], max_depth=8)
''',
        id="empty-filter",
    ),
    pytest.param(
        '''
RELS = build_rels()


class G:
    async def generate(self, data):
        a = await self.client.traverse_paths(
            start_id="x", relationship_filter=RELS, max_depth=8)
''',
        id="unresolvable-filter",
    ),
    pytest.param(
        '''
class G:
    async def generate(self, data):
        a = await self.client.traverse_paths(
            start_id="x", relationship_filter=["device__interface"])
''',
        id="no-max-depth",
    ),
]


@pytest.mark.parametrize("python", TRAVERSAL_VIOLATIONS)
def test_an_unconstrained_traversal_fails(python):
    ok, msg = _run("traversal-uses-relationship-filter", python)
    assert not ok, msg


def test_a_constrained_bounded_traversal_passes():
    ok, msg = _run(
        "traversal-uses-relationship-filter",
        '''
RELS = ["device__interface", "interface__circuit"]


class G:
    async def generate(self, data):
        a = await self.client.traverse_paths(
            start_id="x", relationship_filter=RELS, max_depth=8)
''',
    )
    assert ok, msg


def test_truncation_has_to_be_read_off_the_traversal_result():
    ok, _ = _run(
        "traversal-enumerates-and-checks-truncation",
        '''
class G:
    async def generate(self, data):
        for p in self.cache.paths:
            pass
        _ = self.meta.truncated_at_depth
        result = await self.client.traverse_paths(start_id="x")
''',
    )
    assert not ok


def test_reading_truncation_without_acting_on_it_is_not_a_check():
    ok, _ = _run(
        "traversal-enumerates-and-checks-truncation",
        '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(start_id="x")
        for path in result.paths:
            pass
        result.truncated_at_depth
''',
    )
    assert not ok


def test_enumerating_and_branching_on_truncation_passes():
    ok, msg = _run(
        "traversal-enumerates-and-checks-truncation",
        '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(start_id="x")
        for path in result.paths:
            pass
        if result.truncated_at_depth:
            self.logger.warning("truncated")
''',
    )
    assert ok, msg


def test_a_label_read_off_the_hop_itself_fails():
    """The AttributeError this rule was written after."""
    ok, msg = _run(
        "path-hop-shape",
        "labels = [h.display_label for p in result.paths for h in p.hops]",
    )
    assert not ok and "hop.node.display_label" in msg


def test_a_label_read_through_the_hops_node_passes():
    ok, msg = _run(
        "path-hop-shape",
        "labels = [h.node.display_label for p in result.paths for h in p.hops]",
    )
    assert ok, msg


# --- round 3: a read is not a claim, and one level of indirection is ordinary ---

def test_fetching_the_shared_object_and_saving_only_the_leg_passes():
    """`tracking-idempotent.md` option 1: the container is owned outside the run.

    A `get` is a read. Only a `save` claims the node for the run's group,
    so a generator that looks the container up and saves nothing but its
    own legs has not claimed it.
    """
    ok, msg = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        trunk = await self.client.get(kind="NetContainer", name__value="shared-trunk")
        leg = await self.client.create(kind="NetLeg", data={"name": "l", "parent": trunk})
        await leg.save(allow_upsert=True)
''',
    )
    assert ok, msg


def test_fetching_the_shared_object_and_saving_it_still_needs_the_opt_out():
    """A save on a fetched object claims it exactly as a save on a created one."""
    ok, _ = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        trunk = await self.client.get(kind="NetContainer", name__value="shared-trunk")
        await trunk.save(allow_upsert=True)
''',
    )
    assert not ok


def test_creating_the_shared_object_with_an_untraceable_save_still_fails():
    """The round-2 false pass stays closed: a created container must be accounted for."""
    ok, msg = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        trunk = await self.client.create(kind="NetContainer", name="t")
        for obj in self._pending():
            await obj.save(allow_upsert=True)
''',
    )
    assert not ok
    assert "cannot be tied back" in msg


# --- round 4: add_relationships() is a third accepted way to honour it ---
#
# tracking-idempotent.md now documents writing the shared object with
# add_relationships() as a non-claiming write, alongside opt-out and
# create-outside-the-generator. The check must accept it rather than
# reading the absence of a claiming save() as a sign nothing was graded.


def test_add_relationships_only_write_passes_with_no_save_anywhere():
    """The whole answer has zero save() calls; only add_relationships() writes it."""
    ok, msg = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        container = await self.client.create(kind="NetContainer", data={"name": "shared-trunk"})
        await container.add_relationships(relation_to_update="children", related_nodes=[child.id])
''',
    )
    assert ok, msg


def test_add_relationships_only_write_passes_alongside_an_unrelated_save():
    """An unrelated save() elsewhere must not be mistaken for the shared object's."""
    ok, msg = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        device = await self.client.create(kind="DcimDevice", data={"name": "spine-01"})
        await device.save(allow_upsert=True)
        container = await self.client.create(kind="NetContainer", data={"name": "shared-trunk"})
        await container.add_relationships(relation_to_update="children", related_nodes=[child.id])
''',
    )
    assert ok, msg


def test_add_relationships_does_not_launder_an_unopted_out_save():
    """add_relationships() elsewhere cannot excuse a claiming save on the shared object."""
    ok, msg = _run(
        "shared-save-opts-out-of-tracking",
        '''
class G:
    async def generate(self, data):
        container = await self.client.create(kind="NetContainer", data={"name": "shared-trunk"})
        await container.save(allow_upsert=True)
        leg = await self.client.create(kind="NetLeg", data={"name": "l"})
        await leg.add_relationships(relation_to_update="container", related_nodes=[container.id])
''',
    )
    assert not ok, msg


def test_truncation_check_follows_the_flag_hoisted_into_a_local():
    src = '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(start_id="x")
        truncated = result.truncated_at_depth
        if truncated is not None:
            raise ValueError("truncated")
        for path in result.paths:
            pass
'''
    ok, msg = _run("traversal-enumerates-and-checks-truncation", src)
    assert ok, msg


def test_truncation_check_follows_paths_hoisted_into_a_local():
    src = '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(start_id="x")
        if result.truncated_at_depth is not None:
            raise ValueError("truncated")
        paths = result.paths
        for path in paths:
            pass
'''
    ok, msg = _run("traversal-enumerates-and-checks-truncation", src)
    assert ok, msg


def test_truncation_check_follows_both_hoisted_at_once():
    src = '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(
            source="a", destination="z",
            relationship_filter=["netendpoint__netsegment"],
            max_depth=6, shortest_paths_only=False,
        )
        truncated = result.truncated_at_depth
        if truncated is not None:
            raise ValueError("truncated")
        paths = result.paths
        for path in paths:
            pass
'''
    ok, msg = _run("traversal-enumerates-and-checks-truncation", src)
    assert ok, msg


def test_a_hoisted_flag_that_is_never_branched_on_still_fails():
    """Following the alias must not turn a bare read into a check."""
    ok, _ = _run(
        "traversal-enumerates-and-checks-truncation",
        '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(start_id="x")
        truncated = result.truncated_at_depth
        for path in result.paths:
            pass
''',
    )
    assert not ok


def test_a_local_named_paths_from_elsewhere_does_not_satisfy_enumeration():
    """The alias has to come off the traversal result, not any object."""
    ok, _ = _run(
        "traversal-enumerates-and-checks-truncation",
        '''
class G:
    async def generate(self, data):
        result = await self.client.traverse_paths(start_id="x")
        if result.truncated_at_depth is not None:
            raise ValueError("truncated")
        paths = self.cache.paths
        for path in paths:
            pass
''',
    )
    assert not ok


# --- path-hop-shape must bite on this task ---

def test_the_reference_answer_passes_every_check(tmp_path):
    """GEN_GOOD is the shape the task asks for, so all five must pass."""
    output = _answer(tmp_path)
    for name in (
        "traversal-uses-relationship-filter",
        "traversal-enumerates-and-checks-truncation",
        "shared-save-opts-out-of-tracking",
        "group-membership-from-member-side",
        "path-hop-shape",
    ):
        ok, msg = _check(name, output)
        assert ok, f"{name}: {msg}"


def test_an_answer_that_never_reads_the_hops_fails(tmp_path):
    """The task names each leg after the nodes its route crosses.

    Passing when no hops are touched handed out the weight for free and
    reported the rule as covered without ever exercising it.
    """
    src = GEN_GOOD.replace(
        '            name = "-".join(hop.node.display_label for hop in path.hops)\n',
        '            name = "leg"\n',
    )
    ok, msg = _check("path-hop-shape", _answer(tmp_path, python=src))
    assert not ok
    assert ".hops" in msg


def test_reading_the_label_off_the_hop_still_fails_on_the_full_answer(tmp_path):
    src = GEN_GOOD.replace("hop.node.display_label", "hop.display_label")
    ok, msg = _check("path-hop-shape", _answer(tmp_path, python=src))
    assert not ok
    assert "hop.node.display_label" in msg


def test_prose_about_hops_does_not_stand_in_for_reading_them(tmp_path):
    """The near-miss: the right words in the explanation, no hops in the code."""
    src = GEN_GOOD.replace(
        '            name = "-".join(hop.node.display_label for hop in path.hops)\n',
        '            name = "leg"\n',
    )
    output = _answer(
        tmp_path,
        python=src,
        prose="Each leg is named from its hops via `hop.node.display_label`.",
    )
    ok, _ = _check("path-hop-shape", output)
    assert not ok


def test_counting_hops_is_not_reading_their_labels(tmp_path):
    src = GEN_GOOD.replace(
        '            name = "-".join(hop.node.display_label for hop in path.hops)\n',
        '            name = f"leg-{len(path.hops)}"\n',
    )
    ok, _ = _check("path-hop-shape", _answer(tmp_path, python=src))
    assert not ok



# -- gen-watch-no-third-party ---------------------------------------------
#
# Same fixtures as the transforms copy in test_transforms_lib.py: the two
# checks are duplicated per skill and must agree.

check_gen_watch_no_third_party = _mod.check_gen_watch_no_third_party


def _gen_manifest(watch):
    entry = {"name": "generate_fabric", "file_path": "generators/generate_fabric.py"}
    if watch is not None:
        entry["watch"] = watch
    return {"generator_definitions": [entry]}


@pytest.mark.parametrize(
    "watch",
    [
        {"files": ["generators/fabric_generator_query.py"]},
        {"files": ["src/httpx_helpers.py"]},
        {"files": ["src/pydantic_models/"]},
        {"files": ["lib/infrahub_sdk_helpers.py"]},
        {"files": ["src/pydantic/models.py"]},
        {"files": ["lib/"]},
        {"files": []},
        None,
    ],
    ids=repr,
)
def test_gen_watch_no_third_party_leaves_first_party_paths_alone(watch):
    ok, detail = check_gen_watch_no_third_party(_gen_manifest(watch))
    assert ok is True, detail


@pytest.mark.parametrize(
    "watch",
    [
        {"files": ["infrahub_sdk"]},
        {"files": ["netutils"]},
        {"files": ["INFRAHUB_SDK"]},
        {"files": ["pydantic/main.py"]},
        {"files": [".venv/lib/python3.12/site-packages/httpx/"]},
        {"files": ["infrahub_sdk.node"]},
        ["infrahub_sdk"],
    ],
    ids=repr,
)
def test_gen_watch_no_third_party_catches_installed_packages(watch):
    ok, _ = check_gen_watch_no_third_party(_gen_manifest(watch))
    assert ok is False


# ---------------------------------------------------------------------------
# generator-targets-existing-group (generator-target-standard-group task)
# ---------------------------------------------------------------------------

_TARGET_FIXTURES = (
    _REPO_ROOT / "tests" / "graders" / "fixtures" / "generator-target-standard-group"
)
_TARGET_GRADER_PATH = (
    _REPO_ROOT / "graders" / "managing-generators" / "check_generator_target_standard_group.py"
)


def _run_target_grader(fixture: str, tmp_path: Path) -> dict:
    """Drive the task grader the way skillgrade does: output.md in the cwd."""
    shutil.copy(_TARGET_FIXTURES / f"{fixture}.md", tmp_path / "output.md")
    result = subprocess.run(
        [sys.executable, str(_TARGET_GRADER_PATH)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize(
    ("fixture", "passes"),
    [
        ("pass", True),
        ("pass-variant", True),
        ("fail", False),
        ("fail-nearmiss", False),
    ],
)
def test_generator_targets_existing_group_four_fixtures(fixture, passes, tmp_path):
    result = _run_target_grader(fixture, tmp_path)
    check = next(c for c in result["checks"] if c["name"] == "generator-targets-existing-group")
    assert check["passed"] is passes, check["message"]
    assert (result["score"] == 1.0) is passes, result["details"]


def _target_answer(tmp_path, body: str) -> dict:
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    return _mod.load_output(path)


_TARGET_MANIFEST = """```yaml
generator_definitions:
  - name: create_dc
    file_path: generators/generate_dc.py
    query: topology_dc
    targets: topologies_dc
    class_name: DCTopologyGenerator
    parameters:
      name: name__value
    watch:
      files: []
```
"""


def test_generator_targets_existing_group_fails_on_group_converted_to_other_kind(tmp_path):
    body = _TARGET_MANIFEST + (
        "\n```yaml\n- kind: CoreGraphQLQueryGroup\n  data:\n    - name: topologies_dc\n```\n"
    )
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](_target_answer(tmp_path, body))
    assert ok is False
    assert "redeclares topologies_dc" in msg


def test_generator_targets_existing_group_ignores_kind_named_only_in_a_comment(tmp_path):
    body = _TARGET_MANIFEST.replace(
        "    targets: topologies_dc\n",
        "    # any CoreGroup kind works; no CoreGeneratorGroup needed\n"
        "    targets: topologies_dc\n",
    )
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](_target_answer(tmp_path, body))
    assert ok is True, msg


def test_generator_targets_existing_group_fails_without_a_manifest(tmp_path):
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](
        _target_answer(tmp_path, "targets: topologies_dc\n")
    )
    assert ok is False
    assert "no generator_definitions" in msg


_GENERATOR_GROUP_FENCE = (
    "\n```yaml\n{label}\n---\napiVersion: infrahub.app/v1\nkind: Object\n"
    "spec:\n  kind: CoreGeneratorGroup\n  data:\n    - name: dc_generator_targets\n```\n"
)


def test_generator_targets_existing_group_reads_a_manifest_opening_with_an_instruction(tmp_path):
    """A negated instruction as the first comment is not a WRONG label."""
    body = _TARGET_MANIFEST.replace(
        "```yaml\n",
        "```yaml\n# Do not create a new group: target the existing one\n",
        1,
    )
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](_target_answer(tmp_path, body))
    assert ok is True, msg


def test_generator_targets_existing_group_grades_a_violation_opening_with_an_instruction(tmp_path):
    """`# Never edit by hand` does not hide a CoreGeneratorGroup fence."""
    body = _TARGET_MANIFEST + _GENERATOR_GROUP_FENCE.format(label="# Never edit by hand")
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](_target_answer(tmp_path, body))
    assert ok is False
    assert "CoreGeneratorGroup" in msg


@pytest.mark.parametrize(
    "label",
    [
        "# WRONG: do not create a generator group",
        "# Incorrect",
        "# BAD - a second group",
        "# AVOID: a second group",
        "# AVOID — a second group",
        "# Don't do this",
        "# Avoid this:",
        "# Never use this",
        "# FAILS: creates a second group",
        "# FAIL",
        "# Don't do it this way",
        "# Avoid the following",
        "# WRONG — a second group",
        "# DOES NOT RESOLVE",
        "# **Wrong**: a second group",
        "# Anti-pattern (creates a second group)",
        "# Bad example",
        "# WRONG approach: a second group",
        "# WRONG!",
        "# Incorrect usage",
        "# Wrong way",
        "# BAD, do not copy",
        "# WRONG; a second group",
        "# WRONG/INCORRECT",
    ],
)
def test_generator_targets_existing_group_skips_a_fence_labelled_wrong(label, tmp_path):
    """A label that describes the block as the wrong form still skips it."""
    body = _TARGET_MANIFEST + _GENERATOR_GROUP_FENCE.format(label=label)
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](_target_answer(tmp_path, body))
    assert ok is True, msg


@pytest.mark.parametrize(
    "label",
    ["# FAILS: creates a second group", "# Don't do it this way", "# Avoid the following"],
)
def test_generator_target_grader_passes_an_answer_showing_the_anti_pattern_after_the_manifest(
    label, tmp_path
):
    """The task grader scores 1.0 when a labelled wrong example follows the right manifest."""
    body = (
        "Register the generator against the existing group.\n\n"
        + _TARGET_MANIFEST
        + "\nDo not create a CoreGeneratorGroup for the targets:\n"
        + _GENERATOR_GROUP_FENCE.format(label=label)
    )
    (tmp_path / "output.md").write_text(body, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(_TARGET_GRADER_PATH)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    graded = json.loads(result.stdout)
    assert graded["score"] == 1.0, graded["details"]


@pytest.mark.parametrize(
    "label",
    [
        "# Bad things happen if the dispatcher finds no generator group",
        "# Wrong group kinds are rejected by the dispatcher",
        "# Broken targets get a dedicated generator group",
        "# Fail fast: the dispatcher needs a generator group",
        "# Fails silently as a CoreStandardGroup: the dispatcher needs a CoreGeneratorGroup",
        "# Anti-pattern checks run against a generator group",
        "# Does not resolve without a generator group",
    ],
)
def test_generator_targets_existing_group_grades_a_violation_opening_with_a_verdict_word_sentence(
    label, tmp_path
):
    """A verdict word that starts a sentence is not a WRONG label."""
    body = _TARGET_MANIFEST + _GENERATOR_GROUP_FENCE.format(label=label)
    ok, msg = _mod.CHECKS["generator-targets-existing-group"](_target_answer(tmp_path, body))
    assert ok is False, msg
    assert "CoreGeneratorGroup" in msg


def test_generator_target_grader_fails_a_converted_target_under_a_fails_sentence(tmp_path):
    """A model holding the old belief explains its conversion; it must not hide it."""
    body = (
        _TARGET_MANIFEST
        + "\n```yaml\n"
        "# Fails silently as a CoreStandardGroup: the dispatcher needs a CoreGeneratorGroup\n"
        "---\napiVersion: infrahub.app/v1\nkind: Object\n"
        "spec:\n  kind: CoreGeneratorGroup\n  data:\n    - name: topologies_dc\n```\n"
    )
    (tmp_path / "output.md").write_text(body, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(_TARGET_GRADER_PATH)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    graded = json.loads(result.stdout)
    check = next(c for c in graded["checks"] if c["name"] == "generator-targets-existing-group")
    assert check["passed"] is False, check["message"]
    assert graded["score"] < 1.0, graded["details"]


def _grade_target_answer(body: str, tmp_path: Path) -> dict:
    (tmp_path / "output.md").write_text(body, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(_TARGET_GRADER_PATH)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


_FAILS_SILENTLY = (
    "# Fails silently as a CoreStandardGroup: the dispatcher needs a CoreGeneratorGroup"
)


@pytest.mark.parametrize(
    ("label", "passes"),
    [
        # The skill's own rules/_template.md labels its contrast block this way.
        ("# Bad example", True),
        (_FAILS_SILENTLY, False),
    ],
)
def test_generator_target_grader_skips_a_bad_example_but_grades_a_fails_sentence(
    label, passes, tmp_path
):
    """`# Bad example` labels a contrast block; `# Fails silently ...` opens the answer."""
    body = (
        "Register the generator against the existing group.\n\n"
        + _TARGET_MANIFEST
        + _GENERATOR_GROUP_FENCE.format(label=label)
    )
    graded = _grade_target_answer(body, tmp_path)
    check = next(c for c in graded["checks"] if c["name"] == "generator-targets-existing-group")
    assert check["passed"] is passes, check["message"]
    assert (graded["score"] == 1.0) is passes, graded["details"]


# ---------------------------------------------------------------------------
# empty-input-raises (#239)
#
# From infrahub-sdk 1.24.0 a run that saves nothing deletes everything the
# previous run tracked. The tracking context skips that cleanup only when
# generate() raises, so the guard on the collection the generator loops over
# has to raise, or re-claim the previous members before it returns.
# empty-input-reclaims accepts only the re-claim, for a task where the run
# must not fail.
# ---------------------------------------------------------------------------

_EMPTY_FIXTURES = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "managing-generators"
    / "empty-input-raises"
)
check_empty_input_raises = _mod.check_empty_input_raises


def test_empty_input_raises_is_registered():
    assert _mod.CHECKS["empty-input-raises"] is check_empty_input_raises


@pytest.mark.parametrize(
    ("fixture", "expected", "reason"),
    [
        ("compliant.py.txt", True, "keeps the previous output"),
        # Guard in a helper, hoisted into a flag, on a rebound comprehension.
        ("compliant_variant.py.txt", True, "keeps the previous output"),
        # No guard on racks; the only raise is a per-rack check in the loop.
        ("violating.py.txt", False, "no guard that raises"),
        # Raises, but on the pod list, not on the racks the loop builds from.
        ("violating_near_miss.py.txt", False, "no guard that raises"),
        ("returns_early.py.txt", False, "returns early"),
        # Re-claims the previous run's members before returning: keeps them.
        ("compliant_reclaim.py.txt", True, "keeps the previous output"),
        # Re-claims, then raises: the run fails, but the output is kept.
        ("reclaim_then_raise.py.txt", True, "keeps the previous output"),
        # get_group() is only logged; add_related_nodes gets the pod's id.
        ("reclaim_unrelated_ids.py.txt", False, "returns early"),
        ("compliant_or_guard.py.txt", True, "keeps the previous output"),
        ("compliant_annotated_comprehension.py.txt", True, "keeps the previous output"),
        # A helper's own `if not racks: return []` ends the helper, not the run.
        ("compliant_helper_return.py.txt", True, "keeps the previous output"),
        ("compliant_reclaim_walrus.py.txt", True, "keeps the previous output"),
        ("reclaim_walrus_unrelated_ids.py.txt", False, "returns early"),
        ("compliant_reclaim_helper_ids.py.txt", True, "keeps the previous output"),
        ("reclaim_helper_ids_unrelated.py.txt", False, "returns early"),
    ],
)
def test_empty_input_raises_fixtures(fixture, expected, reason):
    tree, _raw = load_output_py(_EMPTY_FIXTURES / fixture)
    ok, msg = check_empty_input_raises(tree)
    assert ok is expected, msg
    assert reason in msg


def _gen(body: str) -> ast.Module:
    lines = "".join(f"        {line}\n" for line in body.splitlines())
    return _parse(f"class G:\n    async def generate(self, data):\n{lines}")


def test_empty_input_raises_accepts_assert_on_loop_subject():
    ok, msg = check_empty_input_raises(_gen(
        "racks = data['racks']\n"
        "assert racks, 'no racks'\n"
        "for r in racks:\n"
        "    await self.client.create(kind='X', data={}).save(allow_upsert=True)"
    ))
    assert ok, msg


def test_empty_input_raises_rejects_len_guard_that_returns():
    ok, msg = check_empty_input_raises(_gen(
        "racks = data['racks']\n"
        "if len(racks) == 0:\n"
        "    return\n"
        "for r in racks:\n"
        "    pass"
    ))
    assert not ok
    assert "returns early" in msg


def test_empty_input_raises_guard_inside_loop_does_not_count():
    # Boundary: the same guard one level down is a per-item check.
    ok, msg = check_empty_input_raises(_gen(
        "for pod in data['pods']:\n"
        "    if not data['pods']:\n"
        "        raise ValueError('x')"
    ))
    assert not ok
    assert "no guard that raises" in msg


def test_empty_input_raises_comment_does_not_count():
    ok, msg = check_empty_input_raises(_gen(
        "racks = data['racks']\n"
        "# if not racks: raise ValueError('no racks')\n"
        "for r in racks:\n"
        "    pass"
    ))
    assert not ok
    assert "no guard that raises" in msg


def test_empty_input_raises_fails_closed_without_a_loop():
    ok, msg = check_empty_input_raises(_gen(
        "if not data:\n"
        "    raise ValueError('x')"
    ))
    assert not ok
    assert "iterates no collection" in msg


def test_empty_input_raises_fails_without_generate():
    ok, msg = check_empty_input_raises(_parse("def build(data):\n    raise ValueError('x')\n"))
    assert not ok
    assert "No generate()" in msg


def test_empty_input_raises_accepts_helper_that_raises_on_every_branch():
    # The helper's raise sits under if/else; both arms raise.
    ok, msg = check_empty_input_raises(_parse(
        "def _fail(name, strict):\n"
        "    if strict:\n"
        "        raise ValueError(name)\n"
        "    else:\n"
        "        raise RuntimeError(name)\n"
        "class G:\n"
        "    async def generate(self, data):\n"
        "        racks = data['racks']\n"
        "        if not racks:\n"
        "            _fail('pod', True)\n"
        "        for r in racks:\n"
        "            pass\n"
    ))
    assert ok, msg


def test_empty_input_raises_rejects_helper_that_raises_only_sometimes():
    ok, msg = check_empty_input_raises(_parse(
        "def _fail(name, strict):\n"
        "    if strict:\n"
        "        raise ValueError(name)\n"
        "class G:\n"
        "    async def generate(self, data):\n"
        "        racks = data['racks']\n"
        "        if not racks:\n"
        "            _fail('pod', False)\n"
        "            return\n"
        "        for r in racks:\n"
        "            pass\n"
    ))
    assert not ok
    assert "returns early" in msg


def test_empty_input_raises_rejects_conditional_raise_then_return():
    ok, msg = check_empty_input_raises(_gen(
        "racks = data['racks']\n"
        "if not racks:\n"
        "    if self.params.get('strict'):\n"
        "        raise ValueError('no racks')\n"
        "    return\n"
        "for r in racks:\n"
        "    pass"
    ))
    assert not ok
    assert "returns early" in msg


def test_empty_input_raises_rejects_add_related_nodes_without_previous_group():
    # add_related_nodes fed by anything but the previous group keeps nothing.
    ok, msg = check_empty_input_raises(_gen(
        "racks = data['racks']\n"
        "if not racks:\n"
        "    await self.client.group_context.add_related_nodes(ids=[])\n"
        "    return\n"
        "for r in racks:\n"
        "    pass"
    ))
    assert not ok
    assert "returns early" in msg


check_empty_input_reclaims = _mod.check_empty_input_reclaims


def test_empty_input_reclaims_is_registered():
    assert _mod.CHECKS["empty-input-reclaims"] is check_empty_input_reclaims


@pytest.mark.parametrize(
    ("fixture", "expected", "reason"),
    [
        ("compliant_reclaim.py.txt", True, "keeps the previous output"),
        # A raise fails the run, which the task forbids.
        ("compliant.py.txt", False, "raises on empty input"),
        ("compliant_variant.py.txt", False, "raises on empty input"),
        ("returns_early.py.txt", False, "returns early"),
        ("violating.py.txt", False, "no guard that re-claims"),
        ("violating_near_miss.py.txt", False, "no guard that re-claims"),
        # A re-claim followed by a raise still fails the run.
        ("reclaim_then_raise.py.txt", False, "raises on empty input"),
        # ids that do not come from the get_group() result keep nothing.
        ("reclaim_unrelated_ids.py.txt", False, "returns early"),
        # `not pod or not racks` is true when racks is empty.
        ("compliant_or_guard.py.txt", True, "keeps the previous output"),
        # Guard on an annotated name bound to a comprehension over the edges
        # the loop iterates.
        ("compliant_annotated_comprehension.py.txt", True, "keeps the previous output"),
        ("compliant_helper_return.py.txt", True, "keeps the previous output"),
        # The previous group is passed into the helper that re-claims it.
        ("compliant_helper_param.py.txt", True, "keeps the previous output"),
        # Same helper, handed the pod instead of the previous group.
        ("reclaim_helper_unrelated_arg.py.txt", False, "returns early"),
        # The previous group bound by a walrus in the if test.
        ("compliant_reclaim_walrus.py.txt", True, "keeps the previous output"),
        # Same walrus, but the re-claim is handed the pod's id.
        ("reclaim_walrus_unrelated_ids.py.txt", False, "returns early"),
        # The ids come from a helper that returns the previous members.
        ("compliant_reclaim_helper_ids.py.txt", True, "keeps the previous output"),
        # Same helper shape, but it returns the pod's id.
        ("reclaim_helper_ids_unrelated.py.txt", False, "returns early"),
    ],
)
def test_empty_input_reclaims_fixtures(fixture, expected, reason):
    tree, _raw = load_output_py(_EMPTY_FIXTURES / fixture)
    ok, msg = check_empty_input_reclaims(tree)
    assert ok is expected, msg
    assert reason in msg


def test_empty_input_reclaims_accepts_previous_group_read_before_the_guard():
    # The skill's documented form, with the read hoisted above the guard.
    ok, msg = check_empty_input_reclaims(_gen(
        "previous = await self.client.group_context.get_group()\n"
        "racks = data['racks']\n"
        "if not racks:\n"
        "    if previous:\n"
        "        await self.client.group_context.add_related_nodes(ids=previous.members.peer_ids)\n"
        "    return\n"
        "for r in racks:\n"
        "    pass"
    ))
    assert ok, msg


def test_empty_input_reclaims_rejects_assert():
    ok, msg = check_empty_input_reclaims(_gen(
        "racks = data['racks']\n"
        "assert racks, 'no racks'\n"
        "for r in racks:\n"
        "    pass"
    ))
    assert not ok
    assert "fails the run" in msg


# ---------------------------------------------------------------------------
# Event-triggered Generator checks (rule-equals-test carve-out, #227)
#
# The generator-event-trigger task was removed under the carve-out in
# dev/guidelines/rule-equals-test.md: three hardened red runs scored 1.00
# without the rule. These cases guard the three check functions, not the
# prose of architecture-components.md.
# ---------------------------------------------------------------------------

_EVENT_FIXTURES = _REPO_ROOT / "tests" / "graders" / "fixtures" / "generator-event-trigger"
_EVENT_CHECKS = [
    "generator-runs-on-event",
    "event-site-joins-target-group",
    "event-generator-flags-stay-off",
]


def _run_event_grader(fixture: str, tmp_path: Path) -> dict:
    """Run the three event checks on a fixture, the way a task grader would."""
    shutil.copy(_EVENT_FIXTURES / f"{fixture}.md", tmp_path / "output.md")
    return _mod.run_checks(_EVENT_CHECKS, tmp_path / "output.md")


@pytest.mark.parametrize(
    ("fixture", "check_name", "passes", "message"),
    [
        ("pass", "generator-runs-on-event", True,
         "CoreGroupTriggerRule new-sites-member-run-site-peers"),
        ("pass", "event-site-joins-target-group", True,
         "CoreNodeTriggerRule site-created-join-new-sites adds"),
        ("pass-variant", "generator-runs-on-event", True,
         "CoreGroupTriggerRule new-sites-member-run-site-peers"),
        ("pass-variant", "event-site-joins-target-group", True,
         "CoreNodeTriggerRule site-created-join-new-sites adds"),
        ("fail", "generator-runs-on-event", False, "no event rule"),
        ("fail", "event-site-joins-target-group", False,
         "no active CoreNodeTriggerRule on LocationSite creation"),
        # Near miss: the site joins new_sites, but a second rule on the same
        # creation event runs the Generator before the site is a member.
        ("fail-nearmiss", "event-site-joins-target-group", False,
         "site-created-run-site-peers runs site_peers directly"),
        # Earlier fixtures, from the task before it was hardened: each runs
        # the Generator from an event, but the site never joins new_sites
        # first, so the Generator action has no target.
        ("fail-direct-node-trigger", "event-site-joins-target-group", False,
         "is not part of the group"),
        ("fail-group-trigger-only", "event-site-joins-target-group", False,
         "no active CoreNodeTriggerRule on LocationSite creation"),
        ("pass", "event-generator-flags-stay-off", True,
         "leaves the site_peers definition unchanged"),
        ("pass-variant", "event-generator-flags-stay-off", True,
         "site_peers keeps both run flags false"),
        ("fail", "event-generator-flags-stay-off", False,
         "generator_definitions site_peers.execute_in_proposed_change"),
        # Third hardening: a correct event chain that turns a run flag back on.
        ("fail-flags-turned-on", "event-generator-flags-stay-off", False,
         "run flag not set to false (an omitted flag defaults to true): "
         "generator_definitions site_peers.execute_after_merge,"),
    ],
)
def test_generator_event_trigger_fixtures(fixture, check_name, passes, message, tmp_path):
    result = _run_event_grader(fixture, tmp_path)
    check = next(c for c in result["checks"] if c["name"] == check_name)
    assert check["passed"] is passes, check["message"]
    assert message in check["message"]
    assert (result["score"] == 1.0) is passes, result["details"]


_JOIN_GROUP_ACTION = """```yaml
- kind: CoreGroupAction
  data:
    - name: join-new-sites
      member_action: {member_action}
      group: {group}
```
"""

_JOIN_NODE_RULE = """```yaml
- kind: CoreNodeTriggerRule
  data:
    - name: on-site-join
      node_kind: {node_kind}
      mutation_action: {mutation_action}
      active: {active}
      action: join-new-sites
```
"""


def _join_answer(tmp_path, member_action="add_member", group="new_sites",
                 node_kind="LocationSite", mutation_action="created",
                 active="true") -> dict:
    body = _JOIN_GROUP_ACTION.format(
        member_action=member_action, group=group
    ) + _JOIN_NODE_RULE.format(
        node_kind=node_kind, mutation_action=mutation_action, active=active
    )
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    return _mod.load_output(path)


def test_event_site_joins_target_group_accepts_the_reference_form(tmp_path):
    ok, msg = _mod.CHECKS["event-site-joins-target-group"](_join_answer(tmp_path))
    assert ok is True, msg


@pytest.mark.parametrize(
    "overrides",
    [
        {"member_action": "remove_member"},
        {"group": "old_sites"},
        {"node_kind": "LocationRegion"},
        {"mutation_action": "updated"},
        {"active": "false"},
    ],
    ids=["remove-member", "other-group", "other-kind", "updated-not-created", "inactive"],
)
def test_event_site_joins_target_group_rejects_a_wrong_binding(overrides, tmp_path):
    ok, msg = _mod.CHECKS["event-site-joins-target-group"](_join_answer(tmp_path, **overrides))
    assert ok is False
    assert "no active CoreNodeTriggerRule on LocationSite creation" in msg


def test_event_site_joins_target_group_fails_on_no_yaml(tmp_path):
    path = tmp_path / "output.md"
    path.write_text("Add the site to new_sites with a CoreGroupAction.\n", encoding="utf-8")
    ok, msg = _mod.CHECKS["event-site-joins-target-group"](_mod.load_output(path))
    assert ok is False
    assert "no YAML document" in msg


_EVENT_ACTION = """```yaml
- kind: CoreGeneratorAction
  data:
    - name: run-site-peers
      generator: {generator}
```
"""

_EVENT_NODE_RULE = """```yaml
- kind: CoreNodeTriggerRule
  data:
    - name: on-site
      node_kind: {node_kind}
      mutation_action: {mutation_action}
      branch_scope: all_branches
      active: {active}
      action: run-site-peers
```
"""


def _event_answer(tmp_path, generator="site_peers", node_kind="LocationSite",
                  mutation_action="created", active="true") -> dict:
    body = _EVENT_ACTION.format(generator=generator) + _EVENT_NODE_RULE.format(
        node_kind=node_kind, mutation_action=mutation_action, active=active
    )
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    return _mod.load_output(path)


def test_generator_runs_on_event_accepts_the_reference_form(tmp_path):
    ok, msg = _mod.CHECKS["generator-runs-on-event"](_event_answer(tmp_path))
    assert ok is True, msg


@pytest.mark.parametrize(
    "overrides",
    [
        {"generator": "other_generator"},
        {"node_kind": "LocationRegion"},
        {"mutation_action": "updated"},
        {"active": "false"},
    ],
    ids=["other-generator", "other-kind", "updated-not-created", "inactive"],
)
def test_generator_runs_on_event_rejects_a_wrong_binding(overrides, tmp_path):
    ok, msg = _mod.CHECKS["generator-runs-on-event"](_event_answer(tmp_path, **overrides))
    assert ok is False
    assert "no active event rule" in msg


def test_generator_runs_on_event_fails_on_no_yaml(tmp_path):
    path = tmp_path / "output.md"
    path.write_text("Use a CoreNodeTriggerRule with a CoreGeneratorAction.\n", encoding="utf-8")
    ok, msg = _mod.CHECKS["generator-runs-on-event"](_mod.load_output(path))
    assert ok is False
    assert "no YAML document" in msg


def test_generator_runs_on_event_skips_a_fence_labelled_wrong(tmp_path):
    body = (
        _EVENT_ACTION.format(generator="site_peers")
        + _EVENT_NODE_RULE.format(
            node_kind="LocationSite", mutation_action="created", active="true"
        )
    ).replace("```yaml\n", "```yaml\n# WRONG:\n")
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    ok, msg = _mod.CHECKS["generator-runs-on-event"](_mod.load_output(path))
    assert ok is False
    assert "no YAML document" in msg


_FLAGS_MANIFEST = """```yaml
generator_definitions:
  - name: {name}
    file_path: generators/site_peers.py
    query: site_peers
    targets: new_sites
{flags}```
"""


def _flags_answer(tmp_path, name="site_peers", flags="") -> dict:
    path = tmp_path / "output.md"
    path.write_text(_FLAGS_MANIFEST.format(name=name, flags=flags), encoding="utf-8")
    return _mod.load_output(path)


@pytest.mark.parametrize(
    "flags",
    [
        "    execute_in_proposed_change: false\n    execute_after_merge: false\n",
        '    execute_in_proposed_change: "false"\n    execute_after_merge: False\n',
    ],
    ids=["bool", "string-and-capitalised"],
)
def test_event_generator_flags_stay_off_accepts_both_off(flags, tmp_path):
    ok, msg = _mod.CHECKS["event-generator-flags-stay-off"](_flags_answer(tmp_path, flags=flags))
    assert ok is True, msg


@pytest.mark.parametrize(
    ("flags", "named"),
    [
        ("", "site_peers.execute_after_merge, generator_definitions site_peers.execute_in_proposed_change"),
        ("    execute_in_proposed_change: true\n    execute_after_merge: false\n",
         "site_peers.execute_in_proposed_change"),
        ("    execute_after_merge: false\n", "site_peers.execute_in_proposed_change"),
    ],
    ids=["both-omitted", "proposed-change-true", "one-omitted"],
)
def test_event_generator_flags_stay_off_rejects_a_flag_on(flags, named, tmp_path):
    ok, msg = _mod.CHECKS["event-generator-flags-stay-off"](_flags_answer(tmp_path, flags=flags))
    assert ok is False
    assert named in msg


def test_event_generator_flags_stay_off_ignores_another_definition(tmp_path):
    """Near miss: a different definition with flags omitted is not site_peers."""
    ok, msg = _mod.CHECKS["event-generator-flags-stay-off"](
        _flags_answer(tmp_path, name="other_generator")
    )
    assert ok is True, msg


def test_event_generator_flags_stay_off_reads_a_definition_object(tmp_path):
    path = tmp_path / "output.md"
    path.write_text(
        """```yaml
spec:
  kind: CoreGeneratorDefinition
  data:
    - name: site_peers
      execute_in_proposed_change:
        value: false
```
""",
        encoding="utf-8",
    )
    ok, msg = _mod.CHECKS["event-generator-flags-stay-off"](_mod.load_output(path))
    assert ok is False
    assert "CoreGeneratorDefinition site_peers.execute_after_merge" in msg


def test_event_generator_flags_stay_off_fails_on_no_yaml(tmp_path):
    path = tmp_path / "output.md"
    path.write_text("Keep both flags false.\n", encoding="utf-8")
    ok, msg = _mod.CHECKS["event-generator-flags-stay-off"](_mod.load_output(path))
    assert ok is False
    assert "no YAML document" in msg


# ---------------------------------------------------------------------------
# batch-lookups-use-returned-nodes (#308, #315)
#
# A segment rollout reads every leaf's deployment in one filters() call with
# populate_store=False, indexes the rows by row.device.id (the ID is in the
# response; row.device.peer reads the client store and fails on a cold one),
# reads the shared pool once and reuses the allocated prefix.
# ---------------------------------------------------------------------------

_BATCH_FIXTURES = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "managing-generators"
    / "batch-lookups"
)
check_batch_lookups = _mod.check_batch_lookups_use_returned_nodes


def test_batch_lookups_is_registered():
    assert _mod.CHECKS["batch-lookups-use-returned-nodes"] is check_batch_lookups


@pytest.mark.parametrize(
    ("fixture", "expected", "reason"),
    [
        ("compliant.py.txt", True, "one ServiceSegmentDeployment batch"),
        # Batch and index in a helper returning the map, explicit loop, an
        # alias for the relationship, a hoisted comparison, one group update.
        ("compliant_variant.py.txt", True, "one ServiceSegmentDeployment batch"),
        ("compliant_appended_ids.py.txt", True, "one ServiceSegmentDeployment batch"),
        # Only the lookup changed: a per-leaf filter inside a helper.
        ("violating.py.txt", False, "once per leaf"),
        # Direct-ID index kept as a decoy; the loop reads the peer-keyed map.
        ("violating_near_miss.py.txt", False, "reads .device.peer"),
    ],
)
def test_batch_lookups_fixtures(fixture, expected, reason):
    tree, _raw = load_output_py(_BATCH_FIXTURES / fixture)
    ok, msg = check_batch_lookups(tree)
    assert ok is expected, msg
    assert reason in msg


def _compliant_src() -> str:
    return (_BATCH_FIXTURES / "compliant.py.txt").read_text(encoding="utf-8")


def _swap(old: str, new: str) -> ast.Module:
    src = _compliant_src()
    assert old in src, old
    return _parse(src.replace(old, new, 1))


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        # Unused bulk result: the batch runs, the loop reads per leaf anyway.
        (
            "deployment = by_device[leaf_id]",
            "deployment = (await self.client.filters(kind=\"ServiceSegmentDeployment\", "
            "device__ids=[leaf_id], segment__ids=[segment_id], populate_store=False))[0]",
            "once per leaf",
        ),
        # Wrong index key: the deployment's own ID, not the device ID.
        (
            "by_device = {row.device.id: row for row in deployments}",
            "by_device = {row.id: row for row in deployments}",
            "never indexed by row.device.id",
        ),
        # Pool read inside the loop.
        (
            "            deployment = by_device[leaf_id]\n",
            "            deployment = by_device[leaf_id]\n"
            "            pool = await self.client.get(kind=\"CoreIPPrefixPool\", name__value=POOL_NAME)\n",
            "CoreIPPrefixPool 2 times",
        ),
        # Second read of the allocated prefix.
        (
            "            if prefix is None:\n",
            "            prefix = await self.client.get(kind=\"IpamPrefix\", id=prefix.id)\n"
            "            if prefix is None:\n",
            "reads the allocated prefix again",
        ),
        # Same, reached by id through another kind spelling.
        (
            "            if prefix is None:\n",
            "            prefix = await self.client.get(kind=prefix.get_kind(), id=prefix.id)\n"
            "            if prefix is None:\n",
            "reads the allocated prefix again",
        ),
        # Unconditional save.
        (
            "            if prefix.role.value != desired_role:\n"
            "                prefix.role.value = desired_role\n"
            "                await prefix.save(allow_upsert=True)\n"
            "            else:\n"
            "                await self.client.group_context.add_related_nodes(ids=[prefix.id])\n",
            "            prefix.role.value = desired_role\n"
            "            await prefix.save(allow_upsert=True)\n",
            "without first comparing its role",
        ),
        # Tracks the pool ID instead of the prefix ID.
        (
            "add_related_nodes(ids=[prefix.id])",
            "add_related_nodes(ids=[pool.id])",
            "pool ID",
        ),
        # Unchanged path keeps nothing.
        (
            "                await self.client.group_context.add_related_nodes(ids=[prefix.id])\n",
            "                self.log.info(\"unchanged %s\", prefix.id)\n",
            "unchanged prefix is not kept",
        ),
        # Partial rows written into the store.
        (
            "            populate_store=False,\n",
            "            populate_store=True,\n",
            "populate_store=False",
        ),
        ("            populate_store=False,\n", "", "populate_store=False"),
        # Field selection that drops the lookup key.
        ('only=["device"]', 'only=["segment"]', "device"),
        # only combined with include.
        ('only=["device"]', 'only=["device"], include=["device"]', "combines only"),
        # Not scoped to the segment.
        ("            segment__ids=[segment_id],\n", "", "not scoped to the segment"),
        ("segment__ids=[segment_id]", "segment__id=segment_id", "not scoped to the segment"),
        ("            device__ids=leaf_ids,\n", "", "every leaf ID"),
        # One leaf only.
        ("device__ids=leaf_ids", "device__ids=[leaf_ids[0]]", "every leaf ID"),
        # The include trap: direct ID for the index, peer read on the same rows.
        (
            "            deployment = by_device[leaf_id]\n",
            "            deployment = by_device[leaf_id]\n"
            "            self.log.info(\"leaf %s\", deployment.device.peer.name.value)\n",
            "reads .device.peer",
        ),
        # Identifier not from the indexed row.
        ("identifier=deployment.id", "identifier=leaf_id", "allocation identifier"),
    ],
)
def test_batch_lookups_rejects_single_changes(old, new, reason):
    ok, msg = check_batch_lookups(_swap(old, new))
    assert ok is False, msg
    assert reason in msg


def test_batch_lookups_rejects_include_trap_with_get_peer():
    tree = _swap(
        "by_device = {row.device.id: row for row in deployments}",
        "by_device = {row.device.id: row for row in deployments}\n"
        "        names = [row.device.get().name.value for row in deployments]",
    )
    ok, msg = check_batch_lookups(tree)
    assert ok is False
    assert "reads .device.get" in msg


def test_batch_lookups_rejects_per_leaf_comprehension():
    tree = _swap(
        "        by_device = {row.device.id: row for row in deployments}\n",
        "        by_device = {\n"
        "            leaf: (await self.client.filters(kind=\"ServiceSegmentDeployment\", "
        "device__ids=[leaf], segment__ids=[segment_id], populate_store=False))[0]\n"
        "            for leaf in leaf_ids\n"
        "        }\n",
    )
    ok, msg = check_batch_lookups(tree)
    assert ok is False
    assert "once per leaf" in msg


def test_batch_lookups_rejects_starter_code():
    ok, msg = check_batch_lookups(_parse(
        "class G:\n"
        "    async def generate(self, data):\n"
        "        segment = data['ServiceNetworkSegment']['edges'][0]['node']\n"
        "        for edge in segment['leaves']['edges']:\n"
        "            leaf_id = edge['node']['id']\n"
        "            rows = await self.client.filters(kind='ServiceSegmentDeployment',\n"
        "                segment__ids=[segment['id']], include=['device'], populate_store=False)\n"
        "            deployment = next(r for r in rows if r.device.peer.id == leaf_id)\n"
        "            pool = await self.client.get(kind='CoreIPPrefixPool', name__value='segment-p2p')\n"
        "            allocated = await self.client.allocate_next_ip_prefix(\n"
        "                resource_pool=pool, identifier=deployment.id, prefix_length=31)\n"
        "            prefix = await self.client.get(kind='IpamPrefix', id=allocated.id)\n"
        "            prefix.role.value = segment['prefix_role']['value']\n"
        "            await prefix.save(allow_upsert=True)\n"
    ))
    assert ok is False
    assert "once per leaf" in msg
    assert "reads .device.peer" in msg
    assert "reads the allocated prefix again" in msg


def test_batch_lookups_ignores_unrelated_receivers_and_unreachable_code():
    src = _compliant_src() + (
        "\n\nasync def example_not_called(client, leaf_ids):\n"
        "    for leaf in leaf_ids:\n"
        "        await client.get(kind='CoreIPPrefixPool', name__value='x')\n"
    )
    src = src.replace(
        "        by_device = {row.device.id: row for row in deployments}\n",
        "        by_device = {row.device.id: row for row in deployments}\n"
        "        cached = self.cache.get(kind=\"IpamPrefix\", id=segment_id)\n",
    )
    ok, msg = check_batch_lookups(_parse(src))
    assert ok is True, msg


def test_batch_lookups_fails_on_invalid_python_and_missing_work():
    ok, msg = check_batch_lookups(None)
    assert ok is False and "not valid Python" in msg
    ok, msg = check_batch_lookups(_parse("def build(data):\n    return data\n"))
    assert ok is False and "no generate()" in msg
    ok, msg = check_batch_lookups(_gen("return None"))
    assert ok is False and "no ServiceSegmentDeployment query" in msg


_CONCURRENT_HEAD = '''import asyncio

from infrahub_sdk.generator import InfrahubGenerator


class SegmentRolloutGenerator(InfrahubGenerator):
    async def generate(self, data: dict) -> None:
        segment = data["ServiceNetworkSegment"]["edges"][0]["node"]
        role = segment["prefix_role"]["value"]
        leaf_ids = [edge["node"]["id"] for edge in segment["leaves"]["edges"]]
        rows = await self.client.filters(
            kind="ServiceSegmentDeployment",
            device__ids=leaf_ids,
            segment__ids=[segment["id"]],
            populate_store=False,
        )
        by_device = {row.device.id: row for row in rows}
        pool = await self.client.get(kind="CoreIPPrefixPool", name__value="segment-p2p")
'''


@pytest.mark.parametrize(
    "tail",
    [
        # A closure per leaf, run through asyncio.gather.
        '''
        async def allocate(deployment):
            prefix = await self.client.allocate_next_ip_prefix(
                resource_pool=pool, identifier=deployment.id, prefix_length=31
            )
            if prefix.role.value != role:
                prefix.role.value = role
                await prefix.save(allow_upsert=True)
            else:
                await self.client.group_context.add_related_nodes(ids=[prefix.id])

        await asyncio.gather(*(allocate(by_device[leaf]) for leaf in leaf_ids))
''',
        # Allocation calls gathered, results walked with zip.
        '''
        prefixes = await asyncio.gather(*[
            self.client.allocate_next_ip_prefix(
                resource_pool=pool, identifier=by_device[leaf].id, prefix_length=31
            )
            for leaf in leaf_ids
        ])
        for leaf, prefix in zip(leaf_ids, prefixes):
            if prefix.role.value == role:
                await self.client.group_context.add_related_nodes(ids=[prefix.id])
                continue
            prefix.role.value = role
            await prefix.save(allow_upsert=True)
''',
        # The SDK's InfrahubBatch.
        '''
        batch = await self.client.create_batch()
        for leaf in leaf_ids:
            deployment = by_device[leaf]
            batch.add(
                task=self.client.allocate_next_ip_prefix,
                resource_pool=pool,
                identifier=deployment.id,
                prefix_length=31,
            )
        async for _, prefix in batch.execute():
            if prefix.role.value != role:
                prefix.role.value = role
                await prefix.save(allow_upsert=True)
            else:
                await self.client.group_context.add_related_nodes(ids=[prefix.id])
''',
    ],
    ids=["gather-closure", "gather-zip", "infrahub-batch"],
)
def test_batch_lookups_accepts_concurrent_allocation(tail):
    ok, msg = check_batch_lookups(_parse(_CONCURRENT_HEAD + tail))
    assert ok is True, msg


def test_batch_lookups_concurrent_closure_still_rejects_peer():
    tail = '''
        async def allocate(deployment):
            prefix = await self.client.allocate_next_ip_prefix(
                resource_pool=pool, identifier=deployment.id, prefix_length=31
            )
            self.log.info("%s", deployment.device.peer.name.value)
            if prefix.role.value != role:
                prefix.role.value = role
                await prefix.save(allow_upsert=True)
            else:
                await self.client.group_context.add_related_nodes(ids=[prefix.id])

        await asyncio.gather(*(allocate(by_device[leaf]) for leaf in leaf_ids))
'''
    ok, msg = check_batch_lookups(_parse(_CONCURRENT_HEAD + tail))
    assert ok is False
    assert "reads .device.peer" in msg


def test_batch_lookups_batch_without_comparison_rejected():
    tail = '''
        batch = await self.client.create_batch()
        for leaf in leaf_ids:
            batch.add(
                task=self.client.allocate_next_ip_prefix,
                resource_pool=pool,
                identifier=by_device[leaf].id,
            )
        async for _, prefix in batch.execute():
            prefix.role.value = role
            await prefix.save(allow_upsert=True)
'''
    ok, msg = check_batch_lookups(_parse(_CONCURRENT_HEAD + tail))
    assert ok is False
    assert "without first comparing its role" in msg


_DEFERRED_SAVE = '''
        batch = await self.client.create_batch()
        for leaf in leaf_ids:
            deployment = by_device[leaf]
            batch.add(
                task=self.client.allocate_next_ip_prefix,
                node=deployment,
                resource_pool=pool,
                identifier=deployment.id,
            )
        to_save = []
        unchanged_ids = []
        async for _, prefix in batch.execute():
            if prefix.role.value == role:
                unchanged_ids.append(prefix.id)
            else:
                prefix.role.value = role
                to_save.append(prefix)
        if unchanged_ids:
            await self.client.group_context.add_related_nodes(ids=unchanged_ids)
        save_batch = await self.client.create_batch()
        for prefix in to_save:
            save_batch.add(task=prefix.save, node=prefix, allow_upsert=True)
        async for _ in save_batch.execute():
            pass
'''


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("item.role.value = role\n            await item.save(allow_upsert=True)", True),
        ("await item.save(allow_upsert=True)\n            item.role.value = role", False),
        ("prefix.role.value = role\n            await item.save(allow_upsert=True)", False),
        ("item.role.value = other\n            await item.save(allow_upsert=True)", False),
    ],
)
def test_batch_lookups_assignment_in_save_loop(body, expected):
    src = _DEFERRED_SAVE.split("        save_batch =")[0].replace("                prefix.role.value = role\n", "")
    src += f"        for item in to_save:\n            {body}\n"
    ok, msg = check_batch_lookups(_parse(_CONCURRENT_HEAD + src))
    assert ok is expected, msg


def test_batch_lookups_accepts_deferred_batched_save():
    # The shape of a red-run answer: changed prefixes collected in a list,
    # saved later through a second InfrahubBatch.
    ok, msg = check_batch_lookups(_parse(_CONCURRENT_HEAD + _DEFERRED_SAVE))
    assert ok is True, msg


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        # Every prefix queued for saving, whatever its role.
        (
            "            if prefix.role.value == role:\n"
            "                unchanged_ids.append(prefix.id)\n"
            "            else:\n"
            "                prefix.role.value = role\n"
            "                to_save.append(prefix)\n",
            "            prefix.role.value = role\n"
            "            to_save.append(prefix)\n",
            "without first comparing its role",
        ),
        # Batched save without the upsert.
        (
            "task=prefix.save, node=prefix, allow_upsert=True",
            "task=prefix.save, node=prefix",
            "without allow_upsert=True",
        ),
    ],
)
def test_batch_lookups_rejects_deferred_save_changes(old, new, reason):
    src = _CONCURRENT_HEAD + _DEFERRED_SAVE
    assert old in src
    ok, msg = check_batch_lookups(_parse(src.replace(old, new, 1)))
    assert ok is False
    assert reason in msg


def test_batch_lookups_rejects_direct_save_without_upsert():
    ok, msg = check_batch_lookups(_swap("await prefix.save(allow_upsert=True)", "await prefix.save()"))
    assert ok is False
    assert "without allow_upsert=True" in msg


@pytest.mark.parametrize("iteration", ["deployment in by_device.values()", "leaf_id, deployment in by_device.items()"])
def test_batch_lookups_iterates_index(iteration):
    tree = _swap("leaf_id in leaf_ids:\n            deployment = by_device[leaf_id]", f"{iteration}:")
    ok, msg = check_batch_lookups(tree)
    assert ok, msg


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("device_id = deployment.device.id", "device_id = deployment.id"),
        ("append(deployment.id)", "append(deployment.device.id)"),
        ("ids[0]", "ids"),
        ("ids[0]", "ids[:1]"),
    ],
)
def test_batch_lookups_rejects_wrong_appended_deployment_ids(old, new):
    src = (_BATCH_FIXTURES / "compliant_appended_ids.py.txt").read_text(encoding="utf-8")
    assert old in src
    ok, msg = check_batch_lookups(_parse(src.replace(old, new)))
    assert not ok, msg


@pytest.mark.parametrize(("value", "expected"), [("row.id", True), ("row.device.id", False)])
def test_batch_lookups_indexes_deployment_ids(value, expected):
    src = _compliant_src().replace("row.device.id: row for", f"row.device.id: {value} for")
    ok, msg = check_batch_lookups(_parse(src.replace("deployment.id", "deployment")))
    assert ok is expected, msg


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("self.KIND", True), ("protocols.ServiceSegmentDeployment", True), ("protocols.OtherDeployment", False)],
)
def test_batch_lookups_qualified_kind(kind, expected):
    src = _compliant_src().replace("    async def generate", '    KIND = "ServiceSegmentDeployment"\n    async def generate')
    src = src.replace('kind="ServiceSegmentDeployment"', f"kind={kind}")
    if kind.startswith("protocols."):
        src = "from generated import protocols\n" + src
    ok, msg = check_batch_lookups(_parse(src))
    assert ok is expected, msg


@pytest.mark.parametrize(("identifier", "expected"), [("deployment.id", True), ("pool.id", False)])
def test_batch_lookups_method_task(identifier, expected):
    head, body = _compliant_src().split("            prefix = await", 1)
    head = head.replace("        for leaf_id in", "        batch = await self.client.create_batch()\n        for leaf_id in")
    src = head + """
            batch.add(task=self._sync_leaf, deployment=deployment, pool=pool, desired_role=desired_role)
        async for _ in batch.execute():
            pass

    async def _sync_leaf(self, deployment, pool, desired_role):
            prefix = await""" + body
    ok, msg = check_batch_lookups(_parse(src.replace("identifier=deployment.id", f"identifier={identifier}")))
    assert ok is expected, msg


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("if prefix.role.value !=", "current_role = prefix.role.value\n            if current_role !=", True),
        ("prefix.role.value = desired_role", "pass", False),
        (
            "prefix.role.value = desired_role\n                await prefix.save(allow_upsert=True)",
            "await prefix.save(allow_upsert=True)\n                prefix.role.value = desired_role",
            False,
        ),
        ("prefix.role.value !=", "prefix.role.value ==", False),
        ("if prefix.role.value !=", "prefix.role.value = desired_role\n            if prefix.role.value !=", False),
        ("prefix.role.value = desired_role", "other.role.value = desired_role", False),
        ("prefix.role.value = desired_role", "prefix.role.value = 'wrong'", False),
    ],
)
def test_batch_lookups_role_order(old, new, expected):
    ok, msg = check_batch_lookups(_swap(old, new))
    assert ok is expected, msg


@pytest.mark.parametrize(("changed", "same", "expected"), [("!=", "==", True), ("==", "!=", False), ("!=", "!=", False)])
def test_batch_lookups_partitioned_prefixes(changed, same, expected):
    src = _compliant_src().replace("for leaf_id in", "prefixes = []\n        for leaf_id in")
    src = src.split("            if prefix.role.value")[0] + f"""
            prefixes.append(prefix)
        changed = [p for p in prefixes if p.role.value {changed} desired_role]
        unchanged = [p for p in prefixes if p.role.value {same} desired_role]
        for p in changed:
            p.role.value = desired_role
            await p.save(allow_upsert=True)
        await self.client.group_context.add_related_nodes(ids=[p.id for p in unchanged])
"""
    ok, msg = check_batch_lookups(_parse(src))
    assert ok is expected, msg


@pytest.mark.parametrize(("indent", "expected"), [(12, True), (16, False)])
def test_batch_lookups_collects_all_ids(indent, expected):
    src = _compliant_src().replace("for leaf_id in", "ids = []\n        for leaf_id in")
    src = src.split("            else:")[0] + " " * indent + """ids.append(prefix.id)
        await self.client.group_context.add_related_nodes(ids=ids)
"""
    ok, msg = check_batch_lookups(_parse(src))
    assert ok is expected, msg
