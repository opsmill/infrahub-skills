"""Tests for the shared-module-commit-relative-import check in managing-checks (#205).

The worker imports a check as `commits.<sha>.checks.<file>` with only the
repository directory on sys.path, so a package at the repository root is
`commits.<sha>.<pkg>` there: `from ..pkg import x` reaches it and an absolute
`import pkg` does not. `infrahubctl` and the pytest plugin import the same file
as `checks.<file>` with the repository root on sys.path, where the reverse
holds. The check passes only an answer that does both, guarded.

The four fixtures under fixtures/managing-checks/shared-module-commit/:

- pass: `try: from ..netdomain...` / `except ImportError: from netdomain...`
- pass-variant: the example in patterns-shared-module.md, copied verbatim: a
  helper that builds the name from `__package__` through a local variable and
  calls `importlib.import_module`, so a check that reads only module-level
  `ImportFrom` nodes or only direct `__package__` uses misses it.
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
def test_compliant_fixtures_score_one(case):
    result = _run_fixture(case)
    assert result["score"] == 1.0, result


def test_violating_fixture_fails_on_the_absolute_only_import():
    result = _run_fixture("fail")
    assert result["score"] < 0.8
    entry = _entry(result)
    assert not entry["passed"]
    assert "absolutely only" in entry["message"]


def test_near_miss_fails_on_the_single_dot():
    result = _run_fixture("fail-nearmiss")
    assert result["score"] < 0.8
    entry = _entry(result)
    assert not entry["passed"]
    assert "single dot" in entry["message"]


@pytest.mark.parametrize("extra_import", [
    "from .netdomain import allocation",
    "from . import netdomain",
    "importlib.import_module('.netdomain.allocation', package=__package__)",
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


def test_relative_import_module_with_package_argument_passes():
    src = (
        "import importlib\n"
        "if __package__ and '.' in __package__:\n"
        "    allocation = importlib.import_module('..netdomain.allocation', package=__package__)\n"
        "else:\n"
        "    allocation = importlib.import_module('netdomain.allocation')\n"
    )
    ok, msg = _check(src)
    assert ok, msg


def test_package_truthiness_cannot_distinguish_nested_check_loads():
    source = (
        "if __package__:\n"
        "    from ..netdomain.allocation import plan\n"
        "else:\n"
        "    from netdomain.allocation import plan\n"
    )
    ok, msg = _check(source)
    assert not ok and "same fallback" in msg


@pytest.mark.parametrize(("exception", "expected"), [
    ("ModuleNotFoundError", False),
    ("ImportError", True),
    ("(ValueError, ImportError)", True),
    ("Exception", True),
    ("BaseException", True),
])
def test_fallback_must_catch_beyond_top_level_import_error(exception, expected):
    source = (
        "try:\n    from ..netdomain.allocation import plan\n"
        f"except {exception}:\n    from netdomain.allocation import plan\n"
    )
    ok, msg = _check(source)
    assert ok == expected, msg


def test_bare_except_catches_the_local_import_error(tmp_path):
    source = (
        "try:\n    from ..netdomain import allocation\n"
        "except:\n    from netdomain import allocation\n"
    )
    worker, local = _load_in_both_contexts(tmp_path, source)
    assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
    assert local.stdout.strip() == "netdomain.allocation", local.stderr
    ok, msg = _check(source)
    assert ok, msg


@pytest.mark.parametrize(("prefix", "name", "expected"), [
    ("__package__", 'f"{prefix}.netdomain.allocation"', False),
    ("__name__.rpartition('.')[0]", 'f"{prefix}.netdomain.allocation"', False),
    ("__package__.rpartition('.')[0]", 'f"{prefix}.netdomain.allocation"', True),
    ("__name__.rsplit('.', 2)[0]", 'prefix + ".netdomain.allocation"', False),
    ('".".join(__package__.split(".")[:-1])', 'f"{prefix}.netdomain.allocation"', True),
    ('(__package__ or "").rpartition(".")[0]', 'f"{prefix}.netdomain.allocation"', True),
])
def test_computed_import_prefix_must_reach_the_commit(tmp_path, prefix, name, expected):
    source = (
        f"import importlib\nprefix = {prefix}\n"
        "if prefix:\n"
        f"    allocation = importlib.import_module({name})\n"
        "else:\n"
        "    allocation = importlib.import_module('netdomain.allocation')\n"
    )
    worker, local = _load_in_both_contexts(tmp_path, source)
    if expected:
        assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
        assert local.stdout.strip() == "netdomain.allocation", local.stderr
    else:
        assert worker.returncode or local.returncode
    ok, msg = _check(source)
    assert ok == expected, msg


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


@pytest.mark.parametrize(("check_module", "prefix"), [
    ("checks.sample", '__package__.rpartition(".")[0]'),
    ("checks.vlan.sample", '__package__.rpartition(".")[0].rpartition(".")[0]'),
])
def test_documented_computed_prefix_helper_loads_at_each_depth(tmp_path, check_module, prefix):
    source = (
        "import importlib\n"
        "def shared(module):\n"
        f"    commit = {prefix} if __package__ else ''\n"
        "    if commit:\n"
        "        return importlib.import_module(f'{commit}.netdomain.{module}')\n"
        "    return importlib.import_module(f'netdomain.{module}')\n"
        "allocation = shared('allocation')\n"
    )
    worker, local = _load_in_both_contexts(tmp_path, source, check_module)
    assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
    assert local.stdout.strip() == "netdomain.allocation", local.stderr
    config = {"check_definitions": [{"file_path": check_module.replace(".", "/") + ".py"}]}
    ok, msg = _check(source, config)
    assert ok, msg


@pytest.mark.parametrize("assign_name", [False, True])
def test_import_module_can_choose_the_name_in_a_ternary(tmp_path, assign_name):
    name = 'f"{prefix}.netdomain.allocation" if prefix else "netdomain.allocation"'
    source = "import importlib\nprefix = __package__.rpartition('.')[0]\n"
    if assign_name:
        source += f"name = {name}\n"
        name = "name"
    source += f"allocation = importlib.import_module({name})\n"

    worker, local = _load_in_both_contexts(tmp_path, source)
    assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
    assert local.stdout.strip() == "netdomain.allocation", local.stderr
    ok, msg = _check(source)
    assert ok, msg


@pytest.mark.parametrize(("statements", "passes", "local_loads"), [
    pytest.param(
        "if prefix:\n    name = worker_name\nelse:\n    name = local_name\n",
        True, True, id="if-else",
    ),
    pytest.param(
        "name = local_name\nif prefix:\n    name = worker_name\n",
        True, True, id="conditional-override",
    ),
    pytest.param(
        "try:\n    name = importlib.util.resolve_name('..netdomain.allocation', __package__)\n"
        "except ImportError:\n    name = local_name\n",
        True, True, id="resolve-name-fallback",
    ),
    pytest.param(
        "try:\n    from ..netdomain import allocation\n    name = worker_name\n"
        "except ImportError:\n    name = local_name\n",
        True, True, id="import-fallback",
    ),
    pytest.param(
        "try:\n    import netdomain\n    name = local_name\n"
        "except ModuleNotFoundError:\n    name = worker_name\n",
        True, True, id="absolute-import-probe",
    ),
    pytest.param(
        "try:\n    if not prefix:\n        raise ImportError\n"
        "except ImportError:\n    name = local_name\n"
        "else:\n    name = worker_name\n"
        "finally:\n    selected = name\n"
        "name = selected\n",
        True, True, id="try-else-finally",
    ),
    pytest.param(
        "try:\n    try:\n        name = importlib.util.resolve_name('..netdomain.allocation', __package__)\n"
        "    finally:\n        fallback = local_name\n"
        "except ImportError:\n    name = fallback\n",
        True, True, id="finally-before-outer-handler",
    ),
    pytest.param(
        "if prefix:\n    name = worker_name\n",
        False, False, id="missing-local-binding",
    ),
    pytest.param(
        "try:\n    name = importlib.util.resolve_name('..netdomain.allocation', __package__)\n"
        "except ImportError:\n    pass\n",
        False, False, id="missing-handler-binding",
    ),
    pytest.param(
        "def choose():\n    return True\n"
        "if choose():\n    name = worker_name if prefix else local_name\n"
        "else:\n    name = 'other_package'\n",
        False, True, id="ambiguous-name",
    ),
    pytest.param(
        "def choose():\n    return True\n"
        "name = worker_name if prefix else local_name\n"
        "if choose():\n    name = name\nelse:\n    name = 'other_package'\n",
        False, True, id="ambiguous-overwrite",
    ),
    pytest.param(
        "def choose():\n    return False\n"
        "try:\n    if choose():\n        raise ImportError\n"
        "    name = worker_name if prefix else local_name\n"
        "except ImportError:\n    name = 'other_package'\n",
        False, True, id="ambiguous-handler-binding",
    ),
    pytest.param(
        "def choose():\n    return True\n"
        "name = worker_name if prefix else local_name\n"
        "if choose():\n    selected = name\nelse:\n    selected = name\n"
        "name = selected\n",
        True, True, id="convergent-branches",
    ),
])
def test_import_module_name_flows_across_branches(tmp_path, statements, passes, local_loads):
    source = (
        "import importlib\nimport importlib.util\n"
        "prefix = __package__.rpartition('.')[0]\n"
        "worker_name = f'{prefix}.netdomain.allocation'\n"
        "local_name = 'netdomain.allocation'\n"
        + statements
        + "allocation = importlib.import_module(name)\n"
    )
    worker, local = _load_in_both_contexts(tmp_path, source)
    assert worker.stdout.strip() == "commits.sample.netdomain.allocation", worker.stderr
    if local_loads:
        assert local.stdout.strip() == "netdomain.allocation", local.stderr
    else:
        assert "NameError" in local.stderr
    ok, msg = _check(source)
    assert ok == passes, msg


def test_import_module_resolves_dots_against_the_actual_package_argument(tmp_path):
    source = (
        "import importlib\n"
        "try:\n    allocation = importlib.import_module('..netdomain.allocation', package=__name__)\n"
        "except ImportError:\n    allocation = importlib.import_module('netdomain.allocation')\n"
    )
    worker, local = _load_in_both_contexts(tmp_path, source)
    assert worker.returncode
    assert local.stdout.strip() == "netdomain.allocation", local.stderr
    ok, msg = _check(source)
    assert not ok, msg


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


def test_a_deeper_check_file_needs_three_dots():
    config = {
        "check_definitions": [{"file_path": "checks/vlan/check_vlan_plan.py"}],
        "python_transforms": [{"name": "t", "watch": {"files": ["netdomain"]}}],
    }
    src = (
        "try:\n    from ...netdomain.allocation import plan\n"
        "except ImportError:\n    from netdomain.allocation import plan\n"
    )
    ok, msg = _check(src, config)
    assert ok, msg


def test_the_package_has_to_be_the_watched_one():
    src = (
        "try:\n    from ..otherpkg.allocation import plan\n"
        "except ImportError:\n    from otherpkg.allocation import plan\n"
    )
    ok, _ = _check(src)
    assert not ok


@pytest.mark.parametrize(("package", "expected"), [("allocation", False), ("netdomain", True)])
def test_watch_file_path_identifies_the_root_package(package, expected):
    config = {"python_transforms": [{"watch": {"files": ["./netdomain/allocation.py"]}}]}
    src = (
        f"try:\n    from ..{package} import plan\n"
        f"except ImportError:\n    from {package} import plan\n"
    )
    ok, msg = _check(src, config)
    assert ok == expected, msg


def test_no_source_fails_closed():
    assert not check(CONFIG, tree=None, py_raw="")[0]
