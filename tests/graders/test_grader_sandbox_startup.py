"""Every grader that runs a candidate in Bubblewrap reports a failed start the same way.

Six graders run a candidate answer in Bubblewrap: the shared module commit
grader (managing-checks), the teardown, batch lookup and empty input graders
(managing-generators), the schema-load sync grader (common) and the single-target regeneration grader
(managing-transforms). When the sandbox cannot start, each one must stop
before it scores, with one exception type, `SandboxUnavailable` from
`graders/common/bwrap_sandbox.py`, and a message that holds the error
Bubblewrap printed. Otherwise a contributor cannot tell what the host lacks,
and a test helper has to know four ways to recognise the same failure.

The stub below replaces `subprocess.run` for any command that starts
`/usr/bin/bwrap` (directly or behind `prlimit`). It returns exit status 1 and
writes `bwrap: missing libseccomp.so.2` to stderr, either as bytes on the
returned result (`stderr=PIPE`) or into the file object the caller passes.
Every other command runs unchanged.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADERS = _REPO_ROOT / "graders"
_SHARED = _GRADERS / "common" / "bwrap_sandbox.py"
_FIXTURES = Path(__file__).resolve().parent / "fixtures"

_BWRAP_ERROR = "bwrap: missing libseccomp.so.2"

_real_run = subprocess.run


def _starts_bwrap(command) -> bool:
    return isinstance(command, (list, tuple)) and "/usr/bin/bwrap" in [str(a) for a in command]


def _broken_bwrap(command, *args, **kwargs):
    if not _starts_bwrap(command):
        return _real_run(command, *args, **kwargs)
    stderr = kwargs.get("stderr")
    error = _BWRAP_ERROR.encode()
    if stderr is subprocess.PIPE:
        result = subprocess.CompletedProcess(command, 1, stdout=b"", stderr=error)
    else:
        if hasattr(stderr, "write"):
            stderr.write(error)
        result = subprocess.CompletedProcess(command, 1, stdout=b"", stderr=None)
    if kwargs.get("check"):
        result.check_returncode()
    return result


def _missing_bwrap(command, *args, **kwargs):
    if not _starts_bwrap(command):
        return _real_run(command, *args, **kwargs)
    raise FileNotFoundError(2, "No such file or directory", "/usr/bin/bwrap")


@pytest.fixture
def fresh_graders(monkeypatch):
    """Load each grader anew, so no startup result cached by another test counts."""
    for name, module in list(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if path and Path(path).resolve().is_relative_to(_GRADERS):
            monkeypatch.delitem(sys.modules, name)
    monkeypatch.syspath_prepend(str(_GRADERS / "common"))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _start_managing_checks(tmp_path: Path, monkeypatch) -> None:
    mod = _load("startup_managing_checks_lib", _GRADERS / "managing-checks" / "lib.py")
    fixtures = _FIXTURES / "managing-checks" / "shared-module-commit"
    mod.run_checks(
        ["shared-module-commit-relative-import"],
        fixtures / "output.yml",
        py_path=fixtures / "pass.py",
    )


def _start_managing_generators(tmp_path: Path, monkeypatch) -> None:
    mod = _load("startup_managing_generators_lib", _GRADERS / "managing-generators" / "lib.py")
    raw = (_FIXTURES / "managing-generators" / "output-source-lineage" / "compliant.md.txt").read_text()
    mod.check_output_source_lineage({"raw": raw})


def _start_batch_lookups(tmp_path: Path, monkeypatch) -> None:
    mod = _load("startup_batch_lookups_lib", _GRADERS / "managing-generators" / "lib.py")
    answer = tmp_path / "output.py"
    fixtures = _FIXTURES / "managing-generators" / "batch-lookups"
    answer.write_text((fixtures / "compliant.py.txt").read_text(), encoding="utf-8")
    mod.run_checks(["batch-lookups-batched-reads"], answer)


def _start_empty_input(tmp_path: Path, monkeypatch) -> None:
    mod = _load("startup_empty_input_lib", _GRADERS / "managing-generators" / "lib.py")
    fixtures = _FIXTURES / "managing-generators" / "empty-input-raises"
    mod.run_checks(["empty-input-reclaims"], fixtures / "compliant_reclaim.py.txt")


def _start_common(tmp_path: Path, monkeypatch) -> None:
    # The thread count normally comes from Linux /usr/bin/ps.
    monkeypatch.setattr(subprocess, "check_output", lambda *args, **kwargs: b"1\n")
    mod = _load("startup_common_lib", _GRADERS / "common" / "lib.py")
    mod.run_checks(
        ["schema-load-safe-wait"],
        _FIXTURES / "common" / "schema-load-sync" / "pass.md",
    )


def _start_managing_transforms(tmp_path: Path, monkeypatch) -> None:
    mod = _load("startup_managing_transforms_lib", _GRADERS / "managing-transforms" / "lib.py")
    # The runner binds the interpreter's runtime directory; a system prefix is refused first.
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path))
    answer = tmp_path / "output.py"
    answer.write_text("async def regen(client):\n    return None\n", encoding="utf-8")
    mod.run_checks(["regen-compares-storage-id"], {"py": answer})


_GRADER_STARTS = {
    "managing-checks": _start_managing_checks,
    "managing-generators": _start_managing_generators,
    "managing-generators-batch-lookups": _start_batch_lookups,
    "managing-generators-empty-input": _start_empty_input,
    "common": _start_common,
    "managing-transforms": _start_managing_transforms,
}


def _assert_shared_failure(exc: BaseException, expected: str) -> None:
    kind = type(exc)
    assert kind.__name__ == "SandboxUnavailable", f"{kind.__module__}.{kind.__qualname__}: {exc}"
    # One class for every grader: the shared module is registered in sys.modules once.
    home = getattr(sys.modules.get(kind.__module__), "__file__", None)
    assert home and Path(home).resolve() == _SHARED.resolve(), f"{kind.__module__} from {home}"
    assert issubclass(kind, Exception), "a failed start must not be SystemExit"
    assert expected in str(exc), str(exc)


@pytest.mark.usefixtures("fresh_graders")
@pytest.mark.parametrize("grader", sorted(_GRADER_STARTS))
def test_bwrap_start_failure_reports_the_bwrap_error(grader, tmp_path, monkeypatch):
    """Issue #353's reproduction: Bubblewrap exits 1 and prints why."""
    monkeypatch.setattr(subprocess, "run", _broken_bwrap)
    with pytest.raises(BaseException) as raised:
        _GRADER_STARTS[grader](tmp_path, monkeypatch)
    _assert_shared_failure(raised.value, _BWRAP_ERROR)


