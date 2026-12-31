"""Trusted fake client and clock. Run only inside the grader's Bubblewrap namespace."""

import asyncio
import contextlib
import mmap
import os
import resource
import sys
import time
from types import ModuleType, SimpleNamespace


def response():
    return SimpleNamespace(status_code=200, raise_for_status=lambda: None)


class UnsupportedFilter(Exception):
    """The simulation cannot evaluate this artifact query."""


class NodeNotFoundError(Exception):
    """SDK exception for a missing node."""


class InfrahubNode(SimpleNamespace):
    """SDK node with just the fields the scenario supplies."""


def matches(artifact, filters):
    for key in filters:
        if key not in {"object__ids", "definition__ids", "id", "status__value"}:
            raise UnsupportedFilter(key)
    return (
        artifact.object.id in filters.get("object__ids", [artifact.object.id])
        and "definition" in filters.get("definition__ids", ["definition"])
        and artifact.id == filters.get("id", artifact.id)
        and artifact.status.value == filters.get("status__value", artifact.status.value)
    )


class Client:
    address = "https://infrahub.example"

    def __init__(self, outcome, delay):
        self.outcome = outcome
        self.delay = delay
        self.seconds = 0
        self.deadline = None
        self.posted = None
        self.reads = 0
        self.original = self.artifact("old")
        self.current = self.artifact("new" if outcome == "changed" else "old")

    def artifact(self, marker):
        return InfrahubNode(
            id="artifact",
            object=SimpleNamespace(id="device", peer=SimpleNamespace(id="device")),
            status=SimpleNamespace(value="Ready"),
            storage_id=SimpleNamespace(value=marker),
            checksum=SimpleNamespace(value="digest-" + marker),
        )

    def clock(self):
        return self.seconds

    @contextlib.asynccontextmanager
    async def timeout(self, delay):
        # Helpers run synchronously. Check deadlines when a simulated await advances time.
        previous = self.deadline
        if delay is not None:
            deadline = self.seconds + max(0, delay)
            self.deadline = min(previous, deadline) if previous is not None else deadline
        try:
            yield
        finally:
            self.deadline = previous

    def advance(self, seconds):
        self.seconds += seconds
        if self.deadline is not None and self.seconds >= self.deadline:
            self.seconds = self.deadline
            raise TimeoutError

    async def sleep(self, seconds):
        self.advance(seconds)

    async def _post(self, *args, **kwargs):
        self.advance(self.delay)
        self.posted = self.seconds
        # A cached SDK object can change in place. Snapshot its values before posting.
        self.original.storage_id.value = "updated"
        self.original.checksum.value = "digest-updated"
        return response()

    def _poll_artifact(self):
        if self.posted is None:
            return self.original
        self.reads += 1
        if self.reads > 100:
            raise TimeoutError
        if self.seconds - self.posted < 4:
            return self.artifact("old")
        if self.outcome == "error":
            self.current.status.value = "Error"
        return self.current

    def _artifacts(self, kind):
        return [self._poll_artifact()]

    async def filters(
        self, kind, at=None, branch=None, timeout=None, populate_store=True, offset=None, limit=None,
        include=None, exclude=None, fragment=False, prefetch_relationships=False, partial_match=False,
        property=False, parallel=False, order=None, include_metadata=False, query_name=None, priority=None,
        only=None, **filters,
    ):
        return [artifact for artifact in self._artifacts(kind) if matches(artifact, filters)]

    async def get(self, kind, raise_when_missing=True, **kwargs):
        artifacts = await self.filters(kind, **kwargs)
        return artifacts[0] if len(artifacts) == 1 else None


def run(helper, client, target="device", branch="main"):
    global active_client
    active_client = client
    # All fixture operations complete synchronously, including simulated sleeps.
    coroutine = helper(client, "definition", target, branch)
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise ValueError("unexpected suspension")


