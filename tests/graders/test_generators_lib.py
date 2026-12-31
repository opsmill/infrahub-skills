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
# generator-update-matches (#307) and generator-definition-run (#309)
# ---------------------------------------------------------------------------

_FIXTURE_ROOT = _REPO_ROOT / "tests" / "graders" / "fixtures"
_GRADER_DIR = _REPO_ROOT / "graders" / "managing-generators"


def _run_task_grader(script: str, fixture: Path, output: str, tmp_path: Path) -> dict:
    """Drive a task grader the way skillgrade does: the answer file in the cwd."""
    shutil.copy(fixture, tmp_path / output)
    result = subprocess.run(
        [sys.executable, str(_GRADER_DIR / script)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize(
    ("fixture", "passes", "message"),
    [
        ("pass", True, "no unfiltered update rule reaches it"),
        ("pass-variant", True, "no unfiltered update rule reaches it"),
        ("fail-existing-hook", False, "fabric-all-updates"),
        # modification_type omitted defaults to added: removals never fire.
        ("fail", False, "for: interfaces removed"),
        # The spine match is linked to a rule of another action, so the
        # intended spine rule runs the Generator on every update.
        ("fail-nearmiss", False, "rule device-role-spine runs generate_fabric on every DcimDevice update"),
    ],
)
def test_generator_update_matches_four_fixtures(fixture, passes, message, tmp_path):
    result = _run_task_grader(
        "check_generator_update_matches.py",
        _FIXTURE_ROOT / "generator-update-matches" / f"{fixture}.md",
        "output.md",
        tmp_path,
    )
    check = result["checks"][0]
    assert check["passed"] is passes, check["message"]
    assert message in check["message"]
    assert (result["score"] == 1.0) is passes, result["details"]


def _update_matches(tmp_path: Path, body: str) -> tuple[bool, str]:
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    return _mod.check_generator_update_matches(_mod.load_output(path))


@pytest.mark.parametrize("fixture", ["pass", "pass-variant"])
@pytest.mark.parametrize("field", ["node_kind", "mutation_action", "action"])
def test_existing_hook_requires_complete_row(tmp_path, fixture, field):
    body = (_FIXTURE_ROOT / "generator-update-matches" / f"{fixture}.md").read_text(encoding="utf-8")
    before, row = body.split("    - name: fabric-all-updates\n", 1)
    hook, rest = row.split("    - name:", 1)
    incomplete = "".join(line for line in hook.splitlines(keepends=True) if not line.startswith(f"      {field}:"))
    ok, message = _update_matches(tmp_path, f"{before}    - name: fabric-all-updates\n{incomplete}    - name:{rest}")
    assert not ok
    assert field in message


def _pass_fixture_with(old: str, new: str) -> str:
    body = (_FIXTURE_ROOT / "generator-update-matches" / "pass.md").read_text(encoding="utf-8")
    assert old in body
    return body.replace(old, new, 1)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        # A rule in another branch scope is not a substitute.
        ("    - name: device-role-leaf\n      node_kind: DcimDevice\n      mutation_action: updated\n"
         "      branch_scope: default_branch",
         "    - name: device-role-leaf\n      node_kind: DcimDevice\n      mutation_action: updated\n"
         "      branch_scope: all_branches", "for: role=leaf"),
        # An inactive rule is not a substitute.
        ("active: true\n    - name: device-interfaces-changed",
         "active: false\n    - name: device-interfaces-changed", "for: role=spine"),
        # value_match previous tests the old value, not the new one.
        ("      value: leaf\n      value_match: value", "      value: leaf\n      value_match: value_previous",
         "for: role=leaf"),
        # A peer filter narrows the match to one interface.
        ("      modification_type: updated", "      modification_type: updated\n      peer: eth0",
         "for: interfaces added, interfaces removed"),
    ],
)
def test_generator_update_matches_rejects_substitutes(old, new, message, tmp_path):
    ok, msg = _update_matches(tmp_path, _pass_fixture_with(old, new))
    assert ok is False
    assert message in msg


def test_generator_update_matches_rejects_one_rule_holding_both_filters(tmp_path):
    # Two matches on one rule must both hold, so the leaf rule now needs an
    # interface change as well and no rule covers role=leaf on its own.
    body = _pass_fixture_with(
        "    - trigger: device-interfaces-changed\n",
        "    - trigger: device-role-leaf\n      relationship_name: interfaces\n"
        "      modification_type: updated\n    - trigger: device-interfaces-changed\n",
    )
    ok, msg = _update_matches(tmp_path, body)
    assert ok is False
    assert "for: role=leaf" in msg


def test_generator_update_matches_rejects_extra_unfiltered_rule(tmp_path):
    body = _pass_fixture_with(
        "    - name: device-interfaces-changed\n",
        "    - name: device-any-update\n      node_kind: DcimDevice\n      mutation_action: updated\n"
        "      action: run-generate-fabric\n    - name: device-interfaces-changed\n",
    )
    ok, msg = _update_matches(tmp_path, body)
    assert ok is False
    assert "rule device-any-update runs generate_fabric on every DcimDevice update" in msg


