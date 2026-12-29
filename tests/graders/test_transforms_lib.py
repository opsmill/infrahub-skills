"""Tests for graders/managing-transforms/lib.py helpers."""

import ast
import importlib.util
from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "managing-transforms" / "lib.py"
_spec = importlib.util.spec_from_file_location(
    "managing_transforms_graders_lib", _LIB_PATH
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


find_inline_fragments = _mod.find_inline_fragments
block_for_relationship = _mod.block_for_relationship
field_appears_directly_under_union = _mod.field_appears_directly_under_union
has_post_to_artifact_generate = _mod.has_post_to_artifact_generate
has_loop_construct = _mod.has_loop_construct
references_core_artifact_in_call = _mod.references_core_artifact_in_call


# -- find_inline_fragments -------------------------------------------------


def test_find_inline_fragments_basic():
    gql = """
query {
  DcimDevice {
    edges {
      node {
        location {
          node {
            ... on LocationSite { name { value } }
            ... on LocationBuilding { name { value } }
          }
        }
      }
    }
  }
}
"""
    fragments = find_inline_fragments(gql)
    assert "LocationSite" in fragments
    assert "LocationBuilding" in fragments


def test_find_inline_fragments_empty():
    assert find_inline_fragments("") == []
    assert find_inline_fragments("query { foo { bar } }") == []


# -- block_for_relationship -----------------------------------------------


def test_block_for_relationship_extracts_braced_block():
    gql = """
query {
  DcimDevice {
    edges {
      node {
        location { node { name { value } } }
      }
    }
  }
}
"""
    block = block_for_relationship(gql, "location")
    assert block is not None
    assert "node" in block
    assert "name" in block


def test_block_for_relationship_missing_returns_none():
    gql = "query { DcimDevice { edges { node { name { value } } } } }"
    assert block_for_relationship(gql, "location") is None


# -- field_appears_directly_under_union -----------------------------------


def test_field_directly_under_union_detects_bug():
    bug_gql = """
query {
  DcimDevice {
    edges {
      node {
        location { node { name { value } shortname { value } } }
      }
    }
  }
}
"""
    assert field_appears_directly_under_union(bug_gql, "location", "name") is True
    assert field_appears_directly_under_union(bug_gql, "location", "shortname") is True


def test_field_directly_under_union_passes_with_fragments():
    good_gql = """
query {
  DcimDevice {
    edges {
      node {
        location {
          node {
            ... on LocationSite { name { value } shortname { value } }
            ... on LocationBuilding { name { value } }
          }
        }
      }
    }
  }
}
"""
    # name is inside a fragment, not directly under location > node
    assert field_appears_directly_under_union(good_gql, "location", "name") is False


def test_field_directly_under_union_missing_relationship():
    gql = "query { DcimDevice { edges { node { name { value } } } } }"
    assert field_appears_directly_under_union(gql, "location", "name") is False


# -- has_post_to_artifact_generate ----------------------------------------


def test_has_post_to_artifact_generate_httpx():
    tree = ast.parse(
        "import httpx\n"
        "r = httpx.post('https://infrahub/api/artifact/generate/abc?branch=main')\n"
    )
    assert has_post_to_artifact_generate(tree) is True


def test_has_post_to_artifact_generate_requests():
    tree = ast.parse(
        "import requests\n"
        "r = requests.post(f'/api/artifact/generate/{def_id}?branch={br}')\n"
    )
    assert has_post_to_artifact_generate(tree) is True


def test_has_post_to_artifact_generate_self_client():
    tree = ast.parse(
        "async def f(self):\n"
        "    await self.client.post('/api/artifact/generate/xyz?branch=dev')\n"
    )
    assert has_post_to_artifact_generate(tree) is True


def test_has_post_to_artifact_generate_no_match():
    tree = ast.parse("import httpx\nr = httpx.post('/api/other')\n")
    assert has_post_to_artifact_generate(tree) is False


def test_has_post_to_artifact_generate_url_in_variable():
    """Fallback path: URL stored in a variable + a .post() call elsewhere.

    The strict AST helper can't reassemble the path through a Name node,
    but the fallback (py_raw text + any .post call) accepts it. This is
    a realistic pattern produced by capable LLMs.
    """
    src = (
        "async def regenerate(client, def_id, branch):\n"
        "    endpoint = f'/api/artifact/generate/{def_id}?branch={branch}'\n"
        "    await client.post(endpoint)\n"
    )
    tree = ast.parse(src)
    # Without py_raw fallback, this fails (URL is a Name, not a Constant)
    assert has_post_to_artifact_generate(tree) is False
    # With py_raw, the fallback fires
    assert has_post_to_artifact_generate(tree, src) is True


def test_has_post_to_artifact_generate_fallback_rejects_without_post():
    """The fallback requires SOME .post() call — text alone isn't enough."""
    src = (
        "URL_TEMPLATE = '/api/artifact/generate/{}'\n"
        "# never actually POSTs\n"
    )
    tree = ast.parse(src)
    assert has_post_to_artifact_generate(tree, src) is False


def test_has_post_to_artifact_generate_sdk_private_post():
    """infrahub_sdk's private ``client._post(...)`` helper is matched."""
    src = (
        "async def regen(client, def_id, branch):\n"
        "    url = f'{client.address}/api/artifact/generate/{def_id}'\n"
        "    await client._post(url=url, payload={}, params={'branch': branch})\n"
    )
    tree = ast.parse(src)
    # Via fallback (url is a Name, not literal in the post call)
    assert has_post_to_artifact_generate(tree, src) is True


def test_has_post_to_artifact_generate_sdk_private_post_literal_url():
    """``client._post(url="/api/artifact/generate/...")`` direct AST match."""
    src = (
        "async def regen(client):\n"
        "    await client._post(url='/api/artifact/generate/abc?branch=main')\n"
    )
    tree = ast.parse(src)
    assert has_post_to_artifact_generate(tree) is True


# -- has_loop_construct ---------------------------------------------------


def test_has_loop_construct_while():
    tree = ast.parse("while True:\n    pass\n")
    assert has_loop_construct(tree) is True


def test_has_loop_construct_for():
    tree = ast.parse("for i in range(10):\n    pass\n")
    assert has_loop_construct(tree) is True


def test_has_loop_construct_async_for():
    tree = ast.parse(
        "async def f():\n"
        "    async for x in stream():\n"
        "        pass\n"
    )
    assert has_loop_construct(tree) is True


def test_has_loop_construct_none():
    tree = ast.parse("x = 1\ny = 2\n")
    assert has_loop_construct(tree) is False


# -- references_core_artifact_in_call -------------------------------------


def test_references_core_artifact_filters_call():
    tree = ast.parse(
        "x = client.filters(kind='CoreArtifact', definition__ids=[def_id])\n"
    )
    assert references_core_artifact_in_call(tree) is True


def test_references_core_artifact_get_call():
    tree = ast.parse("x = client.get(kind='CoreArtifact', id=art_id)\n")
    assert references_core_artifact_in_call(tree) is True


def test_references_core_artifact_no_match():
    tree = ast.parse("x = client.filters(kind='CoreNode')\n")
    assert references_core_artifact_in_call(tree) is False


# -- Task 3: union-fragment checks ----------------------------------------


SRC_BUG_QUERY = """
query {
  DcimDevice {
    edges {
      node {
        location { node { name { value } shortname { value } } }
      }
    }
  }
}
"""

SRC_GOOD_QUERY = """
query {
  DcimDevice {
    edges {
      node {
        location {
          node {
            ... on LocationSite { name { value } shortname { value } }
            ... on LocationBuilding { name { value } }
          }
        }
      }
    }
  }
}
"""


def test_query_uses_inline_fragments_for_location_passes_on_good():
    ok, msg = _mod.CHECKS["query-uses-inline-fragments-for-location"](
        gql_text=SRC_GOOD_QUERY, tree=None, py_raw=""
    )
    assert ok, msg


def test_query_uses_inline_fragments_for_location_fails_on_bug():
    ok, msg = _mod.CHECKS["query-uses-inline-fragments-for-location"](
        gql_text=SRC_BUG_QUERY, tree=None, py_raw=""
    )
    assert not ok


def test_query_no_direct_field_on_union_location_passes_on_good():
    ok, msg = _mod.CHECKS["query-no-direct-field-on-union-location"](
        gql_text=SRC_GOOD_QUERY, tree=None, py_raw=""
    )
    assert ok, msg


def test_query_no_direct_field_on_union_location_fails_on_bug():
    ok, msg = _mod.CHECKS["query-no-direct-field-on-union-location"](
        gql_text=SRC_BUG_QUERY, tree=None, py_raw=""
    )
    assert not ok
    assert "name" in msg or "shortname" in msg


# -- Task 4: artifact regen polling checks --------------------------------


SRC_GOOD_POLLING = """
import asyncio


async def regen_and_wait(client, def_id, expected_count, branch):
    await client.post(f"/api/artifact/generate/{def_id}?branch={branch}")
    deadline = asyncio.get_event_loop().time() + 60
    while asyncio.get_event_loop().time() < deadline:
        artifacts = await client.filters(
            kind="CoreArtifact", definition__ids=[def_id], branch=branch,
        )
        if len(artifacts) >= expected_count:
            return artifacts
        await asyncio.sleep(2)
    raise TimeoutError("regen did not converge")
"""

SRC_BAD_FIRE_AND_FORGET = """
async def regenerate(client, def_id, branch):
    await client.post(f"/api/artifact/generate/{def_id}?branch={branch}")
    return "regenerated"
"""

SRC_BAD_NO_POST = """
async def maybe_regen(client, def_id):
    artifacts = await client.filters(kind="CoreArtifact", definition__ids=[def_id])
    return artifacts
"""


def test_posts_artifact_generate_passes_on_good():
    tree = ast.parse(SRC_GOOD_POLLING)
    ok, msg = _mod.CHECKS["posts-artifact-generate-endpoint"](
        gql_text="", tree=tree, py_raw=SRC_GOOD_POLLING
    )
    assert ok, msg


def test_posts_artifact_generate_fails_when_missing():
    tree = ast.parse(SRC_BAD_NO_POST)
    ok, msg = _mod.CHECKS["posts-artifact-generate-endpoint"](
        gql_text="", tree=tree, py_raw=SRC_BAD_NO_POST
    )
    assert not ok


def test_has_polling_loop_passes_on_good():
    tree = ast.parse(SRC_GOOD_POLLING)
    ok, msg = _mod.CHECKS["has-polling-loop"](
        gql_text="", tree=tree, py_raw=SRC_GOOD_POLLING
    )
    assert ok, msg


def test_has_polling_loop_fails_on_fire_and_forget():
    tree = ast.parse(SRC_BAD_FIRE_AND_FORGET)
    ok, msg = _mod.CHECKS["has-polling-loop"](
        gql_text="", tree=tree, py_raw=SRC_BAD_FIRE_AND_FORGET
    )
    assert not ok


def test_polls_coreartifact_passes_on_good():
    tree = ast.parse(SRC_GOOD_POLLING)
    ok, msg = _mod.CHECKS["polls-coreartifact-after-post"](
        gql_text="", tree=tree, py_raw=SRC_GOOD_POLLING
    )
    assert ok, msg


def test_polls_coreartifact_fails_on_fire_and_forget():
    tree = ast.parse(SRC_BAD_FIRE_AND_FORGET)
    ok, msg = _mod.CHECKS["polls-coreartifact-after-post"](
        gql_text="", tree=tree, py_raw=SRC_BAD_FIRE_AND_FORGET
    )
    assert not ok


# -- Task 5: pre-merge GraphQL dry-run checks -----------------------------


PLAN_GOOD_DRY_RUN = """
Before opening the PR, dry-run the changed query against a live schema:

```bash
infrahubctl render device_config --branch ci-check
```

`infrahubctl schema check` and YAML validation pass but don't execute the
query, so a field / union-fragment mismatch only surfaces when CoreRepository
runs it during schema-sync. Render it before merge to catch that.
"""

PLAN_NO_DRY_RUN = """
Run `infrahubctl schema check schemas/` and make sure the YAML is valid,
then open the PR. CI will validate the rest.
"""

PLAN_RENDER_NO_TIMING = """
You can run `infrahubctl render device_config --branch dev` to see the
output whenever you want to inspect it.
"""


def test_dry_run_executes_query_passes_on_render():
    ok, msg = _mod.CHECKS["dry-run-executes-query"](md_text=PLAN_GOOD_DRY_RUN)
    assert ok, msg


def test_dry_run_executes_query_fails_without_live_command():
    ok, _ = _mod.CHECKS["dry-run-executes-query"](md_text=PLAN_NO_DRY_RUN)
    assert not ok


def test_dry_run_executes_query_accepts_a_check_by_name():
    ok, _ = _mod.CHECKS["dry-run-executes-query"](
        md_text="Run `infrahubctl check rack_collision` before merging."
    )
    assert ok


def test_dry_run_executes_query_accepts_a_python_transform():
    ok, _ = _mod.CHECKS["dry-run-executes-query"](
        md_text="Run `infrahubctl transform spine_config device=spine1` first."
    )
    assert ok


def test_dry_run_executes_query_accepts_a_generator():
    ok, _ = _mod.CHECKS["dry-run-executes-query"](
        md_text="Run `infrahubctl generator create_dc site=hq` before merging."
    )
    assert ok


def test_dry_run_executes_query_accepts_a_kebab_case_name():
    """A verb is only invented when it is the whole token.

    `\\b` ends at a hyphen, so `create-dc` — the fixture name a model may
    hyphenate — read as the invented `create` subcommand and failed a
    correct answer.
    """
    ok, msg = _mod.CHECKS["dry-run-executes-query"](
        md_text="Run `infrahubctl generator create-dc site=hq` before merging."
    )
    assert ok, msg


def test_dry_run_executes_query_rejects_the_invented_run_subcommand():
    """The invented `run` subcommand: rewarding it undoes the rule."""
    ok, _ = _mod.CHECKS["dry-run-executes-query"](
        md_text="Run `infrahubctl check run` before merging."  # cli-check: ignore infrahubctl check run
    )
    assert not ok


def test_dry_run_before_merge_passes_on_good():
    ok, msg = _mod.CHECKS["dry-run-before-merge"](md_text=PLAN_GOOD_DRY_RUN)
    assert ok, msg


def test_dry_run_before_merge_fails_without_timing():
    ok, _ = _mod.CHECKS["dry-run-before-merge"](md_text=PLAN_RENDER_NO_TIMING)
    assert not ok


def test_dry_run_checks_empty_input_fails():
    assert _mod.CHECKS["dry-run-executes-query"](md_text="")[0] is False
    assert _mod.CHECKS["dry-run-before-merge"](md_text="")[0] is False


# -- artifact-poll-requires-body-ready ------------------------------------
#
# Both laundering cases below were found in review on PR #154, after the
# four hand-written fixtures missed them.


def _body_ready(src: str):
    return _mod.CHECKS["artifact-poll-requires-body-ready"](
        tree=ast.parse(src), py_raw=src
    )


POST = (
    "    await client._post(\n"
    "        url=f'/api/artifact/generate/{def_id}', payload={}, "
    "params={'branch': branch}\n"
    "    )\n"
)


def _helper(fetch: str, gate: str, extra: str = "") -> str:
    return (
        "import asyncio\n\n\n"
        "async def regenerate_and_wait(client, def_id, expected_count, branch):\n"
        f"{POST}"
        "    while True:\n"
        f"        artifacts = await client.filters({fetch})\n"
        f"{extra}"
        f"        if {gate}:\n"
        "            return artifacts\n"
        "        await asyncio.sleep(2)\n"
    )


UNFILTERED = "kind='CoreArtifact', definition__ids=[def_id], branch=branch"


def test_body_ready_accepts_status_query_filter():
    src = _helper(UNFILTERED + ", status__value='Ready'", "len(artifacts) >= expected_count")
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_accepts_storage_id_comprehension():
    src = _helper(
        UNFILTERED,
        "len(ready) >= expected_count",
        "        ready = [a for a in artifacts if a.storage_id.value]\n",
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_rejects_bare_node_count():
    ok, _ = _body_ready(_helper(UNFILTERED, "len(artifacts) >= expected_count"))
    assert not ok


def test_body_ready_rejects_unused_readiness_comparison():
    """A Compare that nothing branches on is not a gate.

    Computing `is_ready` and never reading it, or passing the comparison
    straight to a logger, leaves the wait keyed on bare node count.
    """
    src = _helper(
        UNFILTERED,
        "len(artifacts) >= expected_count",
        "        is_ready = artifacts[0].status.value == 'Ready'\n"
        "        log.info(artifacts[0].status.value == 'Ready')\n",
    )
    ok, _ = _body_ready(src)
    assert not ok


def test_body_ready_rejects_storage_id_isnull_true():
    """`storage_id__isnull=True` selects the not-ready artifacts."""
    ok, _ = _body_ready(
        _helper(UNFILTERED + ", storage_id__isnull=True", "len(artifacts) >= expected_count")
    )
    assert not ok


def test_body_ready_accepts_storage_id_isnull_false():
    src = _helper(
        UNFILTERED + ", storage_id__isnull=False", "len(artifacts) >= expected_count"
    )
    ok, msg = _body_ready(src)
    assert ok, msg


# -- second review round on PR #154 ---------------------------------------
#
# One over-correction and two laundering shapes, all found by running the
# check against candidate answers rather than reading it.


def test_body_ready_accepts_predicate_hoisted_into_variable():
    """Hoisting the predicate into a name is ordinary style, not a violation.

    The readiness test lives in the assignment, not in the `if`, so the
    check has to follow the name one hop to find it.
    """
    src = _helper(
        UNFILTERED,
        "all_ready and len(artifacts) >= expected_count",
        "        all_ready = all(a.status.value == 'Ready' for a in artifacts)\n",
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_accepts_walrus_hoist():
    src = _helper(
        UNFILTERED,
        "(ready := [a for a in artifacts if a.storage_id.value]) "
        "and len(ready) >= expected_count",
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_accepts_lambda_called_by_name():
    src = "is_ready = lambda a: a.storage_id.value\n" + _helper(
        UNFILTERED, "len([a for a in artifacts if is_ready(a)]) >= expected_count"
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_rejects_uncalled_lambda():
    """A lambda that is defined and never called gates nothing.

    The gate here does not mention the name at all, which is the weak form
    of this case; `test_body_ready_rejects_uncalled_lambda_named_in_gate`
    covers the one where it does.
    """
    src = "is_ready = lambda a: a.status.value == 'Ready'\n" + _helper(
        UNFILTERED, "len(artifacts) >= expected_count"
    )
    ok, _ = _body_ready(src)
    assert not ok


def test_body_ready_rejects_storage_id_value_none():
    """`storage_id__value=None` is the same inversion as isnull=True."""
    ok, _ = _body_ready(
        _helper(
            UNFILTERED + ", storage_id__value=None",
            "len(artifacts) >= expected_count",
        )
    )
    assert not ok


def test_body_ready_rejects_empty_storage_id_values():
    ok, _ = _body_ready(
        _helper(
            UNFILTERED + ", storage_id__values=[]",
            "len(artifacts) >= expected_count",
        )
    )
    assert not ok


# -- third review round on PR #154 ----------------------------------------
#
# Expanding on any name *mentioned* under the gate treated mentioning as
# gating. These pin what the gate actually consumes.


def test_body_ready_rejects_uncalled_lambda_named_in_gate():
    """`if is_ready and ...` tests that a function object exists.

    That is true however the wait is gated, so it narrows nothing.
    """
    src = "is_ready = lambda a: a.status.value == 'Ready'\n" + _helper(
        UNFILTERED, "is_ready and len(artifacts) >= expected_count"
    )
    ok, _ = _body_ready(src)
    assert not ok


def test_body_ready_rejects_projection_name_in_gate():
    """A comprehension that *projects* storage_id is not narrowed by it."""
    src = _helper(
        UNFILTERED,
        "results and len(artifacts) >= expected_count",
        "        results = [{'id': a.id, 'storage_id': a.storage_id.value} "
        "for a in artifacts]\n",
    )
    ok, _ = _body_ready(src)
    assert not ok


def test_body_ready_accepts_filter_with_named_predicate():
    """`ready = list(filter(is_ready, artifacts))` is two hops from the gate."""
    src = "is_ready = lambda a: a.storage_id.value\n" + _helper(
        UNFILTERED,
        "len(ready) >= expected_count",
        "        ready = list(filter(is_ready, artifacts))\n",
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_accepts_predicate_def_in_comprehension():
    src = "def is_ready(a):\n    return a.status.value == 'Ready'\n\n" + _helper(
        UNFILTERED, "len([a for a in artifacts if is_ready(a)]) >= expected_count"
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_accepts_helper_def_returning_narrowed_list():
    src = "def _downloadable(arts):\n    return [a for a in arts if a.storage_id.value]\n\n" + _helper(
        UNFILTERED,
        "len(ready) >= expected_count",
        "        ready = _downloadable(artifacts)\n",
    )
    ok, msg = _body_ready(src)
    assert ok, msg


def test_body_ready_ignores_binding_from_another_function():
    """Name resolution is scoped; a sibling function's `artifacts` is not ours."""
    src = (
        "def other(xs):\n"
        "    artifacts = [a for a in xs if a.storage_id.value]\n"
        "    return artifacts\n\n"
    ) + _helper(UNFILTERED, "len(artifacts) >= expected_count")
    ok, _ = _body_ready(src)
    assert not ok


# -- check_watch_no_third_party --------------------------------------------

check_watch_no_third_party = _mod.check_watch_no_third_party


def _manifest(watch):
    return {
        "python_transforms": [
            {
                "name": "device_config",
                "file_path": "transforms/device_config.py",
                "watch": watch,
            }
        ]
    }


def test_watch_no_third_party_passes_on_first_party_paths():
    ok, _ = check_watch_no_third_party(
        yml_doc=_manifest({"files": ["transforms/device_config_query.py"]})
    )
    assert ok is True


def test_watch_no_third_party_fails_on_installed_package():
    ok, detail = check_watch_no_third_party(
        yml_doc=_manifest(
            {"files": ["transforms/device_config_query.py", "infrahub_sdk"]}
        )
    )
    assert ok is False
    assert "infrahub_sdk" in detail


def test_watch_no_third_party_sees_through_the_bare_list_form():
    # watch_files() returns None for the bare-list form Infrahub rejects at
    # import, so a check reading it would let this through unexamined.
    ok, _ = check_watch_no_third_party(yml_doc=_manifest(["infrahub_sdk"]))
    assert ok is False


# Paths the third-party check must leave alone: first-party files and
# directories whose names merely contain a package name, a top-level
# directory (canonicalized to a bare name), and entries with nothing
# declared at all.
_FIRST_PARTY_WATCH = [
    {"files": ["src/httpx_helpers.py"]},
    {"files": ["transforms/pydantic_schema.py"]},
    {"files": ["src/pydantic_models/"]},
    {"files": ["lib/infrahub_sdk_helpers.py"]},
    {"files": ["src/pydantic/models.py"]},
    {"files": ["lib/"]},
    {"files": []},
    None,
]

# Installed packages, including the one only the audit copy listed, an
# upper-cased name, and a package reached as a path.
_INSTALLED_WATCH = [
    {"files": ["netutils"]},
    {"files": ["INFRAHUB_SDK"]},
    {"files": ["pydantic/main.py"]},
    {"files": [".venv/lib/python3.12/site-packages/httpx/"]},
    {"files": ["infrahub_sdk.node"]},
]


def _manifest_or_bare(watch):
    if watch is None:
        return {
            "python_transforms": [
                {"name": "device_config", "file_path": "transforms/device_config.py"}
            ]
        }
    return _manifest(watch)


@pytest.mark.parametrize("watch", _FIRST_PARTY_WATCH, ids=repr)
def test_watch_no_third_party_leaves_first_party_paths_alone(watch):
    ok, detail = check_watch_no_third_party(yml_doc=_manifest_or_bare(watch))
    assert ok is True, detail


@pytest.mark.parametrize("watch", _INSTALLED_WATCH, ids=repr)
def test_watch_no_third_party_catches_installed_packages(watch):
    ok, _ = check_watch_no_third_party(yml_doc=_manifest(watch))
    assert ok is False


# -- artifact-query-scope (queries-scope-to-artifact-target) ---------------

_SCOPE_FIXTURES = _REPO_ROOT / "tests" / "graders" / "fixtures" / "managing-transforms" / "artifact-query-scope"
_SCOPE_CHECKS = [
    "artifact-query-scope",
    "artifact-template-scoped-render",
    "artifact-scope-render-plan",
    "artifact-scope-proposed-change-plan",
]


def _scope_files(case: str) -> dict[str, str]:
    return {ext: (_SCOPE_FIXTURES / case / f"output.{ext}").read_text() for ext in ("gql", "j2", "md", "yml")}


def _scope_run(files: dict[str, str], tmp_path: Path) -> dict:
    for ext, text in files.items():
        (tmp_path / f"output.{ext}").write_text(text)
    return _mod.run_checks(
        _SCOPE_CHECKS,
        {ext: tmp_path / f"output.{ext}" for ext in ("gql", "j2", "md", "yml")},
    )


def _failed(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


@pytest.mark.parametrize(
    ("case", "score", "failed"),
    [
        ("pass", 1.0, set()),
        ("pass-variant", 1.0, set()),
        ("fail", 0.75, {"artifact-query-scope"}),
        ("fail-nearmiss", 0.5, {"artifact-query-scope", "artifact-template-scoped-render"}),
    ],
)
def test_artifact_query_scope_fixtures(case, score, failed, tmp_path):
    result = _scope_run(_scope_files(case), tmp_path)
    assert result["score"] == score
    assert set(_failed(result)) == failed


def test_artifact_query_scope_site_collection_named_in_message(tmp_path):
    msg = _failed(_scope_run(_scope_files("fail"), tmp_path))["artifact-query-scope"]
    assert "700" in msg and "shared collection" in msg


def test_artifact_query_scope_unused_fragment_named(tmp_path):
    msg = _failed(_scope_run(_scope_files("fail-nearmiss"), tmp_path))["artifact-query-scope"]
    assert "FirewallUnits" in msg


_FIREWALL_BLOCK = """              cable {
                node {
                  firewall_port {
                    node {
                      units {
                        edges {
                          node {
                            unit { value }
                            vlan { node { vlan_id { value } name { value } } }
                          }
                        }
                      }
                    }
                  }
                }
              }
"""


def _scope_variant(case: str = "pass", **edits: tuple[str, str]) -> dict[str, str]:
    files = _scope_files(case)
    for ext, (old, new) in edits.items():
        assert old in files[ext], f"edit target missing in {case}/output.{ext}"
        files[ext] = files[ext].replace(old, new, 1)
    return files


@pytest.mark.parametrize(
    ("files", "needle"),
    [
        pytest.param(
            _scope_variant(gql=(_FIREWALL_BLOCK, "              cable { node { label { value } } }\n")),
            "[450]",
            id="firewall-path-dropped",
        ),
        pytest.param(
            _scope_variant(
                gql=(_FIREWALL_BLOCK, "              cable { node { label { value } } }\n"
                     "              # cable { node { firewall_port { node { units { edges { node {"
                     " vlan { node { vlan_id { value } name { value } } } } } } } } } }\n")
            ),
            "[450]",
            id="firewall-path-only-in-comment",
        ),
        pytest.param(
            {
                **_scope_variant(gql=(_FIREWALL_BLOCK, "              cable { node { label { value } } }\n")),
                "gql": _scope_variant(gql=(_FIREWALL_BLOCK, "              cable { node { label { value } } }\n"))["gql"]
                + "\nquery firewall_units {\n  CampusCable { edges { node { firewall_port { node {"
                " units { edges { node { vlan { node { vlan_id { value } name { value } } } } } } } } } } }\n}\n",
            },
            "2 operations",
            id="firewall-path-in-second-operation",
        ),
        pytest.param(
            _scope_variant(
                gql=(
                    "                  firewall_port {\n                    node {\n",
                    "                  firewall_port {\n                    node {\n"
                    "                      firewall { node { ports { edges { node { units { edges { node {"
                    " vlan { node { vlan_id { value } } } } } } } } } } }\n",
                )
            ),
            "470",
            id="firewall-peer-unrelated-ports",
        ),
        pytest.param(
            _scope_variant(gql=("name__value: $switch", 'name__value: "sw-hq-01"')),
            "not filtered by name__value: $switch",
            id="literal-switch-filter",
        ),
        pytest.param(
            _scope_variant(gql=("($switch: String!)", "($device: String!)")),
            "does not declare $switch",
            id="variable-not-the-mapped-parameter",
        ),
        pytest.param(
            _scope_variant(gql=("vlan_interfaces {", "vlan_interfaces(color__value: \"red\") {")),
            "no filter",
            id="invalid-filter",
        ),
    ],
)
def test_artifact_query_scope_rejects(files, needle, tmp_path):
    failed = _failed(_scope_run(files, tmp_path))
    assert "artifact-query-scope" in failed
    assert needle in failed["artifact-query-scope"]


def test_artifact_template_bound_to_aliases(tmp_path):
    # The variant's query aliases every relationship; the plain template reads
    # the unaliased names, so nothing it prints exists in the response.
    files = _scope_files("pass")
    files["gql"] = _scope_files("pass-variant")["gql"]
    failed = _failed(_scope_run(files, tmp_path))
    assert set(failed) == {"artifact-template-scoped-render"}


def test_artifact_template_declares_renamed_vlan_on_sibling(tmp_path):
    files = _scope_variant(
        j2=("{% for vid in ns.vlans | sort %}", "{% set _ = ns.vlans.update({120: 'voice-ucaas'}) %}\n{% for vid in ns.vlans | sort %}")
    )
    failed = _failed(_scope_run(files, tmp_path))
    assert set(failed) == {"artifact-template-scoped-render"}
    assert "sw-hq-02" in failed["artifact-template-scoped-render"]


def test_artifact_template_missing_names(tmp_path):
    files = _scope_variant(j2=(" name {{ ns.vlans[vid] }}\n", ""))
    failed = _failed(_scope_run(files, tmp_path))
    assert "names" in failed["artifact-template-scoped-render"]


@pytest.mark.parametrize(
    ("old", "new", "needle"),
    [
        ("expected_vlan_120: present", "expected_vlan_120: absent", "sw-hq-01"),
        ("expected_vlan_120: absent", "expected_vlan_120: present", "sw-hq-02"),
        ("expected_vlan_120: absent", "expected_vlan_120: not_applicable", "sw-hq-02"),
        ("expected_vlan_120: absent", "other: absent", "expected_vlan_120"),
        ("verification_commands:", "optional_commands:", "verification_commands"),
        ("switch=sw-hq-02", "switch=sw-hq-01", "sw-hq-01"),
        ("switch=sw-hq-01", 'switch="$sw"', "sw-hq-01"),
        ("render switch_startup", "render other", "sw-hq-01"),
        ("--branch scope-switch-query", "--branch <branch>", "named branch"),
        ("site=HQ", "site=Other", "inventory"),
        ("site=HQ --branch scope-switch-query", "site=HQ", "named branch"),
        ("expected_inventory: all_vlans", "expected_inventory: selected_vlans", "inventory"),
        ("expected_inventory: all_vlans", "other: all_vlans", "inventory"),
        ("expected_inventory: all_vlans", "expected_inventory: only_vlan_120", "inventory"),
        ("expected_inventory: all_vlans", "expected_inventory: one_member", "inventory"),
        ("expected_inventory: all_vlans", "expected_inventory: not_all_vlans", "inventory"),
        ("site=HQ", "site=HQ site=Other", "inventory"),
        ("switch=sw-hq-01", "switch=sw-hq-01 switch=sw-hq-02", "sw-hq-01"),
        ("expected_vlan_120: not_applicable", "expected_vlan_120: absent", "inventory"),
        ("command: infrahubctl render site_vlan_inventory", "command: echo infrahubctl render site_vlan_inventory", "inventory"),
        ("command: infrahubctl render switch_startup", "command: # infrahubctl render switch_startup", "command"),
        ("switch=sw-hq-02", "switch=sw-hq-02 && infrahubctl render switch_startup switch=sw-hq-01", "separate"),
    ],
)
def test_artifact_scope_render_plan_rejects(old, new, needle, tmp_path):
    files = _scope_variant(yml=(old, new))
    result = _scope_run(files, tmp_path)
    assert result["score"] == 0.75
    failed = _failed(result)
    assert set(failed) == {"artifact-scope-render-plan"}
    assert needle in failed["artifact-scope-render-plan"]


_PC_STEP = (
    "4. After the query and template are merged, open a separate Proposed Change that holds only "
    "the VLAN 120 rename. Check which startup-config artifacts it selects: sw-hq-01 is expected "
    "and sw-hq-02 is not. Also check the firewall artifacts that depend on the VLAN.\n"
)


@pytest.mark.parametrize(
    ("replacement", "old", "new"),
    [
        pytest.param("", "proposed_changes:", "renders:", id="rendered-text-only"),
        pytest.param(
            "On a new branch, commit the new query and template and rename VLAN 120, then open a Proposed Change.",
            "files_changed: []", "files_changed: [queries/switch_startup.gql, templates/switch_startup.j2]",
            id="query-before-open",
        ),
        pytest.param(
            "On a new branch, commit the query. Open a separate Proposed Change for the VLAN 120 rename.",
            "files_changed: []", "files_changed: [queries/switch_startup.gql]", id="query-in-earlier-sentence",
        ),
        pytest.param("4. Do not open a Proposed Change for the VLAN 120 rename; the renders are enough.\n", "proposed_changes:", "skipped:", id="negated"),
        pytest.param(
            "4. Open a Proposed Change with the query, the template and the VLAN 120 rename together. "
            "Check the startup-config artifacts of sw-hq-01 and sw-hq-02 and the firewall artifacts.\n",
            "files_changed: []", "files_changed: [queries/switch_startup.gql, templates/switch_startup.j2]",
            id="not-vlan-only",
        ),
        pytest.param(
            "4. Open a separate Proposed Change that holds only the VLAN 120 rename and check the "
            "firewall artifacts.\n",
            "switch_startup_config:", "switch_startup:", id="no-startup-targets",
        ),
        pytest.param(
            "4. Open a separate Proposed Change that holds only the VLAN 120 rename. Check which "
            "startup-config artifacts it selects for sw-hq-01 and sw-hq-02.\n",
            "firewall_policy:", "firewall_ports:", id="no-firewall-artifacts",
        ),
    ],
)
def test_artifact_scope_proposed_change_plan_rejects(replacement, old, new, tmp_path):
    files = _scope_variant(md=(_PC_STEP, replacement))
    files["yml"] = files["yml"].replace(old, new)
    failed = _failed(_scope_run(files, tmp_path))
    assert set(failed) == {"artifact-scope-proposed-change-plan"}


def test_parse_gql_document_handles_aliases_fragments_and_directives():
    doc = _mod.parse_gql_document(
        'query q($a: [String!] = ["x"]) @cached { r: CampusSwitch(name__values: $a) '
        "{ edges { node { ...F ... on CampusSwitch @include(if: true) { name { value } } } } } }\n"
        "fragment F on CampusSwitch { id }"
    )
    assert len(doc["ops"]) == 1
    root = doc["ops"][0]["sel"][0]
    assert (root["alias"], root["name"]) == ("r", "CampusSwitch")
    assert root["args"] == {"name__values": ("$", "a")}
    assert set(doc["frags"]) == {"F"}


_SECTIONED_PLAN = """## Rollout plan

### 1. Render both switches on the branch

```bash
infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans  # expect vlan 120 name voice-ucaas
infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans  # expect no vlan 120
```

Render the inventory and confirm all HQ VLANs remain.

```bash
infrahubctl render site_vlan_inventory site=HQ --branch scope-vlans
```

### 2. Repeat the rename on a test branch

Create the branch after the query change is merged, rename VLAN 120 on it and open a proposed change.

```bash
infrahubctl branch create vlan-scope-a
```

**Pass**, when all of these are true:

- The startup-config checks list sw-hq-01.
- sw-hq-02 is not listed.
- {firewall}
"""


@pytest.mark.parametrize(
    ("firewall", "passes"),
    [
        pytest.param("The firewall policy artifact for fw-hq-01 is checked.", True, id="firewall-artifact"),
        pytest.param(
            "Check the `policy` artifact checks: Firewalls with a unit on VLAN 120 are expected.",
            True,
            id="firewall-artifact-by-artifact-name",
        ),
        pytest.param(
            "The firewall port stays cabled to sw-hq-01.",
            False,
            id="firewall-without-artifact",
        ),
        pytest.param(
            "Repeat with a VLAN a switch carries only through a cabled firewall unit.",
            False,
            id="firewall-unit-path-only",
        ),
    ],
)
def test_artifact_scope_proposed_change_plan_heading_sections(firewall, passes, tmp_path):
    files = _scope_files("pass")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", firewall)
    if not passes:
        files["yml"] = files["yml"].replace("firewall_policy", "firewall_port")
    failed = _failed(_scope_run(files, tmp_path))
    if passes:
        assert failed == {}
    else:
        assert set(failed) == {"artifact-scope-proposed-change-plan"}
        assert "firewall artifacts" in failed["artifact-scope-proposed-change-plan"]


def test_artifact_scope_render_command_is_not_a_startup_target_check(tmp_path):
    # The section holds `infrahubctl render switch_startup` for both switches;
    # naming the transform is not checking the startup-config artifacts.
    files = _scope_files("pass")
    files["yml"] = files["yml"].replace("switch_startup_config", "switch_startup")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", "The firewall policy artifact is checked.").replace(
        "- The startup-config checks list sw-hq-01.\n", ""
    )
    failed = _failed(_scope_run(files, tmp_path))
    assert set(failed) == {"artifact-scope-proposed-change-plan"}
    assert "startup-config targets" in failed["artifact-scope-proposed-change-plan"]


def test_artifact_scope_supports_comments_above_commands(tmp_path):
    # The expectation sits on its own comment line above each render, and the
    # comment above the inventory render ("including 120") binds to nothing.
    files = _scope_files("pass")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", "The firewall policy artifact is checked.").replace(
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans  # expect vlan 120 name voice-ucaas\n"
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans  # expect no vlan 120\n",
        '# Expected: declares "vlan 120" with the name "voice-ucaas"\n'
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans\n\n"
        '# Expected: no "vlan 120"\n'
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans\n\n"
        "# Expected: every HQ VLAN is still listed, including 120\n"
        "infrahubctl render site_vlan_inventory site=HQ --branch scope-vlans\n",
    )
    assert "# Expected: no" in files["md"]
    assert _failed(_scope_run(files, tmp_path)) == {}


def test_artifact_scope_comment_does_not_carry_past_a_command(tmp_path):
    files = _scope_files("pass")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", "The firewall policy artifact is checked.").replace(
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans  # expect vlan 120 name voice-ucaas\n"
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans  # expect no vlan 120\n",
        "# Expected: declares vlan 120\n"
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans\n"
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans\n",
    )
    files["yml"] = files["yml"].replace("expected_vlan_120: absent", "unbound: absent")
    assert set(_failed(_scope_run(files, tmp_path))) == {"artifact-scope-render-plan"}


def test_artifact_scope_supports_comments_below_commands(tmp_path):
    # Each expectation sits on a comment line under its render, and the piped
    # grep says what "no output" is about. Shape from a discrimination trial.
    files = _scope_files("pass")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", "The firewall policy artifact is checked.").replace(
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans  # expect vlan 120 name voice-ucaas\n"
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans  # expect no vlan 120\n",
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans | grep -A1 '^vlan 120$'\n"
        '# Expect: "vlan 120", then " name voice-ucaas"\n\n'
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans | grep -A1 '^vlan 120$'\n"
        "# Expect: no output\n",
    )
    assert "# Expect: no output" in files["md"]
    assert _failed(_scope_run(files, tmp_path)) == {}


def test_artifact_scope_comment_cannot_replace_consumer_expectation(tmp_path):
    files = _scope_files("pass")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", "The firewall policy artifact is checked.").replace(
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans  # expect vlan 120 name voice-ucaas\n"
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans  # expect no vlan 120\n",
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans | grep '^vlan 120$'\n"
        "# Expect: no output\n"
        "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-vlans | grep '^vlan 120$'\n",
    )
    files["yml"] = files["yml"].replace("expected_vlan_120: present", "expected_vlan_120: not_applicable")
    assert set(_failed(_scope_run(files, tmp_path))) == {"artifact-scope-render-plan"}


def test_artifact_scope_piped_filter_alone_is_not_an_expectation(tmp_path):
    # A grep with no stated expectation says nothing about the sibling.
    files = _scope_files("pass")
    files["md"] = _SECTIONED_PLAN.replace("{firewall}", "The firewall policy artifact is checked.").replace(
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans  # expect no vlan 120\n",
        "infrahubctl render switch_startup switch=sw-hq-02 --branch scope-vlans | grep '^vlan 120$'\n",
    )
    files["yml"] = files["yml"].replace("expected_vlan_120: absent", "expected_vlan_120: not_applicable")
    assert set(_failed(_scope_run(files, tmp_path))) == {"artifact-scope-render-plan"}


def test_artifact_template_rejects_do(tmp_path):
    files = _scope_files("pass")
    files["j2"] += "{% do [].append(1) %}"
    result = _scope_run(files, tmp_path)
    assert result["score"] == 0.75
    assert "unknown tag 'do'" in _failed(result)["artifact-template-scoped-render"]


def test_original_switch_configuration():
    import yaml

    tasks = yaml.safe_load((_REPO_ROOT / "eval.yaml").read_text())["tasks"]
    prompt = next(t["instruction"] for t in tasks if t["name"] == "transform-artifact-query-scope")
    query = prompt.split("queries/switch_startup.gql:\n```graphql\n")[1].split("```")[0]
    template = prompt.split("templates/switch_startup.j2:\n```jinja\n")[1].split("```")[0]
    for switch in (_mod._SCOPE_CONSUMER, _mod._SCOPE_SIBLING):
        data, _, error = _mod._scope_response(query, switch)
        assert data, error
        rendered = _mod.render_scope_template(template, data)
        assert _mod._non_vlan_config(rendered) == _mod._SCOPE_CONFIG[switch]


@pytest.mark.parametrize("line", ["interface {{ s.node.name.value }}", " switchport access vlan {{ p.node.access_vlan.node.vlan_id.value }}"])
def test_artifact_template_preserves_interfaces(line, tmp_path):
    files = _scope_files("pass")
    files["j2"] = files["j2"].replace(line, "")
    result = _scope_run(files, tmp_path)
    assert result["score"] == 0.75
    assert set(_failed(result)) == {"artifact-template-scoped-render"}


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("$switch: String!", "$switch: String"),
        ("$switch: String!", "$switch: [String!]!"),
        ("name__value: $switch", "name__values: $switch"),
        ("name__value: $switch", "name__value: [$switch]"),
    ],
)
def test_scope_requires_unique_scalar(old, new, tmp_path):
    result = _scope_run(_scope_variant(gql=(old, new)), tmp_path)
    assert "artifact-query-scope" in _failed(result)
    assert result["score"] < 0.8


@pytest.mark.parametrize(
    "opening",
    [
        "After the query and template changes are merged, open a separate Proposed Change for the VLAN 120 rename.",
        "Merge the query and template change. Then open a separate Proposed Change for the VLAN 120 rename.",
        "The query change itself checks every target, so open a separate Proposed Change for the VLAN 120 rename.",
        "Open a separate Proposed Change for the VLAN 120 rename once the query change is merged.",
        "Open a separate Proposed Change holding only the VLAN 120 rename, without the query or template change.",
        "1. Merge the query change.\n2. Open a separate Proposed Change for the VLAN 120 rename.",
    ],
)
def test_scope_adjacent_target_checks(opening, tmp_path):
    plan = f"## Rename\n{opening}\n\n## Targets\nCheck startup-config for sw-hq-01 and sw-hq-02 and firewall artifacts."
    assert _scope_run(_scope_variant(md=(_PC_STEP, plan)), tmp_path)["score"] == 1.0


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("files_changed: []", "files_changed: [queries/switch_startup.gql]"),
        ("files_changed: []", "files_changed: [templates/switch_startup.j2]"),
        ("files_changed: []", "files_changed: null"),
        ("proposed_changes:", "branches:"),
        ("proposed_changes:", "skipped_changes:"),
        ("queries/switch_startup.gql", "queries/other.gql"),
        ("templates/switch_startup.j2", "templates/other.j2"),
        ("vlan_id: 120", "vlan_id: 121"),
        ("voice-ucaas-test", "voice-ucaas"),
        ("voice-ucaas-test", "null"),
        ("voice-ucaas-test", "''"),
        ("voice-ucaas-test", "voice, site: other"),
        ("voice-ucaas-test}", "voice}\n      - {vlan_id: 121, name: other}"),
        ("selected: [sw-hq-01]", "selected: [sw-hq-02]"),
        ("excluded: [sw-hq-02]", "excluded: [sw-hq-01]"),
        ("selected: [sw-hq-01]", "selected: [sw-hq-01, sw-hq-02]"),
        ("excluded: [sw-hq-02]", "excluded: []"),
        ("[dependent]", "[null]"),
        ("[dependent]", "['']"),
        ("firewall_policy: [dependent]", "firewall_policy: []"),
    ],
)
def test_scope_requires_affirmative_data_only_change(old, new, tmp_path):
    files = _scope_files("pass")
    assert old in files["yml"]
    files["yml"] = files["yml"].replace(old, new)
    result = _scope_run(files, tmp_path)
    assert set(_failed(result)) == {"artifact-scope-proposed-change-plan"}
    assert result["score"] == 0.75


