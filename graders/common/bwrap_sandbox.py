"""Start a candidate answer in Bubblewrap, and report a failed start one way.

Four graders run a candidate in Bubblewrap: the shared module commit grader
(managing-checks), the teardown grader (managing-generators), the
schema-load sync grader (common) and the single-target regeneration grader
(managing-transforms). This module holds what they share:

* the isolation options of the ``bwrap`` command (``command``);
* the start of the process, with a time limit the caller sets (``run``);
* the startup check, its exception and its message (``require_start``,
  ``SandboxUnavailable``);
* the pytest helper that skips locally and fails in CI (``require_in_tests``).

Each grader keeps its own mounts, environment variables, resource limits,
system call filter, known correct answer and scoring. A failed start raises
``SandboxUnavailable`` before any score; after the startup check passes, a
candidate that fails or is stopped is the grader's to score.

The skill graders load this file by path under the module name
``bwrap_sandbox``, and ``graders/common/`` imports it by that name, so every
grader in one process shares one ``SandboxUnavailable`` class. The module
imports nothing outside the standard library: it runs in a skillgrade trial,
which has no pytest.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from typing import NamedTuple

BWRAP = "/usr/bin/bwrap"

# Every grader's sandbox starts with these options. --clearenv comes before any
# --setenv a caller adds, because bwrap applies options in order.
ISOLATION = (
    "--unshare-all",
    "--unshare-user",
    "--disable-userns",
    "--die-with-parent",
    "--new-session",
    "--cap-drop",
    "ALL",
    "--clearenv",
)

_STDERR_LIMIT = 4096


class SandboxUnavailable(RuntimeError):
    """The grader could not start its sandbox. Do not assign a score."""


class Result(NamedTuple):
    returncode: int
    stdout: bytes
    stderr: bytes


def command(
    options: Sequence[str], argv: Sequence[str], *, prefix: Sequence[str] = ()
) -> list[str]:
    """``prefix`` (a resource limiter), then bwrap, the shared isolation, the
    caller's mounts and environment, a read-only root, and the program."""
    return [*prefix, BWRAP, *ISOLATION, *options, "--remount-ro", "/", "--", *argv]


def run(
    cmd: Sequence[str],
    *,
    timeout: float,
    input: bytes | None = None,
    stdout_limit: int = 1048576,
) -> Result:
    """Run ``cmd`` with an empty environment and no host working directory.

    Output goes to regular files, so the caller's ``RLIMIT_FSIZE`` also caps
    a noisy candidate. ``subprocess.TimeoutExpired`` propagates with the
    output read so far in ``output``: only the caller knows whether a timeout
    is a failed start or a stopped candidate.
    A launch that fails with ``OSError`` is never the candidate's doing, so it
    raises ``SandboxUnavailable``.
    """
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.run(
                list(cmd),
                input=input,
                stdin=subprocess.DEVNULL if input is None else None,
                env={},
                cwd="/",
                stdout=out,
                stderr=err,
                timeout=timeout,
            )
        except OSError as exc:
            raise SandboxUnavailable(f"Could not launch {BWRAP}: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            out.seek(0)
            exc.output = out.read(stdout_limit)
            raise
        out.seek(0)
        err.seek(0)
        return Result(process.returncode, out.read(stdout_limit), err.read(_STDERR_LIMIT))


def unavailable(reason: str, stderr: bytes = b"") -> SandboxUnavailable:
    """The startup exception, holding what Bubblewrap printed."""
    detail = stderr.decode(errors="replace").strip()
    return SandboxUnavailable(f"{reason}: {detail}" if detail else reason)


def require_start(
    cmd: Sequence[str],
    *,
    timeout: float,
    accept: Callable[[Result], bool],
    input: bytes | None = None,
    what: str = "Bubblewrap startup",
) -> Result:
    """Run a known correct answer and raise ``SandboxUnavailable`` unless
    ``accept`` passes its result."""
    try:
        result = run(cmd, timeout=timeout, input=input)
    except subprocess.TimeoutExpired as exc:
        raise SandboxUnavailable(f"{what} timed out after {timeout} s") from exc
    if not accept(result):
        raise unavailable(f"{what} failed (exit {result.returncode})", result.stderr)
    return result


def require_in_tests(startup: Callable[[], object]) -> None:
    """Run ``startup``; on ``SandboxUnavailable`` skip the test, or fail it in CI.

    CI installs Bubblewrap, so there a failed start is a defect in a runner,
    not a missing host requirement.
    """
    import pytest

    try:
        startup()
    except SandboxUnavailable as exc:
        if "CI" in os.environ:
            pytest.fail(str(exc))
        pytest.skip(str(exc))