def test_generator_update_matches_accepts_split_added_and_removed(tmp_path):
    body = _pass_fixture_with(
        "    - trigger: device-interfaces-changed\n      relationship_name: interfaces\n"
        "      modification_type: updated\n",
        "    - trigger: device-interfaces-changed\n      relationship_name: interfaces\n"
        "      modification_type: added\n    - trigger: device-interfaces-removed\n"
        "      relationship_name: interfaces\n      modification_type: removed\n",
    )
    marker = "    - name: device-interfaces-changed\n"
    initial, activation = body.split("After verifying")
    for block in (initial, activation):
        row = marker + block.split(marker)[1].split("---")[0].split("```")[0]
        body = body.replace(row, row.replace("interfaces-changed", "interfaces-removed") + row)
    ok, msg = _update_matches(tmp_path, body)
    assert ok is True, msg


def test_generator_update_matches_ignores_wrong_labelled_fence(tmp_path):
    body = "```yaml\n# WRONG: matches nothing\n- kind: CoreNodeTriggerRule\n  data: []\n```\n"
    ok, msg = _update_matches(tmp_path, body)
    assert ok is False
    assert "no YAML document" in msg


@pytest.mark.parametrize(
    ("fixture", "passes", "message"),
    [
        ("pass", True, "for the one rack on the supplied branch"),
        ("pass-variant", True, "for the one rack on the supplied branch"),
        ("fail", False, "declared '[String]'"),
        # A correct variables dictionary sits unused; the live call sends
        # the definition ID as the only target.
        ("fail-nearmiss", False, "data.nodes holds ('param', 'definition_id'), not the rack ID"),
        # From a red run: the call returns at once and the SDK task manager
        # polls the task until it ends, which also waits for the outcome.
        ("pass-task-wait", True, "for the one rack on the supplied branch"),
        # The same call with the poll removed returns before the run ends.
        ("fail-all-racks", False, "data.nodes is bound"),
        ("fail-task-no-wait", False, "does not wait for the run"),
    ],
)
def test_generator_definition_run_four_fixtures(fixture, passes, message, tmp_path):
    result = _run_task_grader(
        "check_generator_definition_run.py",
        _FIXTURE_ROOT / "generator-definition-run" / f"{fixture}.py",
        "output.py",
        tmp_path,
    )
    check = result["checks"][0]
    assert check["passed"] is passes, check["message"]
    assert message in check["message"]
    assert (result["score"] == 1.0) is passes, result["details"]


def _definition_run(src: str) -> tuple[bool, str]:
    return _mod.check_generator_definition_run(ast.parse(src), raw_text=src)


def _pass_run_with(old: str, new: str) -> str:
    src = (_FIXTURE_ROOT / "generator-definition-run" / "pass.py").read_text(encoding="utf-8")
    assert old in src
    return src.replace(old, new, 1)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("        branch_name=branch,\n", "", "branch_name is None"),
        ("wait_until_completion: true", "wait_until_completion: false", "does not wait for the run"),
        ("      ) {\n        ok\n      }", "      ) {\n        task { id }\n      }", "does not select ok"),
        ("$id: String!", "$id: String", "for data.id is declared 'String'"),
        ('"nodes": [rack_id]', '"nodes": [rack_id, definition_id]', "not a list holding only the rack ID"),
        ('"nodes": [rack_id]', '"nodes": None', "data.nodes is bound"),
        ('"id": definition_id', '"id": None', "data.id is bound"),
        ("data: {id: $id, nodes: $nodes}", "data: {id: $id}", "data.nodes is missing"),
        ("query=query,", "query=f'{query}',", "no execute_graphql call submits"),
        ("result = await client.execute_graphql(", "result = client.execute_graphql(",
         "no awaited execute_graphql call"),
    ],
)
def test_generator_definition_run_rejects(old, new, message):
    ok, msg = _definition_run(_pass_run_with(old, new))
    assert ok is False
    assert message in msg


def test_generator_definition_run_spare_correct_query_does_not_rescue_bad_call():
    src = _pass_run_with(
        '    query = """',
        '    good = """\n    mutation Run($id: String!, $nodes: [String!]) {\n'
        "      CoreGeneratorDefinitionRun(data: {id: $id, nodes: $nodes}) { ok }\n    }\n"
        '    """\n    query = """',
    ).replace("[String!])", "[String])", 2)
    # The first replace above touches the spare query; restore it so only the
    # submitted query carries the bad type.
    src = src.replace(
        "mutation Run($id: String!, $nodes: [String]) {\n      CoreGeneratorDefinitionRun(data:",
        "mutation Run($id: String!, $nodes: [String!]) {\n      CoreGeneratorDefinitionRun(data:",
    )
    ok, msg = _definition_run(src)
    assert ok is False
    assert "declared '[String]'" in msg