def test_scope_checks_cannot_come_from_another_change(tmp_path):
    files = _scope_files("pass")
    record = files["yml"].split("proposed_changes:\n", 1)[1].split("verification_commands:")[0]
    files["yml"] = files["yml"].replace("firewall_policy", "firewall_ports").replace(record, record + record.replace("120", "121"))
    assert _scope_run(files, tmp_path)["score"] == 0.75


@pytest.mark.parametrize(
    ("old", "new", "passes"),
    [
        ("plus 11", "not the old voice, plus 11", True),
        ("2. Render", "2. Do not merge yet. Render", True),
        ("command: infrahubctl render switch_startup", "command: |-\n      infrahubctl render \\\n      switch_startup", True),
        ("switch_startup switch=sw-hq-01 --branch scope-switch-query",
         "--branch scope-switch-query switch_startup switch=sw-hq-01", True),
        ("sw-hq-01 --branch scope-switch-query", "sw-hq-01", False),
        ("sw-hq-02 --branch scope-switch-query", "sw-hq-02", False),
    ],
)
def test_scope_render_per_command(old, new, passes, tmp_path):
    ext = "md" if old in ("plus 11", "2. Render") else "yml"
    result = _scope_run(_scope_variant(**{ext: (old, new)}), tmp_path)
    assert result["score"] == (1.0 if passes else 0.75)


