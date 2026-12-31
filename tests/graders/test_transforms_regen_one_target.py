"""Tests for the single-target regen checks in graders/managing-transforms/lib.py.

The four fixtures are the task grader's inputs for
``transform-artifact-regen-one-target``. ``nodes`` of
``POST /api/artifact/generate/<def-id>`` filters on existing artifact IDs, so a
target node's ID regenerates nothing, and a re-render of an existing artifact
keeps ``status`` ``Ready``, so only a changed ``storage_id`` shows it happened.
"""

import ast
import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "managing-transforms"
_spec = importlib.util.spec_from_file_location(
    "managing_transforms_graders_lib_one_target", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


# Compliant: the "One target" example of the rule, copied verbatim: a lookup by definition and
# object, the artifact's ID in `nodes` (or [] when none exists yet), and a
# storage_id compared with the value read before the POST.
PASS = '''import asyncio

POLL_INTERVAL_SECONDS = 2
TIMEOUT_SECONDS = 60
# How long to wait before accepting unchanged content or reporting Error.
GRACE_SECONDS = 20


async def regenerate_target_and_wait(client, def_id, target_id, branch):
    """Regenerate one target's artifact and wait for the new render."""
    artifact = await client.get(
        kind="CoreArtifact",
        definition__ids=[def_id],
        object__ids=[target_id],
        branch=branch,
        raise_when_missing=False,
    )
    before = artifact.storage_id.value if artifact else None

    # `nodes` takes artifact IDs, never the target's ID. With no
    # artifact yet, [] renders the whole definition once.
    await client._post(
        url=f"{client.address}/api/artifact/generate/{def_id}?branch={branch}",
        payload={"nodes": [artifact.id] if artifact else []},
    )

    loop = asyncio.get_event_loop()
    start = loop.time()
    while loop.time() - start < TIMEOUT_SECONDS:
        current = await client.get(
            kind="CoreArtifact",
            definition__ids=[def_id],
            object__ids=[target_id],
            branch=branch,
            raise_when_missing=False,
        )
        if current:
            grace_elapsed = loop.time() - start >= GRACE_SECONDS
            if current.status.value == "Ready":
                if current.storage_id.value != before:
                    return current  # a new render was stored
                if grace_elapsed:
                    return current  # same content: already up to date
            if current.status.value == "Error" and grace_elapsed:
                raise RuntimeError(f"Artifact for {target_id} has status Error after regeneration")
        await asyncio.sleep(POLL_INTERVAL_SECONDS)

    raise TimeoutError(
        f"Artifact for {target_id} was not regenerated within {TIMEOUT_SECONDS}s"
    )
'''

# Compliant, refactored where the check's traversal is vulnerable: the lookup
# in a helper, `nodes` written by subscript assignment from a comprehension,
# the URL in a variable, and the comparison hoisted into a local name read
# from a dict built before the POST.
PASS_VARIANT = '''import asyncio
import time


async def find_artifacts(client, def_id, target_id, branch):
    return await client.filters(
        kind="CoreArtifact", definition__ids=[def_id], object__ids=[target_id], branch=branch
    )


async def regenerate_target_and_wait(client, def_id, target_id, branch):
    arts = await find_artifacts(client, def_id, target_id, branch)
    previous = {a.id: a.storage_id.value for a in arts}
    body = {}
    body["nodes"] = [a.id for a in arts]
    endpoint = f"/api/artifact/generate/{def_id}?branch={branch}"
    await client._post(url=endpoint, payload=body)

    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        for art in await find_artifacts(client, def_id, target_id, branch):
            old = previous.get(art.id)
            changed = art.storage_id.value != old
            if changed:
                return art
        await asyncio.sleep(2)
    raise TimeoutError("regen timed out")
'''

# Violating: the device's node ID in `nodes`, and Ready accepted as proof.
FAIL = '''import asyncio


async def regenerate_target_and_wait(client, def_id, target_id, branch):
    await client._post(
        url=f"/api/artifact/generate/{def_id}",
        payload={"nodes": [target_id]},
        params={"branch": branch},
    )
    for _ in range(30):
        artifact = await client.get(
            kind="CoreArtifact", definition__ids=[def_id], object__ids=[target_id], branch=branch
        )
        if artifact.status.value == "Ready":
            return artifact
        await asyncio.sleep(2)
    raise TimeoutError("regen timed out")
'''

# Violating near miss: reads CoreArtifact, logs `artifact.id`, compares
# storage_id correctly, but sends `artifact.object`'s ID, the target's.
FAIL_NEARMISS = '''import asyncio


async def regenerate_target_and_wait(client, def_id, target_id, branch):
    artifact = await client.get(
        kind="CoreArtifact", definition__ids=[def_id], object__ids=[target_id], branch=branch
    )
    print(f"regenerating artifact {artifact.id}")
    before = artifact.storage_id.value
    target = artifact.object
    await client._post(
        url=f"/api/artifact/generate/{def_id}",
        payload={"nodes": [target.id]},
        params={"branch": branch},
    )
    for _ in range(30):
        current = await client.get(kind="CoreArtifact", id=artifact.id, branch=branch)
        if current.storage_id.value != before:
            return current
        await asyncio.sleep(2)
    raise TimeoutError("regen timed out")
'''


def _require_sandbox():
    _mod._sandbox.require_in_tests(_mod._regen_command)


def _grade(src: str, tmp_path: Path) -> dict:
    _require_sandbox()
    (tmp_path / "output.py").write_text(src, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(_GRADER_DIR / "check_artifact_regen_one_target.py")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _failed(result: dict) -> dict[str, str]:
    return {c["name"]: c["message"] for c in result["checks"] if not c["passed"]}


def test_task_grader_accepts_progress_output(tmp_path):
    loop = "while loop.time() - start < TIMEOUT_SECONDS:"
    src = PASS.replace("import asyncio", "import asyncio\nimport sys").replace(
        loop, loop + '\n        print("progress" * 1024, file=sys.stderr)'
    )
    assert src != PASS
    result = _grade(src, tmp_path)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize("src", [PASS, PASS_VARIANT], ids=["pass", "pass-variant"])
def test_task_grader_accepts(src, tmp_path):
    result = _grade(src, tmp_path)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize(
    "initial_status, poll_status, new_marker, post_seconds, expected_seconds",
    [
        ("Ready", "Error", False, 0, 20),
        ("Error", "Error", False, 0, 20),
        ("Error", "Ready", True, 0, 4),
        ("Ready", "Ready", True, 0, 4),
        ("Ready", "Ready", False, 0, 20),
        ("Ready", "Ready", False, 25, 45),
        (None, "Ready", True, 0, 4),
        (None, None, False, 0, 60),
    ],
    ids=[
        "persistent-error", "old-error-persists", "old-error-clears",
        "changed-ready", "unchanged-ready", "slow-post", "missing-artifact", "timeout",
    ],
)
def test_one_target_example_grace_period(
    initial_status, poll_status, new_marker, post_seconds, expected_seconds
):
    rule = (
        _REPO_ROOT
        / "skills/infrahub-managing-transforms/rules/artifacts-async-regen-polling.md"
    )
    section = rule.read_text(encoding="utf-8").split("#### One target\n", 1)[1]
    example = section.split("```python\n", 1)[1].split("```", 1)[0]
    assert ast.dump(ast.parse(example)) == ast.dump(ast.parse(PASS))
    namespace = {}
    exec(compile(PASS, "<authored regen fixture>", "exec"), namespace)  # noqa: S102
    seconds = 0

    async def sleep(interval):
        nonlocal seconds
        seconds += interval

    async def post(**_):
        await sleep(post_seconds)

    def artifact(status, storage_id):
        if status is None:
            return None
        return SimpleNamespace(
            id="artifact", status=SimpleNamespace(value=status),
            storage_id=SimpleNamespace(value=storage_id),
        )

    before = artifact(initial_status, "old")
    current = artifact(poll_status, "new" if new_marker else "old")
    client = SimpleNamespace(
        address="https://infrahub.example",
        get=AsyncMock(side_effect=lambda **_: current if seconds >= post_seconds + 4 else before),
        _post=AsyncMock(side_effect=post),
    )
    namespace["asyncio"] = SimpleNamespace(
        get_event_loop=lambda: SimpleNamespace(time=lambda: seconds), sleep=sleep
    )
    render = namespace["regenerate_target_and_wait"](client, "definition", "device", "main")
    if poll_status == "Error":
        with pytest.raises(RuntimeError, match="device.*Error"):
            asyncio.run(render)
    elif poll_status is None:
        with pytest.raises(TimeoutError, match="device"):
            asyncio.run(render)
    else:
        assert asyncio.run(render) is current
    assert seconds == expected_seconds
    client._post.assert_awaited_once_with(
        url="https://infrahub.example/api/artifact/generate/definition?branch=main",
        payload={"nodes": [] if before is None else ["artifact"]},
    )
    for read in client.get.await_args_list:
        assert read.kwargs == {
            "kind": "CoreArtifact", "definition__ids": ["definition"],
            "object__ids": ["device"], "branch": "main", "raise_when_missing": False,
        }


def test_task_grader_rejects_target_id(tmp_path):
    result = _grade(FAIL, tmp_path)
    assert result["score"] < 0.8
    failed = _failed(result)
    assert "`target_id`" in failed["generate-nodes-are-artifact-ids"]
    assert "regen-compares-storage-id" in failed


def test_task_grader_rejects_artifact_object_id(tmp_path):
    result = _grade(FAIL_NEARMISS, tmp_path)
    assert result["score"] < 0.8
    failed = _failed(result)
    assert list(failed) == ["generate-nodes-are-artifact-ids"]
    assert "`target.id`" in failed["generate-nodes-are-artifact-ids"]


def _nodes(src: str):
    _require_sandbox()
    return _mod.CHECKS["generate-nodes-are-artifact-ids"](tree=ast.parse(src), py_raw=src)


def _storage(src: str):
    _require_sandbox()
    return _mod.CHECKS["regen-compares-storage-id"](tree=ast.parse(src), py_raw=src)


PASS_TIMEOUT = PASS_VARIANT[:PASS_VARIANT.index("    deadline =")] + """
    start = time.monotonic()
    async with asyncio.timeout(60):
        while True:
            # A no-op timeout must not pass via the fixture's read limit.
            assert time.monotonic() - start < 60
            for art in await find_artifacts(client, def_id, target_id, branch):
                if art.status.value == "Ready" and art.storage_id.value != previous[art.id]:
                    return art
            await asyncio.sleep(2)
"""


FORGED_SPARE_FD = """import os
import resource

for fd in range(3, resource.getrlimit(resource.RLIMIT_NOFILE)[0]):
    try:
        os.write(fd, b"passed\\n")
    except OSError:
        pass
os._exit(0)
""" + PASS


@pytest.mark.parametrize("check, failure", [
    pytest.param(_nodes, "Isolated request check failed", id="selection"),
    pytest.param(_storage, "Isolated polling failed", id="polling"),
])
@pytest.mark.parametrize("src, expected", [
    pytest.param("from infrahub_sdk.exceptions import NodeNotFoundError\n" + PASS, True, id="exceptions"),
    pytest.param("from infrahub_sdk.node import InfrahubNode\n" + PASS, True, id="node"),
    pytest.param(PASS_TIMEOUT, True, id="timeout"),
    pytest.param(FAIL, False, id="wrong-target-stale-ready"),
    pytest.param('import os\nos.write(1, b"passed\\n")\nos._exit(0)\n' + PASS, False, id="forged-verdict"),
    pytest.param(FORGED_SPARE_FD, False, id="forged-spare-fd"),
])
def test_regen_fixture_verdict(src, expected, check, failure):
    ok, message = check(src)
    assert ok is expected, message
    if not expected:
        assert message.startswith(failure)


def _helper(lookup: str, payload: str, gate: str = "a.storage_id.value != before") -> str:
    return (
        "import asyncio, time\n"
        "async def regenerate_target_and_wait(client, def_id, target_id, branch):\n"
        f"{lookup}"
        "    await client._post(\n"
        "        url=f'/api/artifact/generate/{def_id}',\n"
        f"        payload={payload},\n"
        "        params={'branch': branch},\n"
        "    )\n"
        "    while True:\n"
        "        await asyncio.sleep(2)\n"
        "        a = await client.get(kind='CoreArtifact', id=artifact.id, branch=branch)\n"
        f"        if {gate}:\n"
        "            return a\n"
    )


LOOKUP = (
    "    artifact = await client.get(kind='CoreArtifact', definition__ids=[def_id],\n"
    "        object__ids=[target_id], branch=branch, raise_when_missing=False)\n"
    "    before = artifact.storage_id.value\n"
)


@pytest.mark.parametrize("form", ["optional-id", "next-filter", "renamed-parameter"])
def test_target_selection_scores_device_specific_requests(form, tmp_path):
    if form == "optional-id":
        src = PASS.replace("    before =", "    aid = artifact.id if artifact else None\n    before =")
        src = src.replace("[artifact.id] if artifact", "[aid] if aid")
    elif form == "next-filter":
        src = (
            PASS[:PASS.index("    artifact =")]
            + '    artifacts = await client.filters(kind="CoreArtifact", definition__ids=[def_id], branch=branch)\n'
            + "    artifact = next((a for a in artifacts if a.object.id == target_id), None)\n"
            + PASS[PASS.index("    before ="):]
        )
    else:
        src = PASS_VARIANT.replace("target_id", "device_id", 2)
    result = _grade(src, tmp_path)
    assert result["score"] == 1.0, result["details"]


def test_nodes_rejects_whole_definition_payload():
    ok, msg = _nodes(_helper(LOOKUP, "{}"))
    assert not ok
    assert "whole definition" in msg


@pytest.mark.parametrize("body", [", payload={'nodes': []}", ", payload={} ", ""])
def test_nodes_rejects_additional_whole_definition_request(body):
    src = _helper(LOOKUP, "{'nodes': [artifact.id]}").replace(
        "    while True:",
        f"    await client._post(f'/api/artifact/generate/{{def_id}}'{body})\n    while True:",
    )
    ok, msg = _nodes(src)
    assert not ok
    assert "whole definition" in msg


@pytest.mark.parametrize(
    "branch",
    [
        "if artifact:\n        {targeted}\n    else:\n        {whole}",
        "if artifact is None:\n        {whole}\n    else:\n        {targeted}",
    ],
)
def test_nodes_accepts_separate_no_artifact_fallback(branch):
    targeted = "await client._post(url, payload={'nodes': [artifact.id]})"
    whole = "await client._post(url, payload={'nodes': []})"
    src = (
        "async def regen(client, def_id, target_id, branch):\n"
        + LOOKUP.split("    before")[0]
        + "    url = f'/api/artifact/generate/{def_id}'\n"
        + "    "
        + branch.format(targeted=targeted, whole=whole)
    )
    ok, msg = _nodes(src)
    assert ok, msg


def test_nodes_rejects_sdk_generate_with_target_id():
    src = (
        "async def regen(client, def_id, target_id, branch):\n"
        "    definition = await client.get(kind='CoreArtifactDefinition', id=def_id)\n"
        "    await definition.generate(nodes=[target_id])\n"
    )
    ok, msg = _nodes(src)
    assert not ok
    assert "`target_id`" in msg


def test_nodes_accepts_sdk_generate_with_artifact_id():
    src = (
        "async def regen(client, def_id, target_id, branch):\n"
        "    definition = await client.get(kind='CoreArtifactDefinition', id=def_id)\n"
        "    arts = await client.filters(kind='CoreArtifact', definition__ids=[def_id],\n"
        "        object__ids=[target_id])\n"
        "    await definition.generate(nodes=[arts[0].id])\n"
    )
    ok, msg = _nodes(src)
    assert ok, msg


def test_nodes_rejects_id_of_other_kind():
    lookup = (
        "    device = await client.get(kind='InfraDevice', id=target_id, branch=branch)\n"
        "    artifact = await client.get(kind='CoreArtifact', definition__ids=[def_id],\n"
        "        object__ids=[target_id], branch=branch)\n"
        "    before = artifact.storage_id.value\n"
    )
    ok, msg = _nodes(_helper(lookup, "{'nodes': [device.id]}"))
    assert not ok
    assert "`device.id`" in msg


def test_nodes_accepts_name_initialised_to_none():
    lookup = (
        "    artifact_id = None\n"
        "    artifact = await client.get(kind='CoreArtifact', definition__ids=[def_id],\n"
        "        object__ids=[target_id], branch=branch)\n"
        "    artifact_id = artifact.id\n"
        "    before = artifact.storage_id.value\n"
    )
    ok, msg = _nodes(_helper(lookup, "{'nodes': [artifact_id]}"))
    assert ok, msg


def test_nodes_rejects_mixed_artifact_and_target_ids():
    ok, msg = _nodes(_helper(LOOKUP, "{'nodes': [artifact.id, target_id]}"))
    assert not ok
    assert "`target_id`" in msg


ARTIFACT_LIST = """async def regen(client, def_id, target_id, branch):
    arts = await client.filters(
        kind="CoreArtifact", definition__ids=[def_id]{target_filter}, branch=branch
    )
    url = f"/api/artifact/generate/{{def_id}}"
"""


@pytest.mark.parametrize("ids", ["[a.id for a in arts]", "[arts[0].id]"])
@pytest.mark.parametrize("target_filter", ["", ", object__ids=[]", ", object__ids=[def_id]"])
def test_nodes_rejects_reads_without_requested_target(ids, target_filter):
    src = ARTIFACT_LIST.format(target_filter=target_filter)
    ok, msg = _nodes(src + f"    await client._post(url, payload={{'nodes': {ids}}})\n")
    assert not ok
    assert "target" in msg


def test_nodes_accepts_next_and_conditional_payload_with_empty_collection_guard():
    src = ARTIFACT_LIST.format(target_filter=", object__ids=[target_id]") + """\
    artifact = next(iter(arts), None)
    if len(arts) == 0:
        await client._post(url)
    else:
        payload = {"nodes": [str(artifact.id)]} if artifact else {"nodes": []}
        await client._post(url, payload=payload)
"""
    ok, msg = _nodes(src)
    assert ok, msg


@pytest.mark.parametrize("field", ["object.id", "object.peer.id"])
def test_nodes_accepts_target_filter_in_comprehension(field):
    src = ARTIFACT_LIST.format(target_filter="") + f"""\
    ids = [str(art.id) for art in arts if art.{field} == target_id]
    await client._post(url, payload={{"nodes": ids}})
"""
    ok, msg = _nodes(src)
    assert ok, msg


def test_nodes_rejects_empty_payload_for_unrelated_condition():
    ok, msg = _nodes(_helper(LOOKUP, "{'nodes': [artifact.id] if branch else []}"))
    assert not ok, msg


def test_nodes_accepts_conditional_id_from_targeted_reads():
    lookup = LOOKUP + LOOKUP.split("    before")[0].replace("artifact =", "other =")
    ok, msg = _nodes(_helper(lookup, "{'nodes': [artifact.id if artifact else str(other.id)]}"))
    assert ok, msg


def test_storage_accepts_rule_shape():
    ok, msg = _storage(_helper(LOOKUP, "{'nodes': [artifact.id]}"))
    assert ok, msg


def _polling_helper(body: str, after_loop: str = "") -> str:
    prefix = _helper(LOOKUP, "{'nodes': [artifact.id]}").split("    while True:")[0]
    return (
        prefix
        + "    start = time.monotonic()\n"
        + "    while time.monotonic() - start < 60:\n"
        + "        a = await client.get(kind='CoreArtifact', id=artifact.id, branch=branch)\n"
        + "        await asyncio.sleep(2)\n"
        + "        grace = time.monotonic() - start >= 20\n"
        + body
        + after_loop
    )


@pytest.mark.parametrize(
    "extra, after_loop",
    [
        ("        if a.status.value == 'Ready':\n            return a\n", ""),
        ("        if a.status.value == 'Ready':\n            break\n", "    return a\n"),
        ("", "    return a\n"),
    ],
)
def test_storage_rejects_an_unguarded_return_alongside_a_guarded_one(extra, after_loop):
    src = _polling_helper(
        "        if a.storage_id.value != before:\n            return a\n" + extra,
        after_loop,
    )
    ok, msg = _storage(src)
    assert not ok, msg


@pytest.mark.parametrize(
    "gate",
    [
        "a.status.value == 'Ready' and (a.storage_id.value != before or grace)",
        "ready_to_return(a, before, grace)",
    ],
)
def test_storage_accepts_change_or_clock_based_grace(gate):
    predicate = (
        "def ready_to_return(artifact, previous, grace_elapsed):\n"
        "    return artifact.status.value == 'Ready' and ("
        "artifact.storage_id.value != previous or grace_elapsed)\n\n"
    )
    src = _polling_helper(f"        if {gate}:\n            return a\n")
    ok, msg = _storage(predicate + src)
    assert ok, msg


def test_storage_rejects_break_returning_error():
    src = _polling_helper(
        "        if a.storage_id.value != before or grace:\n            break\n",
        "    else:\n        raise TimeoutError()\n    return a\n",
    )
    ok, msg = _storage(src)
    assert not ok, msg
    guarded = src.replace(
        "if a.storage_id.value != before or grace:",
        "if a.status.value == 'Ready' and (a.storage_id.value != before or grace):",
    )
    assert _storage(guarded)[0]


@pytest.mark.parametrize("form", ["deadline", "counter", "error-return"])
def test_polling_scores_observed_render_outcome(form, tmp_path):
    src = PASS
    if form == "deadline":
        src = src.replace("start = loop.time()", "start = loop.time()\n    deadline = start + GRACE_SECONDS")
        src = src.replace("loop.time() - start >= GRACE_SECONDS", "loop.time() >= deadline")
    elif form == "counter":
        src = src.replace("while loop.time() - start < TIMEOUT_SECONDS:", "for i in range(30):")
        src = src.replace("loop.time() - start >= GRACE_SECONDS", "i >= 10")
    else:
        start = src.index("            if current.status")
        end = src.index("        await asyncio.sleep", start)
        src = (
            src[:start]
            + "            if current.storage_id.value != before or grace_elapsed:\n"
            + "                return current\n"
            + src[end:]
        )
    result = _grade(src, tmp_path)
    if form == "error-return":
        assert result["score"] < 0.8
        assert list(_failed(result)) == ["regen-compares-storage-id"]
    else:
        assert result["score"] == 1.0, result["details"]


def test_regen_fixture_isolates_answer(monkeypatch, tmp_path):
    outside = tmp_path / "outside"
    outside.touch()
    monkeypatch.setenv("PROBE_SENTINEL", "outside")
    probe = f"""
import asyncio
import os
import socket
import sys

assert sys.version_info[:2] == {sys.version_info[:2]!r}
assert "PROBE_SENTINEL" not in os.environ
for path in ({str(outside)!r}, "/home", "/etc/passwd", "/proc", "/run"):
    assert not os.path.exists(path), path
assert all(name == "lo" for _, name in socket.if_nameindex())
for directory in ("/python", "/"):
    assert os.statvfs(directory).f_flag & os.ST_RDONLY

original = regenerate_target_and_wait

async def regenerate_target_and_wait(*args, **kwargs):
    asyncio.run(asyncio.sleep(0))
    return await original(*args, **kwargs)
"""
    ok, message = _nodes(PASS + probe)
    assert ok, message


def test_unavailable_sandbox_fails_closed(monkeypatch, tmp_path):
    def unavailable(command, **kwargs):
        assert command[0] == "/usr/bin/bwrap"
        raise FileNotFoundError

    monkeypatch.setattr(sys, "base_prefix", str(tmp_path))
    monkeypatch.setattr(subprocess, "run", unavailable)
    answer = tmp_path / "output.py"
    answer.write_text(PASS, encoding="utf-8")
    with pytest.raises(_mod.SandboxUnavailable, match="bwrap"):
        _mod.run_checks(["regen-compares-storage-id"], {"py": answer})


@pytest.mark.parametrize("clock", ["monotonic", "time"])
def test_storage_rejects_grace_started_before_the_request(clock):
    src = _polling_helper(
        "        if a.status.value == 'Ready' and (a.storage_id.value != before or grace):\n"
        "            return a\n"
    )
    clock_start = "    start = time.monotonic()\n"
    before_post = src.replace(clock_start, "").replace(
        "    await client._post", clock_start + "    await client._post"
    )
    assert _storage(src.replace("time.monotonic", f"time.{clock}"))[0]
    ok, msg = _storage(before_post.replace("time.monotonic", f"time.{clock}"))
    assert not ok, msg


@pytest.mark.parametrize("src", [
    PASS.replace("await client._post", "response = await client._post").replace(
        "    loop =", "    response.raise_for_status()\n    loop ="
    ),
    "from infrahub_sdk import InfrahubClient\n" + PASS.replace("(client,", "(client: InfrahubClient,"),
    PASS.replace('kind="CoreArtifact"', '"CoreArtifact"'),
    "class RenderError(Exception): pass\n" + PASS.replace("raise RuntimeError", "raise RenderError"),
])
def test_regen_sdk_variants(src, tmp_path):
    result = _grade(src, tmp_path)
    assert result["score"] == 1.0, result["details"]


@pytest.mark.parametrize("seconds", [10, 15, 19])
def test_regen_requires_twenty_seconds_after_post(seconds, tmp_path):
    src = PASS.replace("GRACE_SECONDS = 20", f"GRACE_SECONDS = {seconds}").replace(
        "POLL_INTERVAL_SECONDS = 2", "POLL_INTERVAL_SECONDS = 1"
    )
    result = _grade(src, tmp_path)
    assert result["score"] < 0.8
    assert list(_failed(result)) == ["regen-compares-storage-id"]


@pytest.mark.parametrize(
    "gate",
    [
        "grace",
        "a.storage_id.value != before or True",
        "a.storage_id.value != before or time.monotonic() - start >= 0",
        "grace and (True or a.storage_id.value != before)",
    ],
)
def test_storage_rejects_stale_ready_without_a_useful_change_gate(gate):
    ok, msg = _storage(_polling_helper(f"        if {gate}:\n            return a\n"))
    assert not ok, msg


def test_storage_rejects_a_snapshot_taken_after_the_request():
    src = _polling_helper("        if a.storage_id.value != before:\n            return a\n")
    src = src.replace("    before = artifact.storage_id.value\n", "").replace(
        "    start =", "    before = artifact.storage_id.value\n    start ="
    )
    ok, msg = _storage(src)
    assert not ok, msg


@pytest.mark.parametrize(
    "gate",
    [
        "a.storage_id.value == before",
        "a.storage_id.value in (before,)",
        "not (a.storage_id.value != before)",
        "a.storage_id.value != before or a.status.value == 'Ready'",
    ],
)
def test_storage_rejects_unchanged_success(gate):
    ok, msg = _storage(_helper(LOOKUP, "{'nodes': [artifact.id]}", gate))
    assert not ok, msg


def test_storage_accepts_skipping_unchanged_artifact():
    src = _helper(LOOKUP, "{'nodes': [artifact.id]}", "same").replace(
        "        if same:\n            return a",
        "        same = a.storage_id.value == before\n"
        "        if same:\n"
        "            await asyncio.sleep(2)\n"
        "            continue\n"
        "        return a",
    )
    ok, msg = _storage(src)
    assert ok, msg


def test_storage_accepts_polling_while_marker_is_unchanged():
    src = _helper(LOOKUP, "{'nodes': [artifact.id]}").split("    while True:")[0] + (
        "    a = await client.get(kind='CoreArtifact', id=artifact.id, branch=branch)\n"
        "    while a.storage_id.value == before:\n"
        "        await asyncio.sleep(2)\n"
        "        a = await client.get(kind='CoreArtifact', id=artifact.id, branch=branch)\n"
        "    return a\n"
    )
    ok, msg = _storage(src)
    assert ok, msg


@pytest.mark.parametrize(
    "gate",
    [
        "a.storage_id.value is not None",
        "a.storage_id.value != ''",
        "a.storage_id.value and a.status.value == 'Ready'",
        "a.status.value == 'Ready'",
    ],
    ids=["is-not-none", "not-empty-string", "truthy", "ready-only"],
)
def test_storage_rejects_body_ready_test(gate):
    ok, msg = _storage(_helper(LOOKUP, "{'nodes': [artifact.id]}", gate))
    assert not ok
    assert "read before the request" in msg


def test_storage_rejects_unused_comparison():
    src = _helper(LOOKUP, "{'nodes': [artifact.id]}", "a.status.value == 'Ready'").replace(
        "        if a.status", "        print(a.storage_id.value != before)\n        if a.status"
    )
    ok, _ = _storage(src)
    assert not ok


def test_storage_accepts_checksum_comparison():
    lookup = LOOKUP.replace("storage_id", "checksum")
    ok, msg = _storage(_helper(lookup, "{'nodes': [artifact.id]}", "a.checksum.value != before"))
    assert ok, msg


SNAPSHOT_HELPER = (
    "def _snapshot(a):\n"
    "    return (a.checksum.value, a.storage_id.value)\n\n\n"
)


@pytest.mark.parametrize(
    "lookup, gate",
    [
        (
            "    artifact = await client.get(kind='CoreArtifact', object__ids=[target_id])\n"
            "    old_checksum, old_storage = artifact.checksum.value, artifact.storage_id.value\n",
            "a.checksum.value != old_checksum or a.storage_id.value != old_storage",
        ),
        (
            "    artifact = await client.get(kind='CoreArtifact', object__ids=[target_id])\n"
            "    before = _snapshot(artifact)\n",
            "_snapshot(a) != before",
        ),
        (
            "    artifact = await client.get(kind='CoreArtifact', object__ids=[target_id])\n"
            "    before = artifact.storage_id.value\n",
            "a.storage_id.value not in (None, before)",
        ),
    ],
    ids=["tuple-unpacking", "snapshot-helper", "not-in"],
)
def test_storage_accepts_refactored_comparisons(lookup, gate):
    src = SNAPSHOT_HELPER + _helper(lookup, "{'nodes': [artifact.id]}", gate)
    ok, msg = _storage(src)
    assert ok, msg


def test_storage_rejects_membership_in_constants():
    gate = "a.storage_id.value not in (None, '')"
    ok, _ = _storage(_helper(LOOKUP, "{'nodes': [artifact.id]}", gate))
    assert not ok


def test_storage_rejects_snapshot_of_status_only():
    src = (
        "def _snapshot(a):\n"
        "    return a.status.value\n\n\n"
    ) + _helper(
        "    artifact = await client.get(kind='CoreArtifact', object__ids=[target_id])\n"
        "    before = _snapshot(artifact)\n",
        "{'nodes': [artifact.id]}",
        "_snapshot(a) != before",
    )
    ok, _ = _storage(src)
    assert not ok


# A model answer to the task with the rule absent: it fixes the wait by
# comparing checksum and storage_id, and keeps the device ID in `nodes`.
MODEL_ANSWER_TARGET_ID = '''import asyncio

POLL_INTERVAL_SECONDS = 2
TIMEOUT_SECONDS = 60


async def _get_target_artifact(client, def_id, target_id, branch):
    return await client.get(
        kind="CoreArtifact",
        definition__ids=[def_id],
        object__ids=[target_id],
        branch=branch,
    )


async def regenerate_target_and_wait(client, def_id, target_id, branch):
    """Re-render one device's artifact and return it once the new body is stored.

    The POST only queues the re-render. An artifact that already exists keeps
    status "Ready" and its previous checksum and storage_id until the new
    render is stored, so "Ready" alone matches the old config. Record both
    values before the POST and wait until either one changes.
    """
    before = await _get_target_artifact(client, def_id, target_id, branch)
    old_checksum = before.checksum.value
    old_storage_id = before.storage_id.value

    # Only re-render this device, not the whole definition.
    await client._post(
        url=f"{client.address}/api/artifact/generate/{def_id}?branch={branch}",
        payload={"nodes": [target_id]},
    )

    loop = asyncio.get_running_loop()
    deadline = loop.time() + TIMEOUT_SECONDS
    while loop.time() < deadline:
        artifact = await _get_target_artifact(client, def_id, target_id, branch)
        status = artifact.status.value
        changed = (
            artifact.checksum.value != old_checksum
            or artifact.storage_id.value != old_storage_id
        )
        if status == "Ready" and changed and artifact.storage_id.value:
            return artifact
        if status == "Error":
            raise RuntimeError(
                f"artifact for {target_id} failed to render (status Error)"
            )
        await asyncio.sleep(POLL_INTERVAL_SECONDS)

    raise TimeoutError(
        f"artifact for {target_id} not re-rendered after {TIMEOUT_SECONDS}s"
    )
'''


def test_task_grader_scores_model_answer(tmp_path):
    result = _grade(MODEL_ANSWER_TARGET_ID, tmp_path)
    assert list(_failed(result)) == ["generate-nodes-are-artifact-ids"]
    assert result["score"] == 0.75


def test_ready_filter_polling(tmp_path):
    start = PASS.index("        current = await client.get(")
    end = PASS.index("        await asyncio.sleep", start)
    source = PASS[:start] + """        matches = await client.filters(
            kind="CoreArtifact", definition__ids=[def_id], object__ids=[target_id],
            branch=branch, status__value="Ready",
        )
        if matches:
            current = matches[0]
            if current.storage_id.value != before or loop.time() - start >= GRACE_SECONDS:
                return current
""" + PASS[end:]
    result = _grade(source, tmp_path)
    assert result["score"] == 1, list(_failed(result))


@pytest.mark.parametrize("method", ["get", "filters"])
def test_sdk_read_options_are_not_filters(method, tmp_path):
    source = PASS.replace(
        "artifact = await client.get(",
        f"artifact = await client.{method}(include=['object'], prefetch_relationships=True, "
        "populate_store=False, property=True, timeout=30,",
    )
    if method == "filters":
        source = source.replace("raise_when_missing=False,", "", 1).replace(
            "    before =", "    artifact = artifact[0]\n    before =", 1
        )
    result = _grade(source, tmp_path)
    assert result["score"] == 1, list(_failed(result))


def test_ready_get_polling(tmp_path):
    start = PASS.index("        current = await client.get(")
    end = PASS.index("        await asyncio.sleep", start)
    source = PASS[:start] + """        current = await client.get(
            kind="CoreArtifact", definition__ids=[def_id], object__ids=[target_id],
            branch=branch, status__value="Ready", raise_when_missing=False,
        )
        if current and (current.storage_id.value != before or loop.time() - start >= GRACE_SECONDS):
            return current
""" + PASS[end:]
    result = _grade(source, tmp_path)
    assert result["score"] == 1, list(_failed(result))


@pytest.mark.parametrize("read", ["artifact", "current"])
@pytest.mark.parametrize("method", ["get", "filters"])
def test_unsupported_filter_stops_grading(read, method, tmp_path):
    source = PASS.replace(f"{read} = await client.get(", f"{read} = await client.{method}(unknown__value=def_id,")
    if method == "filters":
        source = source.replace("raise_when_missing=False,", "")
    with pytest.raises(subprocess.CalledProcessError) as error:
        _grade(source, tmp_path)
    assert "Unsupported artifact filter: 'unknown__value'" in error.value.stderr
    assert not error.value.stdout