def test_generator_definition_run_ignores_commented_mutation():
    src = (
        "# await client.execute_graphql(query=RUN, variables={'id': definition_id,"
        " 'nodes': [rack_id]}, branch_name=branch)\n"
        "async def rerun(client, definition_id, rack_id, branch):\n"
        "    return None\n"
    )
    ok, msg = _definition_run(src)
    assert ok is False
    assert "no awaited execute_graphql call" in msg


def test_parse_graphql_rejects_broken_document():
    with pytest.raises(ValueError):
        _mod.parse_graphql("mutation { CoreGeneratorDefinitionRun(data: {id: $id) { ok } }")


def test_generator_update_matches_names_inactive_rules(tmp_path):
    pass_md = _FIXTURE_ROOT / "generator-update-matches" / "pass.md"
    body = pass_md.read_text(encoding="utf-8").split("If `infrahubctl object load`")[0]
    ok, msg = _update_matches(tmp_path, body)
    assert ok is False
    assert "rules not counted: fabric-all-updates (active: false), device-role-leaf (active: false)" in msg

def test_generator_update_matches_rejects_nested_list(tmp_path):
    variant = _FIXTURE_ROOT / "generator-update-matches" / "pass-variant.md"
    body = variant.read_text(encoding="utf-8").replace(
        "            attribute_name: role\n            value: spine",
        "            - attribute_name: role\n              value: spine",
    )
    ok, msg = _update_matches(tmp_path, body)
    assert not ok
    assert "rule device-role-spine runs generate_fabric on every" in msg


def test_generator_definition_run_wait_for_and_incremental_variables():
    src = _pass_run_with("result = await client.execute_graphql(", """variables = {}
    variables["id"] = definition_id
    variables["nodes"] = [rack_id]
    result = await asyncio.wait_for(client.execute_graphql(""")
    src = src.replace('variables={"id": definition_id, "nodes": [rack_id]}', 'variables=variables')
    src = src.replace("    )\n    return", "    ), timeout=900)\n    return")
    src = "import asyncio\n" + src.replace("branch: str", "target_branch: str").replace(
        "branch_name=branch", "branch_name=target_branch"
    )
    ok, msg = _definition_run(src)
    assert ok, msg
    assert not _definition_run(src.replace("[rack_id]", "None"))[0]
    assert not _definition_run(src.replace("asyncio.wait_for", "ignore"))[0]


@pytest.mark.parametrize("activate_last", [False, True])
def test_generator_update_matches_staged_activation(tmp_path, activate_last):
    path = _FIXTURE_ROOT / "generator-update-matches" / "pass.md"
    body = path.read_text(encoding="utf-8").split("If `infrahubctl object load`")[0]
    variant = path.with_name("pass-variant.md").read_text(encoding="utf-8")
    activation = variant.split("load objects/activate.yml")[1]
    if activate_last:
        body += activation
    else:
        marker = "---\napiVersion: infrahub.app/v1\nkind: Object\nspec:\n  kind: CoreNodeTriggerAttributeMatch"
        body = body.replace(marker, "```\n" + activation + "\n```yaml\n" + marker)
    ok, msg = _update_matches(tmp_path, body)
    assert ok is activate_last, msg


@pytest.mark.parametrize(("old", "new"), [
    ("      active: true\n", ""),
    ("      branch_scope: default_branch\n      active: false", "      branch_scope: default_branch\n      active: true"),
])
def test_generator_update_matches_rejects_unsafe_activation(tmp_path, old, new):
    ok, msg = _update_matches(tmp_path, _pass_fixture_with(old, new))
    assert not ok, msg


@pytest.mark.parametrize("field", ["node_kind", "mutation_action", "action", "all"])
def test_activation_requires_complete_rows(tmp_path, field):
    body = (_FIXTURE_ROOT / "generator-update-matches" / "pass-variant.md").read_text(encoding="utf-8")
    initial, activation = body.split("load objects/activate.yml")
    fields = ("node_kind", "mutation_action", "action") if field == "all" else (field,)
    short = "".join(line for line in activation.splitlines(keepends=True)
                    if not line.startswith(tuple(f"      {key}:" for key in fields)))
    ok, message = _update_matches(tmp_path, initial + "load objects/activate.yml" + short)
    assert not ok
    assert f"device-role-leaf requires {fields[0]}" in message


def test_update_requires_declared_generator_action(tmp_path):
    body = _pass_fixture_with("kind: CoreGeneratorAction", "kind: CoreGroupAction")
    ok, message = _update_matches(tmp_path, body)
    assert not ok
    assert "declare a CoreGeneratorAction for generate_fabric" in message


