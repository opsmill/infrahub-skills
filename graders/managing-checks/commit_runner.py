"""Load one check inside the Bubblewrap namespace created by lib.py."""

import ctypes
import importlib
import inspect
import json
import os
import resource
import socket
import sys


def lock_down():
    # Verify the namespace before loading anything from the synthetic checkout.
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
        "exit exit_group"
    )
    for name in allowed.split():
        number = lib.seccomp_syscall_resolve_name(name.encode())
        if number < 0 or lib.seccomp_rule_add(ctx, 0x7FFF0000, number, 0):
            raise RuntimeError("cannot configure syscall filter")
    if lib.seccomp_load(ctx):
        raise RuntimeError("cannot load syscall filter")


def main():
    result_fd = os.dup(1)
    os.dup2(2, 1)
    lock_down()
    prefix, module, package = json.load(sys.stdin)
    sys.path.insert(0, "/repo" if prefix else "/repo/commits/sample")
    planner = prefix + package + ".allocation"
    expected = [f"[{planner}:first]", f"[{planner}:second]"]
    try:
        check = importlib.import_module(prefix + module).CheckVlanPlan()
        outcome = check.validate(data={"vlan_pool_state": {"edges": []}})
        if inspect.iscoroutine(outcome):
            # The planner is synchronous. Never start an I/O loop inside seccomp.
            try:
                outcome.send(None)
            except StopIteration:
                pass
            else:
                outcome.close()
                raise ValueError("validation suspended")
        messages = [entry["message"] for entry in check.errors]
        passed = len(messages) == 2 and sorted(
            [token for token in expected if token in message] for message in messages
        ) == [[token] for token in expected]
    except Exception:
        passed = False
    os.write(result_fd, json.dumps(passed).encode())


if __name__ == "__main__":
    main()
