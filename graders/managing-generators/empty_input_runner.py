"""Run the empty-rack scenarios only inside the grader's Bubblewrap namespace."""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import sys
from types import ModuleType, SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sandbox_lockdown import lock_down  # noqa: E402


class GroupContext:
    def __init__(self, previous):
        self.tracked = set()
        # Give the answer a mutable copy, separate from the expected membership.
        self.group = SimpleNamespace(members=SimpleNamespace(peer_ids=list(previous))) if previous else None

    async def get_group(self, store_peers=False):
        return self.group

    async def add_related_nodes(self, ids, update_group_context=None):
        if update_group_context is not False:
            self.tracked.update(ids)

    # The task accepts both calls with the previous member IDs.
    add_related_groups = add_related_nodes


def install_sdk_stubs():
    sdk = sys.modules["infrahub_sdk"] = ModuleType("infrahub_sdk")
    for name in ("generator", "node", "exceptions", "client"):
        module = ModuleType(f"infrahub_sdk.{name}")
        sys.modules[module.__name__] = module
        setattr(sdk, name, module)
    sdk.generator.InfrahubGenerator = sdk.InfrahubGenerator = type("InfrahubGenerator", (), {})
    sdk.node.InfrahubNode = sdk.InfrahubNode = type("InfrahubNode", (), {})
    sdk.client.InfrahubClient = sdk.InfrahubClient = SimpleNamespace
    sdk.exceptions.NodeNotFound = sdk.exceptions.NodeNotFoundError = type("NodeNotFoundError", (Exception,), {})


async def run(generator_class, previous):
    context = GroupContext(previous)
    logger = logging.getLogger("pod_racks")
    generator = generator_class()
    generator.client = SimpleNamespace(group_context=context, log=logger)
    generator.logger = logger
    pod = {"id": "pod-1", "name": {"value": "pod-1"}, "racks": {"edges": []}}
    # Also support generators handed the rack list directly.
    data = {"TopologyPod": {"edges": [{"node": pod}]}, "racks": pod["racks"]["edges"]}
    scenario = "with a previous group" if previous else "with no previous group"
    error = None
    try:
        await generator.generate(data)
    except Exception as exc:
        error = (
            f"generate() raises on empty input {scenario}, which fails the run: {type(exc).__name__}: {exc}. "
            "Finish normally on empty input."
        )

    expected = set(previous)
    missing = expected - context.tracked
    extra = context.tracked - expected
    if not error and (missing or extra):
        reason = "no guard that re-claims the previous members" if not context.tracked else "wrong membership"
        error = f"{reason} {scenario}: {len(missing)} missing, {len(extra)} unexpected IDs."
    if missing:
        return f"{error} Re-claim the group's members before generate() returns early."
    return error


async def main(source):
    # The event loop must own its wakeup socketpair before lock-down.
    lock_down()
    install_sdk_stubs()
    module = sys.modules["answer"] = ModuleType("answer")
    try:
        exec(compile(source, "output.py", "exec", dont_inherit=True), vars(module))
        classes = [
            cls for cls in vars(module).values()
            if isinstance(cls, type) and inspect.iscoroutinefunction(getattr(cls, "generate", None))
        ]
        if len(classes) != 1:
            return "Expected one generator class with async generate()"
        # Vary IDs and size so a fixed list cannot stand in for the previous group.
        for previous in (("leaf-1", "leaf-2", "leaf-3"), ("leaf-7", "leaf-8", "leaf-9", "leaf-10"), ()):
            if error := await run(classes[0], previous):
                return error
    except Exception as exc:
        return f"Could not load the generator: {type(exc).__name__}: {exc}"
    return "passed"


if __name__ == "__main__":
    # Keep candidate prints out of the verdict, including during module load.
    with os.fdopen(os.dup(1), "w") as out:
        os.dup2(2, 1)
        print(asyncio.run(main(sys.stdin.read()))[:512], file=out)