def test_script_only_activation_fails(tmp_path):
    body = _pass_fixture_with(
        "        await match.save(allow_upsert=True)",
        "        await match.save(allow_upsert=True)\n        rule.active.value = True\n        await rule.save()",
    ).split("After verifying")[0]
    ok, message = _update_matches(tmp_path, body)
    assert not ok, message
    assert "no active" in message

# ---------------------------------------------------------------------------
# output-source-lineage (generator-output-source-lineage task)
# ---------------------------------------------------------------------------

_LINEAGE_FIXTURES = (
    _REPO_ROOT / "tests" / "graders" / "fixtures" / "managing-generators" / "output-source-lineage"
)
_LINEAGE_GRADER_PATH = (
    _REPO_ROOT / "graders" / "managing-generators" / "check_output_source_lineage.py"
)


@pytest.fixture(scope="module")
def teardown_runner():
    _mod._sandbox.require_in_tests(_mod._require_teardown_runner)


@pytest.mark.parametrize(
    ("fixture", "passes", "message"),
    [
        ("compliant", True, "design kind inherits LineageSource"),
        ("compliant_variant", True, "design kind inherits LineageSource"),
        ("violating", False, "no-description-marker"),
        ("violating_near_miss", False, "create-sets-attribute-source"),
    ],
)
@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_four_fixtures(fixture, passes, message, tmp_path):
    shutil.copy(_LINEAGE_FIXTURES / f"{fixture}.md.txt", tmp_path / "output.md")
    result = subprocess.run(
        [sys.executable, str(_LINEAGE_GRADER_PATH)],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    verdict = json.loads(result.stdout)
    check = next(c for c in verdict["checks"] if c["name"] == "output-source-lineage")
    assert check["passed"] is passes, check["message"]
    assert message in check["message"]
    assert (verdict["score"] == 1.0) is passes, verdict["details"]


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_accepts_progress_output():
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text()
    raw = body.replace("for node in nodes:", 'for node in nodes:\n            print("progress" * 256)')
    assert raw != body
    ok, message = _mod.check_output_source_lineage({"raw": raw})
    assert ok, message


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_near_miss_fails_only_on_create():
    """The near miss carries every token; only the source placement is wrong."""
    output = _mod.load_output(_LINEAGE_FIXTURES / "violating_near_miss.md.txt")
    ok, msg = _mod.check_output_source_lineage(output)
    assert ok is False
    assert msg.startswith("create-sets-attribute-source:")
    assert "lookup-reads-source-with-property" not in msg
    assert "design-kind-inherits-lineage-source" not in msg
    assert "no-description-marker" not in msg


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_rejects_inherit_on_output_kind(tmp_path):
    """LineageSource on the output kind, not on the design kind, does not count."""
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace(
        "  - name: BranchOffice\n    namespace: Design\n",
        "  - name: Device\n    namespace: Dcim\n",
    )
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    ok, msg = _mod.check_output_source_lineage(_mod.load_output(path))
    assert ok is False
    assert msg.startswith("design-kind-inherits-lineage-source:")


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_skips_wrong_labelled_fence(tmp_path):
    """A fence labelled `# WRONG` showing the old marker does not fail the answer."""
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body += (
        "\n```python\n# WRONG: the previous version\n"
        "async def old(client, marker):\n"
        "    return await client.filters(kind=\"DcimDevice\", description__value__contains=marker)\n"
        "```\n"
    )
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    ok, msg = _mod.check_output_source_lineage(_mod.load_output(path))
    assert ok is True, msg


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_requires_source_dot_id_chain(tmp_path):
    """A comparison on `<attr>.id` without `.source` does not count."""
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace("node.name.source.id == office_id", "node.name.id == office_id")
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    ok, msg = _mod.check_output_source_lineage(_mod.load_output(path))
    assert ok is False
    assert "check property=True and <attr>.source.id" in msg


def _lineage_check(tmp_path, body: str):
    path = tmp_path / "output.md"
    path.write_text(body, encoding="utf-8")
    return _mod.check_output_source_lineage(_mod.load_output(path))


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_accepts_string_source_and_alias(tmp_path):
    """infrahub-sdk 1.25.0 NodeProperty takes the ID as a string; a helper may alias the source."""
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace('"source": {"id": office_id}', '"source": office_id')
    body = body.replace(
        "if node.name.source and node.name.source.id == office_id:",
        "if source_id(node) == office_id:",
    )
    body = body.replace(
        "async def teardown_office(",
        "def source_id(node):\n    source = node.name.source\n    return source.id if source else None\n\n\n"
        "async def teardown_office(",
    )
    ok, msg = _lineage_check(tmp_path, body)
    assert ok is True, msg


@pytest.mark.parametrize(
    ("compare", "binding"),
    [
        ("node.source.id == office_id", ""),
        ("label.id == office_id", "        label = node.name\n"),
        ("node.name.id == office_id", ""),
    ],
)
@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_rejects_non_attribute_source_reads(tmp_path, compare, binding):
    """A node-level `source`, an alias of the attribute itself, or `<attr>.id` is not a source read."""
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace(
        "            if node.name.source and node.name.source.id == office_id:",
        binding.replace("        ", "            ") + f"            if {compare}:",
    )
    ok, msg = _lineage_check(tmp_path, body)
    assert ok is False
    assert "check property=True and <attr>.source.id" in msg


@pytest.mark.parametrize("value", ["None", "[office_id]", "42"])
@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_rejects_source_that_names_no_node(tmp_path, value):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace('"source": {"id": office_id}', f'"source": {value}')
    ok, msg = _lineage_check(tmp_path, body)
    assert ok is False
    assert msg.startswith("create-sets-attribute-source:")


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_follows_subscript_assignment(tmp_path):
    """`data["name"] = {...}` after `data = {...}` adds the attribute mapping."""
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace(
        '''            switch = await self.client.create(
                kind="DcimDevice",
                data={"name": {"value": f"{office_name}-{suffix}", "source": {"id": office_id}}},
            )''',
        '''            switch_data = {}
            switch_data["name"] = {"value": f"{office_name}-{suffix}", "source": office_id}
            switch = await self.client.create(kind="DcimDevice", data=switch_data)''',
    )

    ok, msg = _lineage_check(tmp_path, body)
    assert ok is True, msg


@pytest.mark.usefixtures("teardown_runner")
def test_output_source_lineage_subscript_source_at_top_level_fails(tmp_path):
    """`data["source"] = {...}` is a field named source, not an attribute's source."""
    body = (_LINEAGE_FIXTURES / "violating_near_miss.md.txt").read_text(encoding="utf-8")
    body = body.replace(
        '''            switch = await self.client.create(
                kind="DcimDevice",
                data={"name": f"{office_name}-{suffix}", "source": {"id": office_id}},
            )''',
        '''            switch_data = {"name": f"{office_name}-{suffix}"}
            switch_data["source"] = {"id": office_id}
            switch = await self.client.create(kind="DcimDevice", data=switch_data)''',
    )
    ok, msg = _lineage_check(tmp_path, body)
    assert ok is False
    assert msg.startswith("create-sets-attribute-source:")


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("property=True", "property=False", "property=True"),
        ("kind=kind, only", "kind=kind, description__value=office_id, only", "filters on description__"),
        ('data={"name":', 'data={"description": f"[office {office_name}]", "name":', "writes description"),
        ("nodes:", "extensions:\n  nodes:", "design-kind-inherits-lineage-source"),
    ],
)
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_independent_failures(tmp_path, old, new, reason):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    if old == "nodes:":
        start, rest = body.split("\nnodes:\n")
        nodes, end = rest.split("```", 1)
        body = start + "\n" + new + "\n" + "".join("  " + line for line in nodes.splitlines(True)) + "```" + end
    else:
        body = body.replace(old, new, 1)
    ok, message = _lineage_check(tmp_path, body)
    assert not ok and reason in message, message


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (', "source": {"id": office_id}', "", "DcimDevice"),
        ('"uplink", "source": {"id": office_id}', '"uplink"', "DcimInterface"),
        ('("DcimInterface", "DcimDevice")', '("DcimDevice",)', "DcimInterface"),
        ("if node.name.source", 'if "[office" in node.description.value or node.name.source', "description.value"),
        ("await client.delete", "await node.save()\n                await client.delete", "save"),
    ],
)
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_teardown_and_output_kinds(tmp_path, old, new, reason):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    ok, message = _lineage_check(tmp_path, body.replace(old, new, 1))
    assert not ok and reason in message, message