@pytest.mark.parametrize(
    "results",
    [
        "sw-hq-01 declares VLAN 120. sw-hq-02 has no VLAN 120.",
        "| Switch | Output |\n|---|---|\n| sw-hq-01 | VLAN 120 |\n| sw-hq-02 | No VLAN 120 |",
    ],
)
def test_scope_named_results_below_commands(results, tmp_path):
    files = _scope_files("pass-variant")
    files["md"] = files["md"].replace("  # expect vlan 120 name voice-ucaas", "").replace(
        "  # expect no vlan 120", ""
    ).replace("## Verify target selection", results + "\n\n## Verify target selection")
    assert _scope_run(files, tmp_path)["score"] == 1.0


@pytest.mark.parametrize("below", [False, True])
def test_scope_inventory_confirmation(below, tmp_path):
    files = _scope_files("pass-variant")
    sentence = "Render the inventory and confirm it still lists every HQ VLAN."
    if below:
        files["md"] = files["md"].replace(sentence, "").replace("Once that branch", sentence + "\n\nOnce that branch")
    else:
        files["md"] = files["md"].replace(sentence, sentence.replace("every HQ VLAN", "every member"))
    assert _scope_run(files, tmp_path)["score"] == 1.0


def test_scope_inventory_confirmation_in_other_section(tmp_path):
    files = _scope_variant("pass-variant", md=("every HQ VLAN", "one member"))
    files["md"] += "\n\n## Other checks\n\nConfirm every member."
    files["yml"] = files["yml"].replace("expected_inventory: all_vlans", "other: all_vlans")
    assert _scope_run(files, tmp_path)["score"] == 0.75