class DeviceClient(Client):
    """Two devices share one definition. Exercise both positions in the result."""

    def __init__(self, target):
        super().__init__("changed", 0)
        self.target = target
        self.requests = []
        self.artifacts = []
        for device in ("router", "switch"):
            artifact = self.artifact("old")
            artifact.id = "config-" + device
            artifact.object.id = artifact.object.peer.id = device
            self.artifacts.append(artifact)

    def _artifacts(self, kind):
        if kind != "CoreArtifact":
            raise ValueError(kind)
        if self.requests:
            raise PollStarted
        return self.artifacts

    async def get(self, kind, **kwargs):
        if kind == "CoreArtifactDefinition":
            return InfrahubNode(generate=self.generate)
        if kind == "InfraDevice":
            return InfrahubNode(id=kwargs["id"])
        return await super().get(kind, **kwargs)

    async def generate(self, nodes=None):
        self.requests.append(list(nodes or []))

    async def _post(self, url, payload=None, **kwargs):
        if "/api/artifact/generate/definition" in url:
            body = payload or kwargs.get("json") or kwargs.get("data") or kwargs.get("body") or {}
            await self.generate(body.get("nodes"))
        return response()


class PollStarted(Exception):
    """The polling check exercises reads after the requests separately."""


def selection(helper):
    for target, branch in (("router", "main"), ("switch", ""), ("switch", "main")):
        client = DeviceClient(target)
        try:
            run(helper, client, target, branch)
        except PollStarted:
            pass
        if client.requests != [["config-" + target]]:
            return False
    return True


def polling(helper):
    for outcome in ("changed", "unchanged", "error"):
        for delay in (0, 25):
            client = Client(outcome, delay)
            try:
                result = run(helper, client)
            except UnsupportedFilter:
                raise
            except Exception as exc:
                if client.current.status.value != "Error" and not isinstance(exc, (TimeoutError, RuntimeError)):
                    return False
                if outcome == "changed" or client.posted is None:
                    return False
                if outcome == "unchanged" and client.seconds - client.posted < 20:
                    return False
                continue
            if result is None and outcome != "changed" and client.posted is not None:
                if client.seconds - client.posted >= 60:
                    continue
            if result is not client.current or outcome == "error" or client.posted is None:
                return False
            elapsed = client.seconds - client.posted
            if outcome == "changed" and not 4 <= elapsed < 20:
                return False
            if outcome == "unchanged" and not 20 <= elapsed <= 60:
                return False
    return True


def evaluate():
    # Install before imports so aliases also see the simulated clock.
    sdk = ModuleType("infrahub_sdk")
    sdk.__path__ = []
    sdk.InfrahubClient = Client
    sdk.exceptions = ModuleType("infrahub_sdk.exceptions")
    sdk.exceptions.NodeNotFoundError = NodeNotFoundError
    sdk.node = ModuleType("infrahub_sdk.node")
    sdk.node.InfrahubNode = InfrahubNode
    sys.modules[sdk.__name__] = sdk
    sys.modules[sdk.exceptions.__name__] = sdk.exceptions
    sys.modules[sdk.node.__name__] = sdk.node
    time.time = time.monotonic = lambda: active_client.clock()
    asyncio.sleep = lambda seconds: active_client.sleep(seconds)
    asyncio.timeout = lambda delay: active_client.timeout(delay)
    asyncio.get_running_loop = asyncio.get_event_loop = lambda: SimpleNamespace(time=time.monotonic)
    namespace = {}
    exec(compile(sys.stdin.read(), "output.py", "exec"), namespace)  # noqa: S102
    helper = namespace.get("regenerate_target_and_wait") or namespace.get("regen")
    return selection(helper) if sys.argv[1] == "selection" else polling(helper)


def main():
    # Only the parent keeps the verdict descriptor. A pipe to the parent would
    # give the answer another writable descriptor, so use an anonymous mapping.
    result_fd = os.dup(1)
    os.dup2(2, 1)
    with mmap.mmap(-1, 4096) as result:
        child = os.fork()
        for limit, value in (
            (resource.RLIMIT_CPU, 2),
            (resource.RLIMIT_AS, 256 * 1024 * 1024),
            (resource.RLIMIT_FSIZE, 4096),
            (resource.RLIMIT_NPROC, 0),
            (resource.RLIMIT_NOFILE, 32),
        ):
            resource.setrlimit(limit, (value, value))
        if child == 0:
            os.close(result_fd)
            try:
                if evaluate():
                    result.write(b"passed\n")
            except UnsupportedFilter as exc:
                result.write(f"unsupported:{exc}\n".encode()[:len(result)])
            return

        _, status = os.waitpid(child, 0)
        if status:
            sys.exit(1)
        message = result[:].rstrip(b"\x00")
        os.write(result_fd, message)
        if message.startswith(b"unsupported:"):
            sys.exit(2)


if __name__ == "__main__":
    main()