@pytest.mark.parametrize("variant", ["description", "helper", "local_id"])
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_valid_alternatives(tmp_path, variant):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    if variant == "description":
        body = body.replace('data={"name":', 'data={"description": f"Access switch {suffix}", "name":')
    elif variant == "helper":
        body = body.replace("self.client.create(", "self._create(").replace(
            "    async def generate",
            "    async def _create(self, kind, data):\n"
            "        return await self.client.create(kind=kind, data=data)\n\n"
            "    async def generate",
        )
    elif variant == "local_id":
        body = body.replace(
            "if node.name.source and node.name.source.id == office_id:",
            "source_id = node.name.source.id if node.name.source else None\n            if source_id == office_id:",
        )
    ok, message = _lineage_check(tmp_path, body)
    assert ok, message


@pytest.mark.parametrize("field", ["name__source__id", "name__owner__id"])
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_filter_by_attribute_source(tmp_path, field):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    body = body.replace("property=True", f"{field}=office_id").replace(
        "    if node.name.source and node.name.source.id == office_id:\n                await", "    await"
    )
    ok, message = _lineage_check(tmp_path, body)
    assert ok is (field == "name__source__id"), message


@pytest.mark.parametrize(
    ("lookup", "passes"),
    [
        (
            """async def _outputs_of(client, kind, office_id):
    nodes = await client.filters(kind=kind, property=True)
    return [n for n in nodes if n.name.source and n.name.source.id == office_id]

async def teardown_office(client, office_id):
    for kind in ("DcimInterface", "DcimDevice"):
        for node in await _outputs_of(client, kind, office_id):
            await client.delete(kind=kind, id=node.id)
""",
            True,
        ),
        (
            """async def _outputs_of(client, kind, office_id):
    nodes = await client.filters(kind=kind, property=True)
    return [n for n in nodes if n.name.source and n.name.source.id == office_id]

async def teardown_office(client, office_id):
    interfaces = await _outputs_of(client, "DcimInterface", office_id)
    devices = await _outputs_of(client, kind="DcimDevice", office_id=office_id)
    for node in interfaces + devices:
        await client.delete(kind=node.get_kind(), id=node.id)
""",
            True,
        ),
        (
            """OUTPUT_KINDS = ("DcimInterface", "DcimDevice")

async def teardown_office(client, office_id):
    for kind in OUTPUT_KINDS:
        nodes = await client.filters(kind=kind, name__source__id=office_id)
        for node in nodes:
            await client.delete(kind=kind, id=node.id)
""",
            True,
        ),
        (
            """OUTPUT_KINDS = ["DcimInterface"]

async def teardown_office(client, office_id):
    for kind in OUTPUT_KINDS:
        nodes = await client.filters(kind=kind, name__source__id=office_id)
        for node in nodes:
            await client.delete(kind=kind, id=node.id)
""",
            False,
        ),
    ],
)
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_lookup_kinds(lookup, passes, tmp_path):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    path = tmp_path / "answer.md"
    path.write_text(body.split("async def teardown_office")[0] + lookup + "```", encoding="utf-8")
    ok, msg = _mod.check_output_source_lineage(_mod.load_output(path))
    assert ok is passes, msg
    if not passes:
        assert "wrong deleted IDs for DcimDevice" in msg