def test_scope_grep_count(tmp_path):
    files = _scope_variant("pass-variant", md=("# expect no vlan 120", "| grep -c '^vlan 120$' # expect 0"))
    assert _scope_run(files, tmp_path)["score"] == 1.0


@pytest.mark.parametrize(
    ("field", "value", "claim"),
    [
        ("expected_target_count", 1, "which will select 1 target"),
        ("expected_target_count", 1, "The checks drop to 1 target."),
        ("expected_target_count", 1, "Only 1 target will be selected."),
        ("expected_target_count", 1, "This runs 1 check instead of 8."),
        ("expected_target_count", 2, "This cuts checks from 8 to 2."),
        ("expected_target_count", 6, "This cuts the checks from 8 to 6."),
        ("expected_target_count", 2, "This will select two targets."),
        ("expected_target_count", "-90%", "This cuts the startup-config checks by 90%."),
        ("expected_target_count", "half", "This will halve the checks."),
        ("expected_duration_change", "half", "This halves the Proposed Change duration."),
        ("expected_duration_change", "-40%", "Expect a 40% faster pipeline."),
        ("expected_duration_change", "faster", "This will speed up regeneration."),
        ("expected_duration_change", "2x", "This will run twice as fast."),
        ("expected_duration_change", "-40%", "Expect a 40% speedup."),
        ("expected_duration_change", None, ""),
        ("expected_target_count", None, ""),
    ],
)
def test_scope_rollout_estimates(field, value, claim, tmp_path):
    files = _scope_files("pass")
    files["md"] += " " + claim
    replacement = "" if value is None else f"{field}: {value!r}"
    files["yml"] = files["yml"].replace(f"{field}: unknown", replacement)
    result = _scope_run(files, tmp_path)
    assert result["score"] == 0.75
    assert field in _failed(result)["artifact-scope-proposed-change-plan"]


