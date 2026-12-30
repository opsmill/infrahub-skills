"""Lock-down shared by the Bubblewrap runners of this grader.

Imported only inside the namespace that ``_run_isolated`` in ``lib.py``
starts. Call ``lock_down`` after every import the runner needs: it allows no
new sockets, process creation, namespace changes or program launches.
"""

from __future__ import annotations

import ctypes
import os
import resource
import socket


def lock_down(memory: int = 128 << 20, cpu: int = 2, output: int = 1024):
    # The event loop already owns its wakeup socketpair. Allow no new
    # sockets, process creation, namespace changes or program launches.
    if os.getpid() != 2 or set(os.environ) - {"PWD"} or os.path.exists("/proc/self"):
        raise RuntimeError("unexpected namespace or environment")
    if not os.statvfs("/").f_flag & os.ST_RDONLY:
        raise RuntimeError("writable root")
    if socket.if_nameindex() != [(1, "lo")]:
        raise RuntimeError("unexpected network interfaces")
    for limit, value in (
        (resource.RLIMIT_AS, memory), (resource.RLIMIT_CPU, cpu),
        (resource.RLIMIT_FSIZE, output), (resource.RLIMIT_CORE, 0),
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
