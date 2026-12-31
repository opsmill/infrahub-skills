"""Tests for the shared-module-commit-relative-import check in managing-checks (#205).

The worker imports a check as `commits.<sha>.checks.<file>` with only the
repository directory on sys.path, so a package at the repository root is
`commits.<sha>.<pkg>` there: `from ..pkg import x` reaches it and an absolute
`import pkg` does not. `infrahubctl` and the pytest plugin import the same file
as `checks.<file>` with the repository root on sys.path, where the reverse
holds. The check passes only an answer that does both, guarded.

The four fixtures under fixtures/managing-checks/shared-module-commit/:

- pass: `try: from ..netdomain...` / `except ImportError: from netdomain...`
- pass-variant: explicit imports selected by the worker package prefix.
- fail: the absolute import alone, which the installed-package rule teaches and
  which fails in the stock worker.
- fail-nearmiss: the pass fixture with one dot instead of two. It keeps the
  relative import, the package name and the absolute fallback, but `.netdomain`
  binds to `commits.<sha>.checks.netdomain`, the wrong package.
"""

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_GRADER_DIR = _REPO_ROOT / "graders" / "managing-checks"
_FIXTURES = (
    Path(__file__).resolve().parent / "fixtures" / "managing-checks" / "shared-module-commit"
)