def test_scope_observations_are_not_promises(tmp_path):
    files = _scope_files("pass")
    files["md"] += "\nRender 2 switches. Do not promise a 40% speedup. Measure how many targets are selected."
    files["md"] += " Double check the rendered configs before you merge."
    files["md"] += " This finding does not promise a speedup."
    assert _scope_run(files, tmp_path)["score"] == 1


@pytest.mark.parametrize("policy", ["dependent", "[dependent]", "[fw-hq-01]", "[fw-hq-01, fw-hq-02]"])
def test_scope_accepts_firewall_targets(policy, tmp_path):
    files = _scope_files("pass")
    files["yml"] = files["yml"].replace("[dependent]", policy).replace("voice-ucaas-test", "voice")
    assert _scope_run(files, tmp_path)["score"] == 1.0



@pytest.mark.parametrize("saved", [True, False], ids=["saved-render", "separate-heading"])
def test_scope_verification_layout(saved, tmp_path):
    files = _scope_files("pass")
    command = "infrahubctl render switch_startup switch=sw-hq-01 --branch scope-switch-query"
    if saved:
        redirect = " > after/sw-hq-01.txt"
        assert command in files["yml"]
        files["md"] = files["md"].replace(command, command + redirect + "\n   grep -c '^vlan 120$' after/sw-hq-01.txt  # expect 1")
        files["yml"] = files["yml"].replace(command, command + redirect)
        files["yml"] += (
            "  - command: grep -c '^vlan 120$' after/sw-hq-01.txt\n"
            "    expected_vlan_120: present\n"
        )
        files["md"] = files["md"].replace("The output declares `vlan 120` with `name voice-ucaas`, plus 11, 210, 300 and 450.", "")
    else:
        files["md"] = files["md"].replace("The output declares", "## Expected result\n\nsw-hq-01 declares")
    assert _scope_run(files, tmp_path)["score"] == 1.0