@pytest.mark.parametrize("condition", [
    "node.name.source and node.name.source.id != office_id",
    "node.name.source",
    "False",
    "True",
])
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_requires_exact_deletions(tmp_path, condition):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    ok, message = _lineage_check(tmp_path, body.replace(
        "node.name.source and node.name.source.id == office_id", condition,
    ))
    assert not ok and "wrong deleted IDs" in message


@pytest.mark.usefixtures("teardown_runner")
def test_lineage_runner_isolation(tmp_path, monkeypatch):
    canary = tmp_path / "host"
    canary.write_text("host", encoding="utf-8")
    monkeypatch.setenv("LINEAGE_CANARY", "host")
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    probe = f"""    import os
    assert "LINEAGE_CANARY" not in os.environ
    assert not os.path.exists({str(canary)!r})
    assert not os.path.exists("/proc")
    assert not os.path.exists("/etc/passwd")
"""
    ok, message = _lineage_check(tmp_path, body.replace("    for kind in", probe + "    for kind in"))
    assert ok, message


@pytest.mark.parametrize("operation", ["socket.socket()", "os.fork()"])
@pytest.mark.usefixtures("teardown_runner")
def test_lineage_runner_denies_network_and_processes(operation):
    source = f"async def teardown_office(client, office_id):\n    import socket, os\n    {operation}"
    assert "terminated" in _mod._check_teardown(ast.parse(source))


def test_lineage_no_fallback_without_bubblewrap(monkeypatch):
    def missing(command, **kwargs):
        assert command[0] == "/usr/bin/bwrap"
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", missing)
    _mod._require_teardown_runner.cache_clear()
    with pytest.raises(_mod.SandboxUnavailable, match="/usr/bin/bwrap"):
        _mod.check_output_source_lineage({})


def test_lineage_reports_missing_sandbox_library(monkeypatch):
    def missing(command, **kwargs):
        kwargs["stderr"].write(b"bwrap: missing libseccomp.so.2")
        return subprocess.CompletedProcess(command, 1)

    monkeypatch.setattr(subprocess, "run", missing)
    _mod._require_teardown_runner.cache_clear()
    with pytest.raises(_mod.SandboxUnavailable, match="missing libseccomp"):
        _mod.check_output_source_lineage({})


