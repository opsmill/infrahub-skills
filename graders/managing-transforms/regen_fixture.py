"""Trusted fake client and clock. Run only inside the grader's Bubblewrap namespace."""

import asyncio
import contextlib
import resource
import sys
import time
from types import SimpleNamespace


class Client:
    address = "https://infrahub.example"

    def __init__(self, outcome, delay):
        self.outcome = outcome
        self.delay = delay
        self.seconds = 0
        self.posted = None
        self.reads = 0
        self.original = self.artifact("old")
        self.current = self.artifact("new" if outcome == "changed" else "old")

    def artifact(self, marker):
        return SimpleNamespace(
            id="artifact",
            object=SimpleNamespace(id="device", peer=SimpleNamespace(id="device")),
            status=SimpleNamespace(value="Ready"),
            storage_id=SimpleNamespace(value=marker),
            checksum=SimpleNamespace(value="digest-" + marker),
        )

    def clock(self):
        return self.seconds

    async def sleep(self, seconds):
        self.seconds += seconds

    async def _post(self, *args, **kwargs):
        self.seconds += self.delay
        self.posted = self.seconds
        # A cached SDK object can change in place. Snapshot its values before posting.
        self.original.storage_id.value = "updated"
        self.original.checksum.value = "digest-updated"

    async def get(self, **kwargs):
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

    async def filters(self, **kwargs):
        return [await self.get(**kwargs)]


def run(helper, client):
    global active_client
    active_client = client
    # All fixture operations complete synchronously, including simulated sleeps.
    coroutine = helper(client, "definition", "device", "main")
    try:
        coroutine.send(None)
    except StopIteration as result:
        return result.value
    raise ValueError("unexpected suspension")


def polling(helper):
    for outcome in ("changed", "unchanged", "error"):
        for delay in (0, 25):
            client = Client(outcome, delay)
            try:
                result = run(helper, client)
            except (TimeoutError, RuntimeError):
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


if __name__ == "__main__":
    for limit, value in (
        (resource.RLIMIT_CPU, 2),
        (resource.RLIMIT_AS, 256 * 1024 * 1024),
        (resource.RLIMIT_FSIZE, 4096),
        (resource.RLIMIT_NPROC, 0),
        (resource.RLIMIT_NOFILE, 32),
    ):
        resource.setrlimit(limit, (value, value))
    # Install before imports so aliases also see the simulated clock.
    time.monotonic = lambda: active_client.clock()
    asyncio.sleep = lambda seconds: active_client.sleep(seconds)
    asyncio.get_running_loop = asyncio.get_event_loop = lambda: SimpleNamespace(time=time.monotonic)
    namespace = {}
    with contextlib.redirect_stdout(None):
        exec(compile(sys.stdin.read(), "output.py", "exec"), namespace)  # noqa: S102
        passed = polling(namespace["regenerate_target_and_wait"])
    if passed:
        print("passed")