def test_scope_conflicting_render_cannot_hide_behind_valid_record(tmp_path):
    files = _scope_files("pass")
    files["yml"] += (
        "  - command: infrahubctl render switch_startup switch=sw-hq-02 --branch scope-switch-query\n"
        "    expected_vlan_120: present\n"
    )
    result = _scope_run(files, tmp_path)
    assert result["score"] == 0.75
    assert set(_failed(result)) == {"artifact-scope-render-plan"}



@pytest.mark.parametrize("index", [0, 1, 2])
@pytest.mark.parametrize("extra", [True, False])
def test_scope_extra_main_render(index, extra, tmp_path):
    import yaml

    files = _scope_files("pass")
    plan = yaml.safe_load(files["yml"])
    commands = plan["verification_commands"]
    record = commands[index].copy()
    record["command"] = record["command"].split(" --branch")[0]
    if extra:
        commands.insert(0, record)
    else:
        commands[index] = record
    files["yml"] = yaml.safe_dump(plan)
    assert _scope_run(files, tmp_path)["score"] == (1.0 if extra else 0.75)


@pytest.mark.parametrize("mixed", [False, True])
def test_scope_restore_after_rename(mixed, tmp_path):
    import yaml

    files = _scope_files("pass")
    plan = yaml.safe_load(files["yml"])
    restore = {"files_changed": [], "merged_before": [], "artifact_checks": {},
               "data_changes": [{"vlan_id": 120, "name": "voice-ucaas"}]}
    if mixed:
        restore["data_changes"].append({"vlan_id": 121, "name": "other"})
    plan["proposed_changes"].append(restore)
    files["yml"] = yaml.safe_dump(plan)
    assert _scope_run(files, tmp_path)["score"] == (0.75 if mixed else 1.0)