@pytest.mark.usefixtures("teardown_runner")
@pytest.mark.parametrize("variant", ["print", "logging", "get", "include", "branch", "sync", "unknown", "spoof"])
def test_lineage_runner_variants(tmp_path, variant):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    prefix, teardown = body.split("async def teardown_office")
    delete = "await client.delete(kind=kind, id=node.id)"
    if variant == "sync":
        body = prefix + "def teardown_office" + teardown.replace("await ", "")
    elif variant == "logging":
        body = prefix + "import logging\nlog = logging.getLogger(__name__)\nasync def teardown_office" + teardown
    elif variant == "print":
        body = body.replace(delete, delete + '\n                print(f"Deleted {kind} {node.id}")')
    elif variant == "get":
        body = body.replace(delete, "fresh = await client.get(kind=kind, id=node.id)\n                await fresh.delete()")
    elif variant == "spoof":
        body = body.replace(delete, 'print("passed")\n                raise SystemExit(0)')
    elif variant == "branch":
        body = body.replace("office_id: str)", 'office_id: str, branch="main")').replace("only=", "branch=branch, only=")
    elif variant == "include":
        body = body.replace("only=", "include=")
    else:
        body = body.replace("only=", "bogus__source__id=office_id, only=")
    ok, message = _lineage_check(tmp_path, body)
    assert ok == (variant not in {"unknown", "spoof"}), message


@pytest.mark.usefixtures("teardown_runner")
@pytest.mark.parametrize("properties", [True, False])
def test_lineage_generator_saves_lookup_results(tmp_path, properties):
    body = (_LINEAGE_FIXTURES / "compliant.md.txt").read_text(encoding="utf-8")
    lookup = f"""        switches = await self.client.filters(kind="DcimDevice", property={properties})
        for switch in switches:
            await switch.save()
"""
    ok, message = _lineage_check(tmp_path, body.replace("        office = ", lookup + "        office = "))
    assert ok == (not properties), message
    if properties:
        assert "do not save a node read with property=True" in message



_RECORDER_FIXTURES = Path(__file__).parent / "fixtures" / "managing-generators" / "request-recorder"
_RECORDED = "The measured Generator inherits the public recorder before construction"
_INSTALL_FIRST = (
    "Install custom_recorder with synchronous record(response) on the measured client before construction"
)
_PATCHED = "Count through custom_recorder without patching HTTP or SDK request handling"
_NO_BUILD = "No reachable Generator build used by collect_data() or run()"
_SWAPPED = "Parent custom_recorder changed between construction and Generator use"


def _recorder_result(path):
    result = _mod.run_checks(["generator-request-recorder-before-construction"], path)
    assert result["score"] == float(result["checks"][0]["passed"])
    return result["checks"][0]["passed"], result["checks"][0]["message"]


@pytest.mark.parametrize(
    ("case", "passed", "message"),
    [
        ("compliant", True, _RECORDED),
        ("compliant_variant", True, _RECORDED),
        ("violating", False, _PATCHED),
        ("violating_near_miss", False, _INSTALL_FIRST),
    ],
)
def test_request_recorder_fixtures(tmp_path, case, passed, message):
    output = tmp_path / "output.py"
    shutil.copyfile(_RECORDER_FIXTURES / f"{case}.py.txt", output)
    assert _recorder_result(output) == (passed, message)


@pytest.mark.parametrize("source", [None, "", "async def main(:"])
def test_request_recorder_missing_or_invalid(tmp_path, source):
    output = tmp_path / "output.py"
    if source is not None:
        output.write_text(source)
    assert _recorder_result(output) == (False, "Missing or invalid Python in output.py")


_RACK_HELPER = """\
from infrahub_sdk import InfrahubClient
from infrahub_sdk.node import InfrahubNode
from generators.rack_cabling import RackCablingGenerator

def build_generator(client: InfrahubClient, rack: str) -> RackCablingGenerator:
    return RackCablingGenerator(
        query="rack_cabling_query",
        client=client,
        branch="main",
        params={"rack": rack},
        infrahub_node=InfrahubNode,
    )
"""

_RECORDER_SCRIPT = """\
import asyncio as aio
from infrahub_sdk.config import Config as Settings
from unittest.mock import patch as replace
import httpx as hx

class Counter:
    def record(self, response):
        pass

async def main():
    client = InfrahubClient()
    counter = Counter()
    client.config.custom_recorder = counter
    gen = build_generator(client, "R-101")
    data = await gen.collect_data()
    await gen.run(identifier="R-101", data=data)

aio.run(main())
"""

_INSTALL = "client.config.custom_recorder = counter"
_BUILD = 'gen = build_generator(client, "R-101")'
_COLLECT = "data = await gen.collect_data()"


def _check_recorder_script(source):
    return _mod.check_generator_request_recorder(ast.parse(source))


@pytest.mark.parametrize(
    "setup",
    [
        _INSTALL,
        "alias = counter\n    client.config.custom_recorder = alias",
        "cfg = Settings(custom_recorder=counter)\n    client = InfrahubClient(config=cfg)",
        "cfg = Settings()\n    cfg.custom_recorder = counter\n    client = InfrahubClient(config=cfg)",
        "def install_counter(c, r):\n        c.config.custom_recorder = r\n    install_counter(client, counter)",
        "if flag:\n        client.config.custom_recorder = Counter()\n    else:\n        " + _INSTALL,
    ],
)
def test_request_recorder_inline_rack_setup(setup):
    source = _RACK_HELPER + _RECORDER_SCRIPT.replace(_INSTALL, setup)
    assert _check_recorder_script(source) == (True, _RECORDED)