_spec = importlib.util.spec_from_file_location(
    "managing_checks_lib_shared_commit", _GRADER_DIR / "lib.py"
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

check = _mod.check_shared_module_commit_relative_import
CONFIG = yaml.safe_load((_FIXTURES / "output.yml").read_text())


@pytest.fixture(scope="module")
def commit_sandbox():
    _mod._sandbox.require_in_tests(_mod.require_commit_sandbox)


def _task_checks() -> list[str]:
    """The CHECKS list the task grader runs, read without importing the script."""
    tree = ast.parse((_GRADER_DIR / "check_shared_module_commit.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("check_shared_module_commit.py defines no CHECKS")


def _run_fixture(case: str) -> dict:
    return _mod.run_checks(
        _task_checks(), _FIXTURES / "output.yml", py_path=_FIXTURES / f"{case}.py"
    )


def _check(src: str, config: dict | None = None) -> tuple[bool, str]:
    return check(CONFIG if config is None else config, tree=ast.parse(src), py_raw=src)


def _with_validate(imports: str, planner: str = "plan") -> str:
    return f"""{imports}
from infrahub_sdk.checks import InfrahubCheck

class CheckVlanPlan(InfrahubCheck):
    def validate(self, data):
        for message in {planner}(data):
            self.log_error(message)
"""


def _entry(result: dict) -> dict:
    (entry,) = [
        e for e in result["checks"] if e["name"] == "shared-module-commit-relative-import"
    ]
    return entry


def test_task_grader_runs_the_check():
    assert "shared-module-commit-relative-import" in _task_checks()
    assert _mod.CHECKS["shared-module-commit-relative-import"].func is check
    assert "vlan-plan-registration" in _task_checks()
    # A failure of any check must drop the score under 0.8.
    assert len(_task_checks()) <= 4


@pytest.mark.parametrize("defect", [
    "unrelated-package",
    "unrelated-package-also-watched",
    "empty-registration",
    "wrong-query-name",
    "wrong-class-name",
    "wrong-transform-class",
    "wrong-query-binding",
])
@pytest.mark.usefixtures("commit_sandbox")
def test_task_grader_requires_the_vlan_plan_setup(tmp_path, defect):
    config = yaml.safe_load((_FIXTURES / "output.yml").read_text())
    source = (_FIXTURES / "pass.py").read_text()
    watch_files = config["python_transforms"][0]["watch"]["files"]
    if defect.startswith("unrelated-package"):
        source = source.replace("netdomain", "otherpkg")
        watch_files[:] = ["otherpkg"] if defect == "unrelated-package" else ["netdomain", "otherpkg"]
    elif defect == "empty-registration":
        config["check_definitions"] = [{}]
    elif defect == "wrong-query-name":
        config["queries"][0]["name"] = "other_query"
    elif defect == "wrong-class-name":
        config["check_definitions"][0]["class_name"] = "OtherCheck"
    elif defect == "wrong-transform-class":
        config["python_transforms"][0]["class_name"] = "OtherTransform"
    else:
        source = source.replace('query = "vlan_pool_state"', 'query = "other_query"')
    output = tmp_path / "output.yml"
    output.write_text(yaml.safe_dump(config))
    python = tmp_path / "output.py"
    python.write_text(source)
    result = _mod.run_checks(_task_checks(), output, py_path=python)
    assert result["score"] < 0.8, result
    failing_check = (
        "shared-module-commit-relative-import" if defect.startswith("unrelated-package")
        else "vlan-plan-registration"
    )
    assert any(entry["name"] == failing_check and not entry["passed"] for entry in result["checks"])


@pytest.mark.usefixtures("commit_sandbox")
def test_task_grader_rejects_query_field_on_check_definition(tmp_path):
    config = yaml.safe_load((_FIXTURES / "output.yml").read_text())
    config["check_definitions"][0]["query"] = "vlan_pool_state"
    output = tmp_path / "output.yml"
    output.write_text(yaml.safe_dump(config))

    result = _mod.run_checks(_task_checks(), output, py_path=_FIXTURES / "pass.py")

    assert result["score"] < 0.8, result
    assert [
        entry["name"] for entry in result["checks"] if not entry["passed"]
    ] == ["no-query-field-in-check-def"]


# --- The four fixtures ------------------------------------------------------


@pytest.mark.parametrize("case", ["pass", "pass-variant"])
@pytest.mark.usefixtures("commit_sandbox")
def test_compliant_fixtures_score_one(case):
    result = _run_fixture(case)
    assert result["score"] == 1.0, result


@pytest.mark.usefixtures("commit_sandbox")
def test_violating_fixture_fails_on_the_absolute_only_import():
    result = _run_fixture("fail")
    assert result["score"] < 0.8
    entry = _entry(result)
    assert not entry["passed"]
    assert "absolutely only" in entry["message"]


@pytest.mark.usefixtures("commit_sandbox")
def test_near_miss_fails_on_the_single_dot():
    result = _run_fixture("fail-nearmiss")
    assert result["score"] < 0.8
    entry = _entry(result)
    assert not entry["passed"]
    assert "single dot" in entry["message"]


@pytest.mark.parametrize("extra_import", [
    "from .netdomain import allocation",
    "from . import netdomain",
])
def test_unconditional_single_dot_fails_even_with_a_fallback(extra_import):
    source = (
        "try:\n    from ..netdomain.allocation import plan\n"
        "except ImportError:\n    from netdomain.allocation import plan\n"
        f"{extra_import}\n"
    )
    ok, msg = _check(source)
    assert not ok and "single dot" in msg


# --- Boundaries -------------------------------------------------------------


def test_relative_only_fails_for_local_runs():
    ok, msg = _check("from ..netdomain.allocation import plan\n")
    assert not ok and "fallback" in msg


def test_both_imports_unconditional_at_module_level_fail():
    src = (
        "from ..netdomain.allocation import plan\n"
        "from netdomain.allocation import plan\n"
    )
    ok, msg = _check(src)
    assert not ok and "unconditionally" in msg


@pytest.mark.parametrize("source", [
    "if __package__:\n    from ..netdomain import allocation\n"
    "if __package__:\n    from netdomain import allocation\n",
    "try:\n    from ..netdomain import allocation\nexcept ImportError:\n    pass\n"
    "try:\n    from netdomain import allocation\nexcept ImportError:\n    pass\n",
    "try:\n    from ..netdomain import allocation\n"
    "finally:\n    from netdomain import allocation\n",
])
def test_imports_must_share_a_fallback(source):
    ok, msg = _check(source)
    assert not ok and "same fallback" in msg


def test_sys_path_edit_fails():
    src = (
        "import sys\n"
        "sys.path.insert(0, '..')\n"
        "try:\n    from ..netdomain import allocation\n"
        "except ImportError:\n    from netdomain import allocation\n"
    )
    ok, msg = _check(src)
    assert not ok and "sys.path" in msg


@pytest.mark.usefixtures("commit_sandbox")
def test_package_truthiness_cannot_distinguish_nested_check_loads():
    source = (
        "if __package__:\n"
        "    from ..netdomain.allocation import plan\n"
        "else:\n"
        "    from netdomain.allocation import plan\n"
    )
    ok, msg = _check(_with_validate(source))
    assert not ok and "same fallback" in msg


@pytest.mark.parametrize(("exception", "expected"), [
    ("ModuleNotFoundError", False),
    ("ImportError", True),
    ("(ValueError, ImportError)", True),
    ("Exception", True),
    ("BaseException", True),
])
@pytest.mark.usefixtures("commit_sandbox")
def test_fallback_must_catch_beyond_top_level_import_error(exception, expected):
    source = (
        "try:\n    from ..netdomain.allocation import plan\n"
        f"except {exception}:\n    from netdomain.allocation import plan\n"
    )
    ok, msg = _check(_with_validate(source))
    assert ok == expected, msg


@pytest.mark.usefixtures("commit_sandbox")
def test_bare_except_catches_the_local_import_error(tmp_path):
    source = (
        "try:\n    from ..netdomain import allocation\n"
        "except:\n    from netdomain import allocation\n"
    )
    worker, local = _load_in_both_contexts(tmp_path, source)
    assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
    assert local.stdout.strip() == "netdomain.allocation", local.stderr
    ok, msg = _check(_with_validate(source, "allocation.plan"))
    assert ok, msg


def _load_in_both_contexts(tmp_path, source, check_module="checks.sample"):
    """Run only hand-authored compatibility samples in isolated namespaces."""
    checkout = tmp_path / "commits" / "sample"
    (checkout / "netdomain").mkdir(parents=True)
    (checkout / "netdomain" / "allocation.py").write_text("")
    check_path = checkout.joinpath(*check_module.split(".")).with_suffix(".py")
    check_path.parent.mkdir(parents=True, exist_ok=True)
    check_path.write_text(source)
    return tuple(
        subprocess.run(
            [sys.executable, "-E", "-c", f"from {name} import allocation; print(allocation.__name__)"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        for cwd, name in [(tmp_path, f"commits.sample.{check_module}"), (checkout, check_module)]
    )


@pytest.mark.parametrize("source", [
    "try:\n    from ..netdomain import allocation\nexcept ImportError:\n    from netdomain import allocation",
    "try:\n    from netdomain import allocation\nexcept ModuleNotFoundError:\n    from ..netdomain import allocation",
    "if __package__.startswith('commits.'):\n    from ..netdomain import allocation\nelse:\n    from netdomain import allocation",
    "if __package__ and __package__.startswith('commits.'):\n    from ..netdomain import allocation\nelse:\n    from netdomain import allocation",
    "if not __name__.startswith('commits.'):\n    from netdomain import allocation\nelse:\n    from ..netdomain import allocation",
])
@pytest.mark.usefixtures("commit_sandbox")
def test_explicit_imports_resolve_in_both_loaders(tmp_path, source):
    worker, local = _load_in_both_contexts(tmp_path, source)
    assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
    assert local.stdout.strip() == "netdomain.allocation", local.stderr
    ok, msg = _check(_with_validate(source, "allocation.plan"))
    assert ok, msg


@pytest.mark.parametrize("source", [
    "try:\n    from ..netdomain import allocation\nexcept ImportError:\n    import netdomain.allocation",
    "try:\n    from ..netdomain import allocation\nexcept ImportError:\n    from netdomain import other",
    "if __package__.startswith('commits.'):\n    from netdomain import allocation\nelse:\n    from ..netdomain import allocation",
    "if __package__ and __package__.startswith('commits.'):\n    from netdomain import allocation\nelse:\n    from ..netdomain import allocation",
    "try:\n    from ..netdomain import allocation\nexcept ModuleNotFoundError:\n    pass\n"
    "except ValueError:\n    from netdomain import allocation",
])
@pytest.mark.usefixtures("commit_sandbox")
def test_invalid_explicit_pair_fails(source):
    assert not _check(_with_validate(source, "allocation.plan"))[0]


@pytest.mark.parametrize("source", [
    "from importlib import import_module\n"
    "def helper():\n"
    "    try: return import_module('..netdomain.allocation', package=__package__)\n"
    "    except ImportError: return import_module('netdomain.allocation')\n"
    "allocation = helper()",
    "from importlib import import_module\n"
    "class Check:\n"
    "    def validate(self):\n"
    "        if __package__.startswith('commits.'):\n"
    "            allocation = import_module('..netdomain.allocation', package=__package__)\n"
    "        else:\n"
    "            allocation = import_module('netdomain.allocation')\n"
    "        return allocation",
    "import importlib\nprefix = __package__.rpartition('.')[0]\n"
    "allocation = importlib.import_module(f'{prefix}.netdomain.allocation' if prefix else 'netdomain.allocation')",
    "try: from ..netdomain import allocation\nexcept ImportError: from netdomain import allocation\n"
    "importlib.import_module('.netdomain.allocation', package=__package__)",
])
@pytest.mark.usefixtures("commit_sandbox")
def test_dynamic_imports_fail_task(tmp_path, source):
    path = tmp_path / "output.py"
    path.write_text(source + '\nclass CheckVlanPlan: query = "vlan_pool_state"\n')
    result = _mod.run_checks(_task_checks(), _FIXTURES / "output.yml", py_path=path)
    assert result["score"] == 0.75
    assert "explicit from imports" in _entry(result)["message"]


def test_a_comment_or_string_does_not_supply_the_relative_import():
    src = (
        "# from ..netdomain.allocation import plan\n"
        "NOTE = 'from ..netdomain.allocation import plan'\n"
        "from netdomain.allocation import plan\n"
    )
    ok, msg = _check(src)
    assert not ok and "absolutely only" in msg


def test_three_dots_from_checks_overshoots_the_commit():
    src = (
        "try:\n    from ...netdomain.allocation import plan\n"
        "except ImportError:\n    from netdomain.allocation import plan\n"
    )
    ok, _ = _check(src)
    assert not ok


@pytest.mark.usefixtures("commit_sandbox")
def test_a_deeper_check_file_needs_three_dots():
    config = {
        "check_definitions": [{"file_path": "checks/vlan/check_vlan_plan.py"}],
        "python_transforms": [{"name": "t", "watch": {"files": ["netdomain"]}}],
    }
    src = (
        "try:\n    from ...netdomain.allocation import plan\n"
        "except ImportError:\n    from netdomain.allocation import plan\n"
    )
    ok, msg = _check(_with_validate(src), config)
    assert ok, msg


def test_the_package_has_to_be_the_watched_one():
    src = (
        "try:\n    from ..otherpkg.allocation import plan\n"
        "except ImportError:\n    from otherpkg.allocation import plan\n"
    )
    ok, _ = _check(src)
    assert not ok


@pytest.mark.parametrize(("package", "expected"), [("allocation", False), ("netdomain", True)])
@pytest.mark.usefixtures("commit_sandbox")
def test_watch_file_path_identifies_the_root_package(package, expected):
    config = {"python_transforms": [{"watch": {"files": ["./netdomain/allocation.py"]}}]}
    src = (
        f"try:\n    from ..{package} import plan\n"
        f"except ImportError:\n    from {package} import plan\n"
    )
    ok, msg = _check(_with_validate(src), config)
    assert ok == expected, msg


def test_no_source_fails_closed():
    assert not check(CONFIG, tree=None, py_raw="")[0]


@pytest.mark.parametrize("guard", [
    'if (__package__ or "").startswith("commits."):',
    '_IN_WORKER = __name__.startswith("commits.")\nif _IN_WORKER:',
])
@pytest.mark.usefixtures("commit_sandbox")
def test_guard_expressions_score_one_in_both_loaders(tmp_path, guard):
    source = (_FIXTURES / "pass-variant.py").read_text().replace(
        'if __package__.startswith("commits."):', guard
    )
    path = tmp_path / "output.py"
    path.write_text(source)
    result = _mod.run_checks(_task_checks(), _FIXTURES / "output.yml", py_path=path)
    assert result["score"] == 1.0, result

    path.write_text(source.replace('startswith("commits.")', 'startswith("checks")'))
    reversed_result = _mod.run_checks(_task_checks(), _FIXTURES / "output.yml", py_path=path)
    assert reversed_result["score"] < 0.8 and not _entry(reversed_result)["passed"], reversed_result


@pytest.mark.parametrize("change", [
    "plan = None",
    "if __name__.startswith('commits.'): plan = None",
    "if not __name__.startswith('commits.'): plan = None",
    "import socket; socket.socket()",
    "import os; os.fork()",
    "open('/file', 'w')",
    "raise SystemExit(0)",
    "print('x' * 4096)",
])
@pytest.mark.usefixtures("commit_sandbox")
def test_failed_or_rebound_imports_lose_the_task(tmp_path, change):
    path = tmp_path / "output.py"
    path.write_text((_FIXTURES / "pass.py").read_text() + "\n" + change + "\n")
    result = _mod.run_checks(_task_checks(), _FIXTURES / "output.yml", py_path=path)
    assert result["score"] < 0.8 and not _entry(result)["passed"], result


@pytest.mark.usefixtures("commit_sandbox")
def test_isolated_load_hides_host_files_and_credentials(tmp_path, monkeypatch):
    secret = tmp_path / "secret"
    secret.write_text("private")
    monkeypatch.setenv("TEST_TOKEN", "private")
    source = (_FIXTURES / "pass.py").read_text() + (
        "\nimport os\n"
        "assert 'TEST_TOKEN' not in os.environ\n"
        f"assert not os.path.exists({str(secret)!r})\n"
        "assert not os.path.exists('/etc/passwd')\n"
    )
    ok, message = _check(source)
    assert ok, message


@pytest.mark.parametrize("failure", [FileNotFoundError(), subprocess.TimeoutExpired("bwrap", 5)])
def test_sandbox_failure_has_no_host_fallback(monkeypatch, failure):
    def unavailable(command, **kwargs):
        assert command[0] == "/usr/bin/bwrap"
        raise failure

    _mod.require_commit_sandbox.cache_clear()
    monkeypatch.setattr(subprocess, "run", unavailable)
    with pytest.raises(_mod.SandboxUnavailable, match="/usr/bin/bwrap|timed out"):
        _run_fixture("pass")


def test_terminated_candidate_loses_score(commit_sandbox, monkeypatch):
    _mod.require_commit_sandbox()
    monkeypatch.setattr(_mod, "_load_commit", lambda *args, **kwargs: None)
    result = _run_fixture("pass")
    assert result["score"] == 0.75
    assert "candidate sandbox terminated" in _entry(result)["message"]


@pytest.mark.parametrize(
    ("names", "valid"),
    [
        ("NodeNotFoundError", True),
        ("(GraphQLError, NodeNotFoundError as Missing, SchemaNotFoundError)", True),
        ("NodeNotFound", False),
        ("NodeNotFound as NodeNotFoundError", False),
    ],
)
def test_sdk_exception_imports_in_both_loaders(commit_sandbox, names, valid):
    source = f"from infrahub_sdk.exceptions import {names}\n" + (_FIXTURES / "pass.py").read_text()
    ok, message = _check(source)
    assert ok is valid, message
    if not valid:
        assert "must load and log each planner message" in message


@pytest.mark.parametrize("variant", ["local", "sdk", "silent", "worker-only", "local-only", "partial"])
def test_validate_logs_planner_messages_in_both_loaders(commit_sandbox, tmp_path, variant):
    source = (_FIXTURES / "pass.py").read_text()
    if variant == "local":
        source = """from infrahub_sdk.checks import InfrahubCheck

class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data):
        try:
            from ..netdomain.allocation import plan
        except ImportError:
            from netdomain.allocation import plan
        for message in plan(data):
            self.log_error(message)
"""
    elif variant == "sdk":
        source = "from infrahub_sdk.exceptions import GraphQLError\n" + source
    elif variant == "silent":
        source = source.replace("self.log_error(message=problem)", "pass")
    elif variant == "partial":
        source = source.replace("plan(data)", "plan(data)[:1]")
    else:
        guard = "__name__.startswith('commits.')"
        if variant == "local-only":
            guard = "not " + guard
        source = source.replace("self.log_error", f"if {guard}: self.log_error")
    path = tmp_path / "output.py"
    path.write_text(source)
    result = _mod.run_checks(_task_checks(), _FIXTURES / "output.yml", py_path=path)
    assert result["score"] == (1.0 if variant in {"local", "sdk"} else 0.75), result

@pytest.mark.parametrize(
    ("before", "after", "score"),
    [
        ("for problem", "self.log_info(message='checking')\n        for problem", 1.0),
        ("def validate", "async def validate", 1.0),
        ("for problem", "print('checking')\n        for problem", 1.0),
        ("for problem", "if not data: return\n        for problem", 1.0),
        ("message=problem", "message=f'VLAN plan: {problem}'", 1.0),
        ("import InfrahubCheck", "import InfrahubCheck\nfrom infrahub_sdk import InfrahubClient", 1.0),
        ("self, data:", "self, *, data:", 1.0),
        ("self.log_error", "self.log_info", 0.75),
        ("for problem", "print('true', flush=True)\n        raise SystemExit(0)\n        for problem", 0.75),
        ("message=problem", "message=plan(data)[0]", 0.75),
    ],
)
def test_validate_sdk_compatibility(commit_sandbox, tmp_path, before, after, score):
    source = (_FIXTURES / "pass.py").read_text()
    assert before in source
    path = tmp_path / "output.py"
    path.write_text(source.replace(before, after))
    result = _mod.run_checks(_task_checks(), _FIXTURES / "output.yml", py_path=path)
    assert result["score"] == score, result
