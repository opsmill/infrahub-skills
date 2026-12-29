"""Run only inside the lineage grader's Bubblewrap namespace."""

from __future__ import annotations

import asyncio
import ctypes
import os
import resource
import socket
import sys
from types import SimpleNamespace


def lock_down():
    # The event loop already owns its wakeup socketpair. Allow no new
    # sockets, process creation, namespace changes or program launches.
    if os.getpid() != 2 or set(os.environ) - {"PWD"} or os.path.exists("/proc/self"):
        raise RuntimeError("unexpected namespace or environment")
    if not os.statvfs("/").f_flag & os.ST_RDONLY:
        raise RuntimeError("writable root")
    if socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("unexpected network interfaces")
    for limit, value in (
        (resource.RLIMIT_AS, 128 << 20), (resource.RLIMIT_CPU, 2),
        (resource.RLIMIT_FSIZE, 1024), (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_NOFILE, 32),
    ):
        resource.setrlimit(limit, (value, value))

    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ctypes.c_void_p
    ctx = ctypes.c_void_p(lib.seccomp_init(0))  # kill on any unlisted syscall
    if not ctx:
        raise RuntimeError("cannot create syscall filter")
    allowed = (
        "read write close fstat newfstatat statx lseek openat getdents64 readlink "
        "mmap mprotect munmap mremap brk madvise futex clock_gettime gettimeofday "
        "rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack getpid gettid getrandom "
        "epoll_wait epoll_pwait epoll_ctl recvfrom sendto exit exit_group"
    )
    for name in allowed.split():
        number = lib.seccomp_syscall_resolve_name(name.encode())
        if number < 0 or lib.seccomp_rule_add(ctx, 0x7FFF0000, number, 0):
            raise RuntimeError("cannot configure syscall filter")
    if lib.seccomp_load(ctx):
        raise RuntimeError("cannot load syscall filter")


KINDS = ("DcimInterface", "DcimDevice")
OFFICES = ("office-a", "office-b")


class Node:
    def __init__(self, client, kind, owner, index, properties):
        self.client = client
        self.kind = kind
        self.id = f"{kind}-{index}"
        source = SimpleNamespace(id=owner) if properties and owner else None
        self.name = SimpleNamespace(value=f"renamed-{index}", source=source)
        self.description = SimpleNamespace(value="[office Alpha]" if index == 1 else "edited")

    def get_kind(self):
        return self.kind

    def delete(self):
        self.client.deleted.append((self.kind, self.id))

    def save(self, **kwargs):
        self.client.saved = True


def asynchronous(method):
    async def wrapped(*args, **kwargs):
        return method(*args, **kwargs)
    return wrapped


class AsyncNode(Node):
    delete = asynchronous(Node.delete)
    save = asynchronous(Node.save)


class Client:
    node_type = Node

    def __init__(self):
        self.deleted = []
        self.saved = False

    def filters(
        self, kind, *, property=False, name__source__id=None, only=None, populate_store=True,
        include=None, exclude=None, branch=None, at=None, timeout=None, offset=0, limit=None,
        fragment=None, prefetch_relationships=False, partial_match=False, parallel=False,
        order=None, include_metadata=False, query_name=None, priority=None,
    ):
        return [
            self.node_type(self, kind, owner, i, property)
            for i, owner in enumerate((OFFICES[0], OFFICES[1], None, OFFICES[0], OFFICES[1]))
            if name__source__id is None or name__source__id == owner
        ][offset:][:limit]

    all = filters

    def get(self, kind, *, id, raise_when_missing=True, **options):
        for node in Client.filters(self, kind, **options):
            if node.id == id:
                return node
        if raise_when_missing:
            raise LookupError(id)
        return None

    def delete(self, kind, id, branch=None, timeout=None):
        self.deleted.append((kind, id))


class AsyncClient(Client):
    node_type = AsyncNode
    filters = asynchronous(Client.filters)
    all = filters
    get = asynchronous(Client.get)
    delete = asynchronous(Client.delete)


async def main():
    lock_down()
    namespace = {"asyncio": asyncio, "__name__": "answer"}
    try:
        exec(sys.stdin.read(), namespace)
        teardown = namespace["teardown_office"]
        is_async = asyncio.iscoroutinefunction(teardown)
        for offset, office in enumerate(OFFICES):
            client = AsyncClient() if is_async else Client()
            if is_async:
                await teardown(client, office)
            else:
                teardown(client, office)
            if client.saved:
                return "save"
            for kind in KINDS:
                expected = sorted(f"{kind}-{i}" for i in (offset, offset + 3))
                if sorted(key for k, key in client.deleted if k == kind) != expected:
                    return kind
            if len(client.deleted) != 4:
                return "extra"
    except Exception:
        return "error"
    return "passed"


if __name__ == "__main__":
    # Reserve the original output for the verdict before installing seccomp.
    with os.fdopen(os.dup(1), "w") as verdict:
        os.dup2(2, 1)
        print(asyncio.run(main()), file=verdict)