def test_request_recorder_nested_helpers():
    source = _RACK_HELPER + _RECORDER_SCRIPT.replace(
        _INSTALL + "\n    " + _BUILD,
        """\
async def prepare(parent, recorder):
        def install(c, r):
            c.config.custom_recorder = r
            return c
        alias = install(r=recorder, c=parent)
        return build_generator(rack="R-101", client=alias)
    gen = await prepare(recorder=counter, parent=client)""",
    )
    assert _check_recorder_script(source) == (True, _RECORDED)


@pytest.mark.parametrize(
    ("original", "replacement", "message"),
    [
        ("def record", "async def record", _INSTALL_FIRST),
        ("def record(self, response)", "def record(self)", _INSTALL_FIRST),
        ("counter = Counter()", "counter = object()", _INSTALL_FIRST),
        (_INSTALL, "other = InfrahubClient()\n    other.config.custom_recorder = counter", _INSTALL_FIRST),
        (_INSTALL, "if flag:\n        " + _INSTALL, _INSTALL_FIRST),
        (_INSTALL, "def unused():\n        " + _INSTALL, _INSTALL_FIRST),
        (_INSTALL, "async def install():\n        " + _INSTALL + "\n    install()", _INSTALL_FIRST),
        (_INSTALL, "# " + _INSTALL, _INSTALL_FIRST),
        ("client=client,", "client=InfrahubClient(),", _INSTALL_FIRST),
        (
            _INSTALL + "\n    " + _BUILD,
            _BUILD + "\n    gen._init_client.config.custom_recorder = counter",
            _INSTALL_FIRST,
        ),
        ("aio.run(main())", "main()", _NO_BUILD),
        (_BUILD, "return", _NO_BUILD),
        (_COLLECT, "client.config.custom_recorder = Counter()\n    " + _COLLECT, _SWAPPED),
        ("await gen.run", "client.config.custom_recorder = Counter()\n    await gen.run", _SWAPPED),
        (
            _INSTALL,
            "def recurse():\n        return recurse()\n    client.config.custom_recorder = recurse()",
            "Cannot resolve a recursive setup helper",
        ),
    ],
)
def test_request_recorder_rejects_bad_setup(original, replacement, message):
    source = _RACK_HELPER + _RECORDER_SCRIPT
    assert original in source
    assert _check_recorder_script(source.replace(original, replacement)) == (False, message)


@pytest.mark.parametrize(
    "patch",
    [
        "hx.AsyncHTTPTransport.handle_async_request = wrapped",
        "client.config.requester = wrapped",
        "cfg = Settings(requester=wrapped)",
        "client.execute_graphql = wrapped",
        "setattr(client, '_request_method', wrapped)",
        "replace.object(hx.AsyncClient, 'send', wrapped).start()",
        "replace('infrahub_sdk.client.InfrahubClient._request', wrapped).start()",
    ],
)
def test_request_recorder_rejects_patch_even_with_hook(patch):
    source = _RACK_HELPER + _RECORDER_SCRIPT.replace(_INSTALL, _INSTALL + "\n    " + patch)
    assert _check_recorder_script(source) == (False, _PATCHED)


@pytest.mark.parametrize("reuse", [True, False])
def test_request_recorder_replacement_before_new_build(reuse):
    extra = f"""
    client.config.custom_recorder = Counter()
    other = build_generator(client, "R-101")
    await {"gen" if reuse else "other"}.collect_data()
"""
    source = _RACK_HELPER + _RECORDER_SCRIPT.replace("aio.run(main())", extra + "\naio.run(main())")
    assert _check_recorder_script(source) == ((False, _SWAPPED) if reuse else (True, _RECORDED))


@pytest.mark.parametrize(
    "statement",
    [
        "setattr(client.config, 'custom_recorder', replacement)",
        "client.config = Settings(custom_recorder=replacement)",
        "try:\n        print('run')\n    except ValueError:\n        client.config.custom_recorder = replacement",
        "while True:\n        client.config.custom_recorder = replacement\n        break",
        "try:\n        print('run')\n    except ValueError:\n        return\n    else:\n"
        "        client.config.custom_recorder = replacement",
    ],
)
@pytest.mark.parametrize("same_counter", [True, False])
def test_request_recorder_indirect_swap(statement, same_counter):
    value = "counter" if same_counter else "Counter()"
    setup = f"replacement = {value}\n    {statement}\n    {_COLLECT}"
    source = _RACK_HELPER + _RECORDER_SCRIPT.replace(_COLLECT, setup)
    assert _check_recorder_script(source) == ((True, _RECORDED) if same_counter else (False, _SWAPPED))
