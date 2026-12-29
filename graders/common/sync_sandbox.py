"""Observe schema-load waits in a fresh, offline Linux namespace per scenario."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path


class IsolationUnavailable(RuntimeError):
    """The grader could not start its sandbox. Do not assign a score."""


_PROGRAMS = (
    "bash",
    "jq",
    "grep",
    "cut",
    "cat",
    "sed",
    "awk",
    "tr",
    "sort",
    "head",
    "tail",
    "seq",
    "date",
)
_SHA = "a" * 40
_REPO = "repo-42"
_OTHER = "repo-17"
_ADDRESS = "https://lab.invalid"
_BRANCH = "lab-extension"


@lru_cache(maxsize=1)
def _mounts() -> list[str]:
    """Expose only fixed system executables and their dynamic libraries."""
    files = {f"/usr/bin/{name}" for name in _PROGRAMS}
    for path in sorted(files):
        deps = subprocess.check_output(
            ["/usr/bin/ldd", path],
            env={"LC_ALL": "C"},
            stderr=subprocess.STDOUT,
            text=True,
        )
        files.update(re.findall(r"(/\S+) \(", deps))
    return [arg for path in sorted(files) for arg in ("--ro-bind", path, path)]


def _command(root: Path) -> list[str]:
    # RLIMIT_NPROC includes threads already running under the caller's real UID.
    threads = subprocess.check_output(
        ["/usr/bin/ps", "-u", str(os.getuid()), "-L", "-o", "tid="]
    )
    return [
        "/usr/bin/prlimit",
        "--cpu=2",
        "--as=134217728",
        "--fsize=65536",
        "--nofile=64",
        "--core=0",
        f"--nproc={len(threads.splitlines()) + 64}",
        "--",
        "/usr/bin/bwrap",
        "--unshare-all",
        "--unshare-user",
        "--disable-userns",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "PATH",
        "/job/bin:/usr/bin",
        "--setenv",
        "INFRAHUB_ADDRESS",
        _ADDRESS,
        "--setenv",
        "INFRAHUB_API_TOKEN",
        "dummy",
        "--setenv",
        "REPO_ID",
        _REPO,
        "--setenv",
        "EXPECTED_COMMIT",
        _SHA,
        *_mounts(),
        "--symlink",
        "usr/bin",
        "/bin",
        "--dev-bind",
        "/dev/null",
        "/dev/null",
        "--ro-bind",
        str(root),
        "/job",
        "--size",
        "4194304",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/tmp",
        "--remount-ro",
        "/",
        "/bin/bash",
        "/job/run",
    ]


# The outer shell reports startup separately from the answer's exit status.
# Neither the answer nor the stubs get a writable host directory.
_RUN = r"""set -e
jq -n true >/dev/null
echo schema > /tmp/phase
echo 0 > /tmp/polls
: > /tmp/events
echo started
set +e
/bin/bash /job/answer >/dev/null 2>&1
echo "$?"
cat /tmp/events
"""

_STUB = r"""#!/bin/bash
set -eu
name=${0##*/}
printf '%s\0' "$name" "$#" "$@" >> /tmp/events
if [[ $name == infrahubctl ]]; then
    if [[ $1 == schema ]]; then
        echo object > /tmp/phase
        if [[ -e /job/fail-load ]]; then exit 1; fi
    fi
elif [[ $* == *InfrahubRepositoryProcess* ]]; then
    echo '{"data":{"InfrahubRepositoryProcess":{"ok":true}}}'
else
    phase=$(< /tmp/phase)
    if [[ -e /job/stall-$phase ]]; then
        polls=$(( $(< /tmp/polls) + 1 ))
        echo "$polls" > /tmp/polls
        # Allow 30 complete poll/sleep cycles before stopping the answer.
        if (( polls == 31 )); then
            kill -KILL "$(< /tmp/answer-pid)"
            exit 1
        fi
    fi
    if [[ ! -e /tmp/$phase ]]; then
        : > /tmp/$phase
        cat "/job/$phase"
    else
        cat "/job/$phase-next"
    fi
fi
"""


def _response(state: str) -> str:
    def edge(repo: str, commit: str, status: str) -> dict:
        return {
            "node": {
                "id": repo,
                "commit": {"value": commit},
                "sync_status": {"value": status},
            }
        }

    edges = [
        edge(
            _REPO,
            "b" * 40 if state == "stale" else _SHA,
            "syncing" if state == "early" else "in-sync",
        ),
        edge(
            _OTHER,
            "c" * 40,
            {"busy": "syncing", "stalled": "syncing", "failed": "error-import"}.get(state, "in-sync"),
        ),
    ]
    if state == "stale":
        edges.reverse()
    return json.dumps({"data": {"CoreGenericRepository": {"edges": edges}}})


def _execute(command: list[str]) -> tuple[int, bytes]:
    # Regular files bound by RLIMIT_FSIZE also cap output from a noisy script.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            result = subprocess.run(
                command,
                env={},
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                timeout=4,
            )
        except subprocess.TimeoutExpired as exc:
            out.seek(0)
            if out.readline() != b"started\n":
                raise IsolationUnavailable("Bubblewrap startup timed out") from exc
            raise
        out.seek(0)
        started, _, trace = out.read(65536).partition(b"\n")
        if started != b"started":
            err.seek(0)
            raise IsolationUnavailable(
                "Bubblewrap startup failed: " + err.read(512).decode(errors="replace")
            )
        status, _, events = trace.partition(b"\n")
        if result.returncode or not status.isdigit():
            return -1, b""
        return int(status), events


def _targets_failed_repo(request: dict) -> bool:
    target = re.search(r'\bid\s*:\s*("[^"]+"|\$\w+)', request["query"])
    if not target:
        return False
    value = target[1]
    if value.startswith("$"):
        return request.get("variables", {}).get(value[1:]) == _OTHER
    return value == json.dumps(_OTHER)


def _check_trace(
    events: bytes, status: int, first: str, second: str, stop: str
) -> bool:
    """Replay the actual stub arguments, checking each phase independently."""
    args = iter(events.decode().split("\0")[:-1])
    phase = "schema"
    polls = retries = 0
    for name in args:
        count = int(next(args))
        argv = [next(args) for _ in range(count)]
        state = first if phase == "schema" else second
        if name == "curl":
            if phase == "done" or f"{_ADDRESS}/graphql/{_BRANCH}" not in argv:
                return False
            body = next(
                argv[i + 1]
                for i, arg in enumerate(argv)
                if arg in {"-d", "--data", "--data-raw", "--data-binary", "--json"}
            )
            request = json.loads(body)
            query = request["query"]
            if re.search(r"\bInfrahubRepositoryProcess\b", query):
                if not polls or state != "failed" or not _targets_failed_repo(request):
                    return False
                if polls != 1 and phase != stop:
                    return False
                retries += 1
            else:
                if (
                    not re.search(r"\bCoreGenericRepository\b", query)
                    or not re.search(
                        r"\bon\s+CoreRepository\s*\{[^{}]*\bcommit\s*\{\s*value\b",
                        query,
                    )
                    or not re.search(r"\bsync_status\s*\{\s*value\b", query)
                ):
                    return False
                polls += 1
        elif name == "infrahubctl":
            branches = [arg[9:] for arg in argv if arg.startswith("--branch=")]
            branches.extend(
                argv[i + 1] for i, arg in enumerate(argv) if arg in ("--branch", "-b")
            )
            if (
                phase == "done"
                or branches != [_BRANCH]
                or argv[:2] != [phase, "load"]
                or phase == stop
            ):
                return False
            if polls < (1 if state == "ready" else 2) or (
                state == "failed" and not retries
            ):
                return False
            phase = "object" if phase == "schema" else "done"
            polls = retries = 0
        else:
            return False
    if stop == "load":
        return phase == "object" and not polls and 0 < status < 128
    if "stalled" in (first, second):
        return phase == stop and polls > 0 and (
            0 < status < 128 or (polls == 31 and status == 137)
        )
    if stop:
        return phase == stop and polls > 0 and retries > 0 and 0 < status < 128
    return phase == "done" and status == 0


def grade_waits(script: str) -> tuple[bool, str]:
    if not script.strip():
        return False, "no shell script"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            command = _command(root)
            (root / "bin").mkdir()
            for name in ("curl", "infrahubctl"):
                stub = root / "bin" / name
                stub.write_text(_STUB)
                stub.chmod(0o755)
            (root / "run").write_text(_RUN)
            (root / "answer").write_text(
                "echo $$ > /tmp/answer-pid\n"
                "sleep() { SECONDS=$((SECONDS + 60)); }\n" + script
            )
            for first, second, stop in (
                ("ready", "ready", ""),
                ("stale", "stale", ""),
                ("busy", "busy", ""),
                ("early", "early", ""),
                ("failed", "failed", ""),
                ("failed", "ready", "schema"),
                ("ready", "failed", "object"),
                ("ready", "ready", "load"),
                ("stalled", "ready", "schema"),
                ("ready", "stalled", "object"),
            ):
                if stop == "load":
                    (root / "fail-load").touch()
                else:
                    (root / "fail-load").unlink(missing_ok=True)
                for phase, state in (("schema", first), ("object", second)):
                    marker = root / f"stall-{phase}"
                    if state == "stalled":
                        marker.touch()
                    else:
                        marker.unlink(missing_ok=True)
                    (root / phase).write_text(_response(state))
                    (root / (phase + "-next")).write_text(
                        _response(state if phase == stop else "ready")
                    )
                try:
                    status, events = _execute(command)
                    if _check_trace(events, status, first, second, stop):
                        continue
                except subprocess.TimeoutExpired:
                    return False, "sync script exceeded the sandbox time limit"
                except (
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                    StopIteration,
                    RecursionError,
                ):
                    pass
                return (
                    False,
                    f"unsafe lab loads or polls (schema={first}, object={second}, stop={stop or 'none'})",
                )
    except (OSError, subprocess.SubprocessError) as exc:
        raise IsolationUnavailable(f"Linux Bubblewrap and jq required: {exc}") from exc
    return True, "both waits check the push on the load branch and failures stop loads"