@pytest.mark.usefixtures("fresh_graders")
@pytest.mark.parametrize("grader", sorted(_GRADER_STARTS))
def test_missing_bwrap_reports_the_launch_error(grader, tmp_path, monkeypatch):
    """No `/usr/bin/bwrap` at all: same exception, and no score."""
    monkeypatch.setattr(subprocess, "run", _missing_bwrap)
    with pytest.raises(BaseException) as raised:
        _GRADER_STARTS[grader](tmp_path, monkeypatch)
    _assert_shared_failure(raised.value, "/usr/bin/bwrap")


def _shared():
    return _load("startup_bwrap_sandbox", _SHARED)


def _failing_startup(shared):
    def startup():
        raise shared.SandboxUnavailable(f"Bubblewrap startup failed: {_BWRAP_ERROR}")

    return startup


def test_test_helper_fails_in_ci(monkeypatch):
    """A broken runner fails the suite in CI, with the startup check's message."""
    shared = _shared()
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception, match="missing libseccomp"):
        shared.require_in_tests(_failing_startup(shared))


def test_test_helper_skips_locally(monkeypatch):
    shared = _shared()
    monkeypatch.delenv("CI", raising=False)
    with pytest.raises(pytest.skip.Exception, match="missing libseccomp"):
        shared.require_in_tests(_failing_startup(shared))


def test_test_helper_runs_when_the_sandbox_starts(monkeypatch):
    shared = _shared()
    calls = []
    monkeypatch.setenv("CI", "true")
    shared.require_in_tests(lambda: calls.append(True))
    assert calls == [True]


def test_trial_layout_test_has_no_per_task_sandbox_cases():
    """test_grader_sandbox.py handles a failed start once, not per task."""
    source = (Path(__file__).resolve().parent / "test_grader_sandbox.py").read_text()
    for task in ("generator-output-source-lineage", "check-shared-module-stock-image"):
        assert f'task == "{task}"' not in source, task


def test_sandbox_requirements_described_once():
    """dev/guides/running-evals.md states the host requirements of the sandbox in one place."""
    guide = (_REPO_ROOT / "dev" / "guides" / "running-evals.md").read_text()
    paragraphs = [p for p in guide.split("\n\n") if "user namespaces" in p.lower()]
    assert len(paragraphs) == 1, paragraphs


def test_shared_module_imports_without_pytest():
    """Graders run in a skillgrade trial without pytest, so only the helper may import it."""
    module = ast.parse(_SHARED.read_text())
    imported = set()
    for node in module.body:
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "pytest" not in imported, sorted(imported)
