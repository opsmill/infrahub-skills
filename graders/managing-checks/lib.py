"""Shared grader library for infrahub-managing-checks skill evaluations.

The managing-checks skill produces three artifacts: a `.gql` query, a
Python class, and a `.infrahub.yml` registration. The eval prompt asks
the model to save a single combined `output.yml` representing the
`.infrahub.yml` content; assertions focus on the registration shape,
since that is where the most common confusion (the rejected `query:`
field on `check_definitions`) lives.
"""

from __future__ import annotations

import ast
import importlib.util
import operator
import re
import shlex
import sys
import textwrap
from collections.abc import Callable, Iterator
from functools import cache, partial
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise ImportError("PyYAML is required: pip install pyyaml") from exc


# ---------------------------------------------------------------------------
# Allowed fields per InfrahubCheckDefinitionConfig (Pydantic extra="forbid")
# ---------------------------------------------------------------------------

ALLOWED_CHECK_DEF_FIELDS: set[str] = {
    "name",
    "file_path",
    "class_name",
    "targets",
    "parameters",
}


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------


def load_output(path: Path) -> tuple[dict, str]:
    """Load a YAML file and return (parsed_dict, raw_text)."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return {}, ""
    try:
        parsed = yaml.safe_load(raw) or {}
    except yaml.YAMLError:
        parsed = {}
    return parsed, raw


# ---------------------------------------------------------------------------
# Individual check functions
# ---------------------------------------------------------------------------


def load_output_py(path: Path) -> tuple[ast.Module | None, str]:
    """Load a Python check file and return ``(parsed_tree, raw_text)``.

    ``(None, "")`` when absent, ``(None, raw)`` on a syntax error, so the
    checks below can distinguish "no file" from "unparseable file".
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None, ""
    try:
        return ast.parse(raw), raw
    except SyntaxError:
        return None, raw


# ---------------------------------------------------------------------------
# Error-surface checks
#
# The server hard-codes status_code=200 on every executed GraphQL request and
# puts rejections in the body's `errors` array, so branching on the status
# code fails OPEN: the check passes on the case it exists to catch. The SDK's
# execute_graphql already raises GraphQLError when `"errors" in response`, so
# the fix is to use it. Verified against Infrahub 1.11.0 / SDK 1.23.1.
# ---------------------------------------------------------------------------

_RAW_HTTP_MODULES = frozenset({"httpx", "requests", "aiohttp", "urllib"})


def _raw_http_modules_used(tree: ast.Module) -> list[str]:
    """Names of raw HTTP clients actually imported or called, ignoring prose.

    AST-only on purpose: a compliant check that *names* the antipattern in a
    comment or docstring, which both the rule and the eval prompt invite, must
    not be failed for describing it.
    """
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            found.add(node.value.id)
    return sorted(found & _RAW_HTTP_MODULES)


def _calls_execute_graphql(tree: ast.Module) -> bool:
    """True when `execute_graphql` is called somewhere in the code itself."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name == "execute_graphql":
            return True
    return False


def _references_status_code(node: ast.AST) -> bool:
    """True when an expression reads a `status_code` attribute or name."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr == "status_code":
            return True
        if isinstance(sub, ast.Name) and sub.id == "status_code":
            return True
    return False


def _branches_on_status_code(tree: ast.Module) -> bool:
    """True when control flow or a comparison turns on an HTTP status code."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.IfExp, ast.While)) and _references_status_code(node.test):
            return True
        if isinstance(node, ast.Assert) and _references_status_code(node.test):
            return True
        if isinstance(node, ast.Compare) and _references_status_code(node):
            return True
    return False


def _call_name(call: ast.Call) -> str:
    """The bare callee name of a call, whether plain or attribute access."""
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return getattr(func, "id", "")


def _handler_names(handler: ast.ExceptHandler) -> list[str]:
    """Exception names an `except` clause catches; `bare except` when untyped."""
    node = handler.type
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.Tuple):
        return [
            e.id if isinstance(e, ast.Name) else getattr(e, "attr", "?") for e in node.elts
        ]
    if node is None:
        return ["bare except"]
    return []


def _calls_log_error(node: ast.AST) -> bool:
    """True when `log_error` is called anywhere beneath this node."""
    return any(
        isinstance(sub, ast.Call) and _call_name(sub) == "log_error" for sub in ast.walk(node)
    )


def check_uses_sdk_execute_graphql(
    _config: dict | None = None, *, tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """Follow-up calls must go through the SDK client, which raises on errors."""
    if not py_raw:
        return False, "no Python source found"
    if tree is None:
        return False, "check file has a syntax error"
    if _calls_execute_graphql(tree):
        raw_http = _raw_http_modules_used(tree)
        if raw_http and _raw_http_requests_made(tree):
            return False, (
                f"calls execute_graphql but also sends raw HTTP ({raw_http}); "
                "the raw path does not raise on a GraphQL error"
            )
        return True, "uses self.client.execute_graphql"
    # api-error-surfaces.md sanctions a raw-HTTP fallback, provided it
    # inspects the response body for `errors` rather than the status code.
    # Rejecting it outright made the grader forbid what the rule allows.
    if _inspects_graphql_errors_payload(tree):
        return True, (
            "uses raw HTTP but inspects the response body for `errors`, which "
            "is the fail-closed fallback the rule permits"
        )
    return False, (
        "does not call self.client.execute_graphql, and does not inspect the "
        "response body for an `errors` key either, so a rejection is invisible"
    )


def check_no_status_code_branch(
    _config: dict | None = None, *, tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """Branching on an HTTP status code to detect a rejection fails open."""
    if not py_raw:
        return False, "no Python source found"
    if tree is None:
        return False, "check file has a syntax error"
    if _branches_on_status_code(tree):
        return False, (
            "branches on status_code; every executed GraphQL request returns "
            "200 even when the body carries errors"
        )
    return True, "does not branch on a status code"


# HTTP verbs, as method or function names. `import urllib.parse` to build a
# URL is not a raw request; `urllib.request.urlopen(...)` is.
_HTTP_REQUEST_CALLS = {
    "get", "post", "put", "patch", "delete", "head", "options", "request",
    "urlopen", "send", "stream",
}


def _raw_http_requests_made(tree: ast.Module) -> list[str]:
    """Calls that actually send a request through a raw HTTP client."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in _HTTP_REQUEST_CALLS:
            continue
        receiver = node.func.value
        while isinstance(receiver, ast.Attribute):
            receiver = receiver.value
        if isinstance(receiver, ast.Name) and receiver.id in _RAW_HTTP_MODULES:
            found.add(ast.unparse(node.func))
    return sorted(found)


def _inspects_graphql_errors_payload(tree: ast.Module) -> bool:
    """True when the code reads an `errors` key out of a response body.

    api-error-surfaces.md sanctions a raw-HTTP fallback on exactly this
    condition: the status code is always 200, so the body's `errors` key is
    what a rejection looks like.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value == "errors":
            return True
        if isinstance(node, ast.Attribute) and node.attr == "errors":
            return True
    return False


def _logs_error_on_payload_errors(tree: ast.Module) -> bool:
    """True when a branch testing for `errors` in the body calls log_error."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        if not _inspects_graphql_errors_payload(node.test):
            continue
        for call in ast.walk(node):
            if isinstance(call, ast.Call) and _call_name(call) == "log_error":
                return True
    return False


def _try_blocks_calling_execute_graphql(tree: ast.Module) -> list[ast.Try]:
    """`try` statements whose body reaches `execute_graphql`."""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(
            _calls_execute_graphql(ast.Module(body=[stmt], type_ignores=[]))
            for stmt in node.body
        ):
            out.append(node)
    return out


def check_catches_graphql_error(
    _config: dict | None = None, *, tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """A rejection must be handled as a raised GraphQLError, and logged as an error."""
    if tree is None:
        return False, "check file missing or has a syntax error"
    handlers = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)]
    if not handlers:
        # The SDK client raises, so an SDK-based check needs a handler. A
        # raw-HTTP check has nothing to catch: for it, the fail-closed shape
        # api-error-surfaces.md sanctions is testing the body for `errors`.
        if not _calls_execute_graphql(tree) and _inspects_graphql_errors_payload(tree):
            if _logs_error_on_payload_errors(tree):
                return True, (
                    "raw-HTTP path: detects a rejection from the response body's "
                    "`errors` key and logs an error"
                )
            return False, (
                "reads the response body's `errors` key but never calls "
                "log_error on it, so the check still passes"
            )
        return False, "no except handler; a rejection raises GraphQLError"

    names: list[str] = []
    graphql_handlers: list[ast.ExceptHandler] = []
    for handler in handlers:
        caught = _handler_names(handler)
        names.extend(caught)
        if "GraphQLError" in caught:
            graphql_handlers.append(handler)

    if not graphql_handlers:
        return False, f"catches {names} but not GraphQLError"
    # Only a broad handler that actually wraps the GraphQL call reintroduces
    # fail-open. Scanning the whole module failed a correct check for an
    # unrelated `try: json.loads(...) / except Exception:`.
    graphql_tries = _try_blocks_calling_execute_graphql(tree)
    # If nothing identifiably wraps the GraphQL call, fall back to the whole
    # module: a broad handler somewhere is still the likely cause.
    scoped = [h for t in graphql_tries for h in t.handlers] or handlers
    broad_over_graphql = [
        caught
        for handler in scoped
        for caught in [_handler_names(handler)]
        if "Exception" in caught or "bare except" in caught
    ]
    if broad_over_graphql:
        return False, (
            f"catches {broad_over_graphql} around execute_graphql; a broad "
            "handler there reintroduces fail-open"
        )
    if not any(_calls_log_error(h) for h in graphql_handlers):
        return False, "catches GraphQLError but never calls log_error, so the check still passes"
    return True, "catches GraphQLError and logs an error"


def check_separate_local_bounds_branch(
    _config: dict | None = None, *, tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """A locally-detectable bad value needs its own branch: only a rejection raises.

    Passing requires a `log_error` reached without an exception handler, so the
    out-of-range case is reported by the check's own logic rather than being
    left to a server round trip that never raises for it.
    """
    if not py_raw:
        return False, "no Python source found"
    if tree is None:
        return False, "check file has a syntax error"

    handler_calls = {
        id(call)
        for handler in ast.walk(tree)
        if isinstance(handler, ast.ExceptHandler)
        for call in ast.walk(handler)
        if isinstance(call, ast.Call)
    }
    # The log_error has to sit on a test the check made itself, not merely
    # outside an except handler. Without that, the prompt's own
    # `if resp.status_code == 200: ... else: log_error(...)` antipattern
    # scored this, the task's most distinctive assertion.
    #
    # "A test the check made itself" is a comparison OR a predicate it calls:
    # api-error-surfaces.md writes the bound test as `if not _in_bounds(value)`,
    # which carries no ast.Compare at all, so requiring one failed the rule's
    # own example.
    guarded: list[str] = []
    for branch in ast.walk(tree):
        if not isinstance(branch, ast.If):
            continue
        test = branch.test
        if not any(isinstance(n, (ast.Compare, ast.Call)) for n in ast.walk(test)):
            continue
        if _branches_on_status_code(branch):
            continue  # a status code is not a locally-detectable bad value
        for call in ast.walk(branch):
            if (
                isinstance(call, ast.Call)
                and _call_name(call) == "log_error"
                and id(call) not in handler_calls
            ):
                guarded.append(ast.unparse(test)[:60])
                break
    if not guarded:
        return False, (
            "no log_error sits on a test the check made itself (a comparison "
            "or its own predicate); the locally-detectable out-of-range value "
            "needs its own branch, not an except handler and not a "
            "status-code test"
        )
    return True, f"reports the locally-detectable value on its own test: {guarded[:2]}"


# ---------------------------------------------------------------------------
# Shared-module checks
#
# The check-shared-module task asks for the custom-image pattern: the shared
# package is installed into the worker image and imported absolutely, since a
# relative import would load the commit's copy instead of the installed one.
# The two flags that decide whether that image works are
# UV_PROJECT_ENVIRONMENT (the base image's virtualenv) and --inexact (without
# it `uv sync` removes the Infrahub install). Verified against Infrahub
# 1.11.0 / SDK 1.23.1. The stock-image pattern, a package imported relative to
# the commit, is graded by check_shared_module_commit_relative_import below.
# ---------------------------------------------------------------------------

_WATCHABLE_SECTIONS = ("python_transforms", "generator_definitions")

# Imports that are not the shared package under any circumstances. The old
# exclusion list held three names, so `import os` satisfied "an absolute
# import of the shared package".
_STDLIB_AND_SDK = frozenset(sys.stdlib_module_names) | {
    "infrahub_sdk", "__future__", "httpx", "requests", "yaml", "pydantic",
}


def _dockerfile_instructions(raw: str) -> str:
    """A Dockerfile with its `#` comment lines removed, continuations joined.

    patterns-shared-module.md teaches the reader to annotate the wrong form
    with a `# WRONG: ...` comment, so matching raw text failed the correct
    answer on its own documentation and passed a pip-installing image whose
    only mention of `--inexact` was in a comment.
    """
    lines = [
        line for line in raw.splitlines()
        if not line.lstrip().startswith("#")
    ]
    joined: list[str] = []
    for line in lines:
        stripped = line.rstrip()
        if joined and joined[-1].endswith("\\"):
            joined[-1] = joined[-1][:-1].rstrip() + " " + stripped.lstrip()
        else:
            joined.append(stripped)
    return "\n".join(joined)


def _declared_package(config: dict, dockerfile_raw: str, py_raw: str) -> str | None:
    """The shared package name, from the `watch:` paths the config declares.

    Everything in this pattern has to name the same package: the check
    imports it, the image installs it, and `watch:` points at its source.
    Without a shared anchor each check passes independently on unrelated
    inputs -- `import json`, a pip Dockerfile, and `watch: {files: []}`
    scored 4/4.
    """
    for section in _WATCHABLE_SECTIONS:
        for entry in config.get(section) or []:
            if not isinstance(entry, dict):
                continue
            watch = entry.get("watch")
            if not isinstance(watch, dict):
                continue
            for path in watch.get("files") or []:
                name = str(path).rstrip("/").rsplit("/", 1)[-1]
                if name and not name.startswith("."):
                    return name.removesuffix(".py")
    return None


def check_shared_module_absolute_import(
    _config: dict | None = None,
    *,
    tree: ast.Module | None = None,
    py_raw: str = "",
    dockerfile_raw: str = "",
    **_: Any,
) -> tuple[bool, str]:
    """In the custom-image pattern, the installed package is imported absolutely.

    The imported name has to be the package the rest of the layout declares,
    not any absolute import at all: `import json` alone was satisfying this.
    """
    if not py_raw:
        return False, "no Python source found"
    if tree is None:
        return False, "check file has a syntax error"

    relative = [
        f"{'.' * node.level}{node.module or ''}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level > 0
    ]
    if relative:
        return False, (
            f"imports {relative} relatively; in the custom-image pattern a "
            "relative import loads the commit's copy, not the installed package"
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "path":
            if isinstance(node.value, ast.Name) and node.value.id == "sys":
                return False, (
                    "edits sys.path; the installed package is already importable "
                    "from the image's virtualenv"
                )

    absolute = {
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
    }
    absolute |= {
        alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
        for alias in node.names
    }
    shared = absolute - _STDLIB_AND_SDK
    if not shared:
        return False, (
            "no absolute import of a shared package; only the SDK and the "
            "standard library are imported"
        )
    package = _declared_package(_config or {}, dockerfile_raw, py_raw)
    if package and package not in shared:
        return False, (
            f"imports {sorted(shared)}, but the layout declares the shared "
            f"package as {package!r} under `watch:`; the check has to import "
            "the package the image installs"
        )
    return True, f"imports {sorted(shared)} absolutely"


# The worker imports a repository file as `commits.<sha>.<dir>.<file>`, with
# only the repository directory (the parent of `commits/`) on sys.path
# (infrahub/git/base.py `extract_repo_file_information`, integrator.py
# `execute_python_check`, and the SDK's `_importer.import_module` for
# generators). `infrahubctl` and the pytest plugin import the same file as
# `<dir>.<file>` with the repository root on sys.path. So a package in the
# repository is `commits.<sha>.<pkg>` in the worker and `<pkg>` locally.
# Verified against Infrahub 1.11.4 and 1.12.5.

def _watched_package_roots(config: dict) -> set[str]:
    """Top-level import names from repository-relative `watch.files` paths."""
    names: set[str] = set()
    for section in _WATCHABLE_SECTIONS:
        for entry in config.get(section) or []:
            watch = entry.get("watch") if isinstance(entry, dict) else None
            if not isinstance(watch, dict):
                continue
            for path in watch.get("files") or []:
                parts = Path(str(path)).parts
                if parts:
                    root = parts[0].removesuffix(".py")
                    if root.isidentifier():
                        names.add(root)
    return names


def _local_check_module(config: dict) -> str:
    for entry in config.get("check_definitions") or []:
        if isinstance(entry, dict) and entry.get("file_path"):
            path = Path(str(entry["file_path"]))
            if path.name:
                return ".".join((*path.parent.parts, path.stem))
    return "checks.check_x"


_ImportBindings = dict[str, Any]
_ImportFailure = tuple[type[Exception] | None, _ImportBindings]
_IMPORT_PARAMETER = object()
_NULLCONTEXT = object()
_CONTEXTLIB = object()
_IMPORT_EVALUATION_ERRORS = (ImportError, IndexError, OverflowError, TypeError, ValueError)
_IMPORT_LOOP_LIMIT = 16
_IMPORT_EXCEPTIONS = {
    error.__name__: error for error in (
        ImportError, ModuleNotFoundError, IndexError, KeyError, OverflowError, TypeError, ValueError, RuntimeError,
    )
}


def _merge_import_bindings(paths: list[_ImportBindings | None]) -> _ImportBindings | None:
    """Keep values that agree on every continuing path."""
    continuing = [path for path in paths if path is not None]
    if not continuing:
        return None
    result = dict.fromkeys(name for path in continuing for name in path)
    for name in continuing[0]:
        value = continuing[0][name]
        if all(path.get(name) == value for path in continuing[1:]):
            result[name] = value
    return result


class _ImportFlow:
    def __init__(self) -> None:
        self.names: _ImportBindings | None = None
        self.failures: list[_ImportFailure] = []
        self.jumps: dict[type[ast.stmt], list[_ImportBindings]] = {}

    def absorb_exits(self, other: _ImportFlow) -> None:
        self.failures.extend(other.failures)
        for kind, paths in other.jumps.items():
            self.jumps.setdefault(kind, []).extend(paths)


class _ImportFlowLimit(Exception):
    """The candidate exceeded the bounded import analysis."""


def _walk_import_bindings(
    tree: ast.Module,
    bindings: dict[ast.AST, _ImportBindings],
    evaluate: Callable[[ast.AST, _ImportBindings], Any],
    check_import: Callable[[ast.Import | ast.ImportFrom], bool],
) -> None:
    """Record the bindings in one loader at each import-name expression."""
    remaining_steps = 10_000

    def record(node: ast.AST, names: _ImportBindings) -> None:
        for child in ast.walk(node):
            previous = bindings.get(child)
            bindings[child] = names if previous is None else _merge_import_bindings([previous, names]) or {}

    def writes_in(node: ast.AST) -> dict[str, None]:
        writes: dict[str, None] = {}
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                writes[child.id] = None
            elif isinstance(child, ast.alias):
                writes[child.asname or child.name.split(".")[0]] = None
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                writes[child.name] = None
            elif isinstance(child, ast.ExceptHandler) and child.name:
                writes[child.name] = None
        return writes

    def assign(names: _ImportBindings, target: ast.expr, value: Any) -> _ImportBindings:
        if isinstance(target, ast.Name):
            return {**names, target.id: value}
        return {**names, **writes_in(target)}

    def apply_finally(flow: _ImportFlow, body: list[ast.stmt]) -> _ImportFlow:
        if not body:
            return flow
        result = block(body, flow.names)
        # A normal finally exit resumes the incoming exception or jump.
        by_error: dict[type[Exception] | None, list[_ImportBindings]] = {}
        for error, before in flow.failures:
            by_error.setdefault(error, []).append(before)
        for error, paths in by_error.items():
            after = block(body, _merge_import_bindings(paths))
            result.absorb_exits(after)
            if after.names is not None:
                result.failures.append((error, after.names))
        for kind, paths in flow.jumps.items():
            after = block(body, _merge_import_bindings(paths))
            result.absorb_exits(after)
            if after.names is not None:
                result.jumps.setdefault(kind, []).append(after.names)
        return result

    def try_paths(statement: ast.Try, names: _ImportBindings) -> _ImportFlow:
        body = block(statement.body, names)
        outcome = block(statement.orelse, body.names)
        for kind, paths in body.jumps.items():
            outcome.jumps.setdefault(kind, []).extend(paths)
        paths = [outcome.names]
        failures = body.failures
        for handler in statement.handlers:
            kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
            catches = {kind.id for kind in kinds if isinstance(kind, ast.Name)}
            matched, remaining = [], []
            for error, before in failures:
                # An unknown exception may take a typed handler or continue.
                caught = handler.type is None or (
                    error is not None and any(cls.__name__ in catches for cls in error.__mro__)
                )
                if caught or error is None:
                    matched.append(before)
                if not caught:
                    remaining.append((error, before))
            entry = _merge_import_bindings(matched)
            if entry is not None and handler.name is not None:
                entry[handler.name] = None
            handled = block(handler.body, entry)
            if handler.name is not None:
                # Python clears the exception target on every exit.
                clear = {handler.name: None}
                if handled.names is not None:
                    handled.names = {**handled.names, **clear}
                handled.failures = [(error, {**before, **clear}) for error, before in handled.failures]
                handled.jumps = {
                    kind: [{**before, **clear} for before in paths] for kind, paths in handled.jumps.items()
                }
            paths.append(handled.names)
            outcome.absorb_exits(handled)
            failures = remaining
        outcome.failures.extend(failures)
        outcome.names = _merge_import_bindings(paths)
        return apply_finally(outcome, statement.finalbody)

    def loop_paths(statement: ast.For | ast.While, names: _ImportBindings) -> _ImportFlow:
        outcome = _ImportFlow()
        breaks: list[_ImportBindings] = []
        exhausted: list[_ImportBindings] = []

        def iteration(entry: _ImportBindings) -> _ImportBindings | None:
            after = block(statement.body, entry)
            breaks.extend(after.jumps.pop(ast.Break, []))
            back_edges = [after.names, *after.jumps.pop(ast.Continue, [])]
            outcome.absorb_exits(after)
            return _merge_import_bindings(back_edges)

        def while_test(entry: _ImportBindings) -> bool:
            assert isinstance(statement, ast.While)
            record(statement.test, entry)
            try:
                test = evaluate(statement.test, entry)
            except _IMPORT_EVALUATION_ERRORS as error:
                outcome.failures.append((type(error), entry))
                return False
            if test is None:
                outcome.failures.append((None, entry))
            if test is None or not test:
                exhausted.append(entry)
            return test is None or bool(test)

        current: _ImportBindings | None = names
        values = None
        if isinstance(statement, ast.For):
            record(statement.iter, names)
            values = evaluate(statement.iter, names)
            if values is None:
                outcome.failures.append((None, names))

        bounded_values = (
            values[:_IMPORT_LOOP_LIMIT + 1] if isinstance(values, (tuple, list, range, str)) else None
        )
        if isinstance(statement, ast.For) and bounded_values is not None and len(bounded_values) <= _IMPORT_LOOP_LIMIT:
            for value in bounded_values:
                if current is None:
                    break
                current = iteration(assign(current, statement.target, value))
            if current is not None:
                exhausted.append(current)
        else:
            seen = []
            while current is not None and current not in seen and len(seen) < _IMPORT_LOOP_LIMIT:
                seen.append(current)
                if isinstance(statement, ast.For):
                    exhausted.append(current)
                    current = iteration(assign(current, statement.target, None))
                elif while_test(current):
                    current = iteration(current)
                else:
                    current = None
            if current is not None and current not in seen:
                # Widen changing loops. Record an extra body pass so earlier
                # visits cannot prove an import with a now-unknown value.
                widened = {**current, **writes_in(statement)}
                if isinstance(statement, ast.For):
                    exhausted.append(widened)
                    iteration(widened)
                elif while_test(widened):
                    iteration(widened)

        otherwise = block(statement.orelse, _merge_import_bindings(exhausted))
        outcome.absorb_exits(otherwise)
        outcome.names = _merge_import_bindings([otherwise.names, *breaks])
        return outcome

    def with_paths(statement: ast.With, names: _ImportBindings) -> _ImportFlow:
        outcome = _ImportFlow()
        may_suppress = False
        suppressed = []
        for item in statement.items:
            expr = item.context_expr
            record(expr, names)
            nullcontext = isinstance(expr, ast.Call) and (
                isinstance(expr.func, ast.Name) and names.get(expr.func.id) is _NULLCONTEXT
                or isinstance(expr.func, ast.Attribute) and expr.func.attr == "nullcontext"
                and isinstance(expr.func.value, ast.Name) and names.get(expr.func.value.id) is _CONTEXTLIB
            ) and not expr.keywords and len(expr.args) <= 1
            value = None
            if nullcontext:
                try:
                    if expr.args:
                        value = evaluate(expr.args[0], names)
                        if value is None:
                            outcome.failures.append((None, names))
                            if may_suppress:
                                suppressed.append(names)
                except _IMPORT_EVALUATION_ERRORS as error:
                    outcome.failures.append((type(error), names))
                    if may_suppress:
                        outcome.names = _merge_import_bindings([*suppressed, names])
                    return outcome
            else:
                outcome.failures.append((None, names))
                if may_suppress:
                    suppressed.append(names)
                may_suppress = True
            if item.optional_vars is not None:
                names = assign(names, item.optional_vars, value)
        body = block(statement.body, names)
        outcome.absorb_exits(body)
        if may_suppress:
            suppressed.extend(before for _, before in body.failures)
            exit_paths = [body.names, *suppressed, *(path for paths in body.jumps.values() for path in paths)]
            exiting = _merge_import_bindings(exit_paths)
            if exiting is not None:
                outcome.failures.append((None, exiting))
        outcome.names = _merge_import_bindings([body.names, *suppressed])
        return outcome

    def block(
        statements: list[ast.stmt], names: _ImportBindings | None,
    ) -> _ImportFlow:
        nonlocal remaining_steps
        outcome = _ImportFlow()
        for statement in statements:
            if names is None:
                break
            remaining_steps -= 1
            if remaining_steps < 0:
                raise _ImportFlowLimit
            before = names
            try:
                if isinstance(statement, ast.If):
                    record(statement.test, names)
                    test = evaluate(statement.test, names)
                    if test is None:
                        outcome.failures.append((None, before))
                    paths = []
                    if test is None or test:
                        after = block(statement.body, names)
                        paths.append(after.names)
                        outcome.absorb_exits(after)
                    if test is None or not test:
                        after = block(statement.orelse, names)
                        paths.append(after.names)
                        outcome.absorb_exits(after)
                    names = _merge_import_bindings(paths)
                elif isinstance(statement, ast.Try):
                    after = try_paths(statement, names)
                    names = after.names
                    outcome.absorb_exits(after)
                elif isinstance(statement, (ast.For, ast.While)):
                    after = loop_paths(statement, names)
                    names = after.names
                    outcome.absorb_exits(after)
                elif isinstance(statement, ast.With):
                    after = with_paths(statement, names)
                    names = after.names
                    outcome.absorb_exits(after)
                elif isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = statement.args
                    parameters = [*args.posonlyargs, *args.args, *args.kwonlyargs]
                    block(statement.body, {**names, **{arg.arg: _IMPORT_PARAMETER for arg in parameters}})
                    names = {**names, statement.name: None}
                elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
                    record(statement.value, names)
                    value = evaluate(statement.value, names)
                    if value is None:
                        outcome.failures.append((None, before))
                    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                    for target in targets:
                        names = assign(names, target, value)
                elif isinstance(statement, ast.AugAssign) and isinstance(statement.target, ast.Name):
                    record(statement.value, names)
                    right = evaluate(statement.value, names)
                    left = names.get(statement.target.id)
                    value = None
                    if isinstance(statement.op, ast.Add) and type(left) is type(right) and type(left) in (str, int):
                        value = left + right
                    if value is None:
                        outcome.failures.append((None, before))
                    names = assign(names, statement.target, value)
                elif isinstance(statement, ast.Raise):
                    exception = statement.exc
                    if isinstance(exception, ast.Call):
                        exception = exception.func
                    error = _IMPORT_EXCEPTIONS.get(exception.id) if isinstance(exception, ast.Name) else None
                    outcome.failures.append((error, names))
                    names = None
                elif isinstance(statement, (ast.Import, ast.ImportFrom)):
                    if not check_import(statement):
                        outcome.failures.append((None, before))
                    names = dict(names)
                    for alias in statement.names:
                        value = None
                        if isinstance(statement, ast.Import) and alias.name == "contextlib":
                            value = _CONTEXTLIB
                        elif isinstance(statement, ast.ImportFrom) and statement.level == 0:
                            if statement.module == "contextlib" and alias.name == "nullcontext":
                                value = _NULLCONTEXT
                        names[alias.asname or alias.name.split(".")[0]] = value
                elif isinstance(statement, (ast.Return, ast.Break, ast.Continue)):
                    record(statement, names)
                    outcome.jumps.setdefault(type(statement), []).append(names)
                    names = None
                else:
                    record(statement, names)
                    names = {**names, **writes_in(statement)}
                    if not isinstance(statement, ast.Pass):
                        outcome.failures.append((None, before))
            except _IMPORT_EVALUATION_ERRORS as error:
                outcome.failures.append((type(error), before))
                names = None
        outcome.names = names
        return outcome

    block(tree.body, {})


def _import_expression_reader(
    tree: ast.Module, module: str, shared_packages: set[str], *, worker: bool,
) -> Callable[[ast.AST], Any]:
    """Read the supported AST expressions using one loader's module names."""
    package = module.rpartition(".")[0]
    bindings: dict[ast.AST, _ImportBindings] = {}
    string_methods = {
        "split": str.split, "rsplit": str.rsplit, "rpartition": str.rpartition,
        "join": str.join, "startswith": str.startswith,
    }

    def evaluate(node: ast.AST, names: _ImportBindings) -> Any:
        value = read_supported(node, names)
        if isinstance(value, str) and len(value) > 1024:
            return None
        return value

    def read_supported(node: ast.AST, names: _ImportBindings) -> Any:
        def read(child: ast.AST) -> Any:
            return evaluate(child, names)

        match node:
            case ast.Constant(value=value) if type(value) in (str, int, bool):
                return value
            case ast.Tuple(elts=items) | ast.List(elts=items):
                if not any(isinstance(item, ast.Starred) for item in items):
                    return tuple(read(item) for item in items)
            case ast.Name(id=name):
                if name in names:
                    value = names[name]
                    if value is _IMPORT_PARAMETER or value is _NULLCONTEXT or value is _CONTEXTLIB:
                        return None
                    return value
                return {"__package__": package, "__name__": module}.get(name)
            case ast.Attribute(value=ast.Name(id="__spec__"), attr=attr):
                return {"parent": package, "name": module}.get(attr)
            case ast.IfExp(test=test, body=body, orelse=otherwise):
                condition = read(test)
                return read(body if condition else otherwise) if condition is not None else None
            case ast.BoolOp(op=op, values=values):
                stop_on = isinstance(op, ast.Or)
                result = None
                for value in values:
                    result = read(value)
                    if result is None or bool(result) == stop_on:
                        return result
                return result
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                result = read(operand)
                return not result if result is not None else None
            case ast.UnaryOp(op=ast.USub(), operand=operand):
                result = read(operand)
                return -result if type(result) is int else None
            case ast.Compare(left=left, ops=[ast.In() | ast.NotIn() as op], comparators=[right]):
                needle, haystack = read(left), read(right)
                if isinstance(needle, str) and isinstance(haystack, str):
                    return (needle in haystack) == isinstance(op, ast.In)
            case ast.Compare(left=left, ops=[op], comparators=[right]):
                first, second = read(left), read(right)
                comparisons = {
                    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
                }
                compare = comparisons.get(type(op))
                if compare is not None and type(first) is type(second) and type(first) in (str, int, bool):
                    return compare(first, second)
            case ast.BinOp(left=left, op=ast.Add(), right=right):
                first, second = read(left), read(right)
                if isinstance(first, str) and isinstance(second, str):
                    return first + second
            case ast.JoinedStr(values=values):
                parts = []
                for value in values:
                    if isinstance(value, ast.FormattedValue) and value.conversion == -1 and value.format_spec is None:
                        part = read(value.value)
                        # The documented helper takes the submodule as a parameter.
                        if (
                            part is None and isinstance(value.value, ast.Name)
                            and names.get(value.value.id) is _IMPORT_PARAMETER
                            and parts and parts[-1].endswith(".")
                        ):
                            part = "_submodule"
                    else:
                        part = read(value)
                    if not isinstance(part, str):
                        return None
                    parts.append(part)
                return "".join(parts)
            case ast.Subscript(value=value, slice=index):
                target, key = read(value), read(index)
                if isinstance(target, (str, tuple, list)) and isinstance(key, (int, slice)):
                    return target[key]
            case ast.Slice(lower=lower, upper=upper, step=step):
                parts = [read(item) if item is not None else None for item in (lower, upper, step)]
                if all(item is None or type(part) is int for item, part in zip((lower, upper, step), parts)):
                    return slice(*parts)
            case ast.Call(
                func=ast.Name(id="range"), args=args, keywords=[],
            ) if "range" not in names and 1 <= len(args) <= 3:
                arguments = [read(arg) for arg in args]
                if all(type(arg) is int for arg in arguments):
                    return range(*arguments)
            case ast.Call(
                func=ast.Attribute(
                    value=ast.Attribute(value=ast.Name(id="importlib"), attr="util"), attr="resolve_name",
                ),
                args=[relative_name, relative_package], keywords=[],
            ):
                name, base = read(relative_name), read(relative_package)
                if isinstance(name, str) and isinstance(base, str):
                    return importlib.util.resolve_name(name, base)
            case ast.Call(func=ast.Attribute(value=receiver, attr=method), args=args, keywords=[]):
                target = read(receiver)
                arguments = [read(arg) for arg in args]
                if isinstance(target, str) and method in string_methods and None not in arguments:
                    return string_methods[method](target, *arguments)
        return None

    def check_import(node: ast.Import | ast.ImportFrom) -> bool:
        """Check probes of the shared package. Other imports can take either path."""
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif node.level:
            names = [node.module] if node.module else [alias.name for alias in node.names]
            targets = [importlib.util.resolve_name("." * node.level + name, package) for name in names]
        else:
            targets = [node.module] if node.module else []

        commit = ".".join(module.split(".")[:2]) + "." if worker else ""
        known = True
        for target in targets:
            package_name = target.removeprefix(commit).split(".")[0]
            if package_name not in shared_packages:
                known = False
            elif worker and not target.startswith(commit):
                raise ModuleNotFoundError(target)
        return known

    try:
        _walk_import_bindings(tree, bindings, evaluate, check_import)
    except _ImportFlowLimit:
        bindings.clear()

    @cache
    def value_at(node: ast.AST) -> Any:
        if node not in bindings:
            return None
        try:
            return evaluate(node, bindings[node])
        except _IMPORT_EVALUATION_ERRORS:
            return None

    return value_at


def _import_module_target(
    node: ast.Call, read: Callable[[ast.AST], Any],
) -> tuple[str, str] | None:
    """Return the spelling and resolved module name without importing anything."""
    name = read(node.args[0])
    if not isinstance(name, str) or not name:
        return None
    if not name.startswith("."):
        return name, name
    package_arg = node.args[1] if len(node.args) > 1 else next(
        (kw.value for kw in node.keywords if kw.arg == "package"), None
    )
    package = read(package_arg) if package_arg is not None else None
    if isinstance(package, str) and package:
        try:
            return name, importlib.util.resolve_name(name, package)
        except ImportError:
            pass
    return None


def _is_import_module_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr == "import_module"
    return isinstance(func, ast.Name) and func.id == "import_module"


def _fallback_branches(
    tree: ast.Module,
) -> Iterator[tuple[list[ast.stmt], list[ast.stmt], ast.expr | None]]:
    """Find explicit alternatives and the documented early-return helper."""
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and node.orelse:
            yield node.body, node.orelse, node.test
        elif isinstance(node, ast.Try):
            for handler in node.handlers:
                kinds = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
                if handler.type is None or any(
                    isinstance(kind, ast.Name) and kind.id in {"ImportError", "Exception", "BaseException"}
                    for kind in kinds
                ):
                    yield node.body, handler.body, None
                    break
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for stmt, following in zip(node.body, node.body[1:]):
                if (
                    isinstance(stmt, ast.If) and not stmt.orelse
                    and isinstance(stmt.body[-1], ast.Return) and isinstance(following, ast.Return)
                ):
                    yield stmt.body, [following], stmt.test


def _branch_import_sites(branch: list[ast.stmt]) -> set[int]:
    """Imports in this branch, excluding those under another condition or scope."""
    direct = (ast.Import, ast.ImportFrom, ast.Assign, ast.AnnAssign, ast.Expr, ast.Return)
    return {id(node) for stmt in branch if isinstance(stmt, direct) for node in ast.walk(stmt)}


def _module_import_sites(tree: ast.Module) -> set[int]:
    """Module-level sites outside an explicit fallback or a definition."""
    guarded = (
        ast.If, ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
        *((ast.TryStar,) if hasattr(ast, "TryStar") else ()),
    )

    def sites(node: ast.AST) -> Iterator[int]:
        if not isinstance(node, guarded):
            yield id(node)
            for child in ast.iter_child_nodes(node):
                yield from sites(child)

    return set(sites(tree))


def check_shared_module_commit_relative_import(
    _config: dict | None = None,
    *,
    tree: ast.Module | None = None,
    py_raw: str = "",
    expected_package: str | None = None,
    **_: Any,
) -> tuple[bool, str]:
    """The check reaches the shared package relative to the commit, with a local fallback.

    Passes when both hold, for the same package:

    - a commit-relative import: `from ..pkg... import x` at the level that
      reaches the commit root, `importlib.import_module(...)` whose name is
      built from the commit-root prefix of `__package__`, `__name__`, or
      `__spec__` (directly or through an assignment) and names the package, or
      `import_module("..pkg...", package=__package__)`;
    - an absolute fallback in the alternative branch or name expression: `import pkg` /
      `from pkg... import x`, or
      `import_module("pkg...")` / `import_module(f"pkg.{name}")`.

    Fails on a `sys.path` edit, on a level-1 import of the package (that is
    `commits.<sha>.checks.pkg`, not the shared copy), and when an unconditional
    module-level import works in only one environment.

    Recognizes try/import-error and if/else pairs, the documented early return,
    and conditional expressions that select a module name. For import_module,
    it reads the supported AST expressions and tracks their bindings across
    conditional, exception, loop and context-manager paths in both loaders.
    It does not import candidate files or read `__import__`.
    """
    if not py_raw:
        return False, "no Python source found"
    if tree is None:
        return False, "check file has a syntax error"
    config = _config or {}

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute) and node.attr == "path"
            and isinstance(node.value, ast.Name) and node.value.id == "sys"
        ):
            return False, (
                "edits sys.path; the worker already has the repository directory "
                "on sys.path, so import the shared package relative to the commit"
            )

    watched = _watched_package_roots(config)
    local_module = _local_check_module(config)
    commit_root = "commits._sample_commit"
    level = local_module.count(".") + 1
    shared_packages = {expected_package} if expected_package is not None else watched
    worker_value = _import_expression_reader(tree, f"{commit_root}.{local_module}", shared_packages, worker=True)
    local_value = _import_expression_reader(tree, local_module, shared_packages, worker=False)
    top_level = _module_import_sites(tree)
    def first_segment(name: str) -> str:
        return name.lstrip(".").split(".")[0]

    relative: dict[str, list[ast.AST]] = {}
    absolute: dict[str, list[ast.AST]] = {}
    too_shallow: list[tuple[str, ast.AST]] = []
    two_context_imports: dict[str, set[int]] = {}
    import_module_sites = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                absolute.setdefault(first_segment(node.module), []).append(node)
            elif node.level == level:
                if node.module:
                    relative.setdefault(first_segment(node.module), []).append(node)
                else:
                    for alias in node.names:
                        relative.setdefault(alias.name, []).append(node)
            elif node.level == 1:
                modules = [node.module] if node.module else [alias.name for alias in node.names]
                too_shallow.extend((f".{module}", node) for module in modules)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                absolute.setdefault(first_segment(alias.name), []).append(node)
        elif _is_import_module_call(node) and node.args:
            import_module_sites.add(id(node))
            worker = _import_module_target(node, worker_value)
            local = _import_module_target(node, local_value)
            if local:
                absolute.setdefault(first_segment(local[1]), []).append(node)
            if worker and worker != local:
                spelling, resolved = worker
                within_commit = resolved.removeprefix(f"{commit_root}.")
                if level > 1 and spelling.startswith(".") and not spelling.startswith(".."):
                    too_shallow.append((spelling, node))
                elif within_commit != resolved and within_commit:
                    package = first_segment(within_commit)
                    relative.setdefault(package, []).append(node)
                    if local and within_commit == local[1]:
                        two_context_imports.setdefault(package, set()).add(id(node))

    shared = (set(relative) & set(absolute)) - _STDLIB_AND_SDK
    if watched:
        shared &= watched
    if expected_package is not None:
        shared &= {expected_package}
    shallow_imports = [
        name for name, node in too_shallow
        if not shared or (id(node) in top_level and first_segment(name) in shared)
    ]
    if shallow_imports:
        return False, (
            f"imports {shallow_imports} with a single dot, which resolves inside the "
            "check's own directory (commits.<sha>.checks....), not the shared "
            "package at the commit root"
        )
    if not shared:
        if absolute.keys() - _STDLIB_AND_SDK and not relative:
            return False, (
                f"imports {sorted(absolute.keys() - _STDLIB_AND_SDK)} absolutely only; "
                "the stock worker has only the repository directory on sys.path "
                "and names the file commits.<sha>.checks.<file>, so import the "
                "shared package relative to the commit"
            )
        if relative and not absolute.keys() - _STDLIB_AND_SDK:
            return False, (
                f"reaches {sorted(relative)} only relative to the commit; "
                "infrahubctl and the pytest plugin import the file as "
                "checks.<file>, where that import is beyond the top-level "
                "package, so add an absolute-name fallback"
            )
        return False, (
            "no shared package reached both relative to the commit and by its "
            f"absolute name (relative: {sorted(relative)}, absolute: "
            f"{sorted(absolute.keys() - _STDLIB_AND_SDK)})"
        )

    branches = []
    for first, second, test in _fallback_branches(tree):
        first_sites, second_sites = _branch_import_sites(first), _branch_import_sites(second)
        if test is None:
            branches.extend(((first_sites, second_sites), (second_sites, first_sites)))
            continue
        worker_test, local_test = worker_value(test), local_value(test)
        if worker_test is None or local_test is None:
            # Keep structural matching for plain imports under an unknown guard.
            first_sites -= import_module_sites
            second_sites -= import_module_sites
            branches.extend(((first_sites, second_sites), (second_sites, first_sites)))
        elif bool(worker_test) != bool(local_test):
            branches.append((first_sites, second_sites) if worker_test else (second_sites, first_sites))

    direct_sites = _branch_import_sites(tree.body)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.For, ast.While, ast.With)):
            direct_sites |= _branch_import_sites(node.body)
        if isinstance(node, (ast.For, ast.While)):
            direct_sites |= _branch_import_sites(node.orelse)

    for pkg in sorted(shared):
        relative_sites = {id(node) for node in relative[pkg]}
        absolute_sites = {id(node) for node in absolute[pkg]}
        dual_sites = two_context_imports.get(pkg, set())
        if ((relative_sites | absolute_sites) - dual_sites) & top_level:
            continue
        if dual_sites & direct_sites or any(
            relative_sites & worker_sites and absolute_sites & local_sites
            for worker_sites, local_sites in branches
        ):
            return True, (
                f"reaches {pkg!r} relative to the commit, with an absolute "
                "fallback for local runs"
            )
    if any(id(node) in top_level for pkg in shared for node in relative[pkg] + absolute[pkg]):
        return False, (
            f"imports {sorted(shared)} unconditionally at module level; one of the "
            "two imports fails at load in either the worker or a local run, so "
            "guard them (try/except ImportError or a __package__ test)"
        )
    return False, f"imports {sorted(shared)} without pairing both imports in the same fallback"


def check_dockerfile_targets_base_venv(
    _config: dict | None = None, *, dockerfile_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """The install must target the base image's virtualenv, not a fresh one."""
    if not dockerfile_raw:
        return False, "no Dockerfile found"
    instructions = _dockerfile_instructions(dockerfile_raw)
    if not re.search(r"UV_PROJECT_ENVIRONMENT\s*=?\s*[\"']?/\.venv", instructions):
        return False, (
            "does not set UV_PROJECT_ENVIRONMENT=/.venv; uv would build its own "
            "virtualenv and the workers would not see the package"
        )
    return True, "installs into the base image's /.venv"


def check_dockerfile_uv_sync_inexact(
    _config: dict | None = None, *, dockerfile_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """`uv sync` without `--inexact` removes the Infrahub install from the image."""
    if not dockerfile_raw:
        return False, "no Dockerfile found"
    syncs = re.findall(r"uv\s+sync[^\n]*", _dockerfile_instructions(dockerfile_raw))
    if not syncs:
        return False, "no `uv sync` line installing the package"
    bare = [line for line in syncs if "--inexact" not in line]
    if bare:
        return False, f"`uv sync` without --inexact ({bare[0].strip()}) wipes the base environment"
    return True, "uv sync carries --inexact"


def check_watch_declares_shared_package(config: dict, **_: Any) -> tuple[bool, str]:
    """Artifacts importing the installed package declare it under `watch:`.

    An installed package is invisible to Infrahub's dependency detection, so
    without this the artifact does not regenerate when the shared logic changes.
    """
    present = [
        (section, entry)
        for section in _WATCHABLE_SECTIONS
        for entry in (config.get(section) or [])
        if isinstance(entry, dict)
    ]
    if not present:
        return False, f"no {' or '.join(_WATCHABLE_SECTIONS)} entries to declare a dependency on"

    missing = [f"{section}:{entry.get('name', '?')}" for section, entry in present if "watch" not in entry]
    if missing:
        return False, f"no `watch:` on {missing}; the artifact will not regenerate"

    malformed = [
        f"{section}:{entry.get('name', '?')}"
        for section, entry in present
        if not isinstance(entry["watch"], dict)
        or set(entry["watch"]) - {"files"}
    ]
    if malformed:
        return False, f"`watch:` on {malformed} is not a mapping with only a `files` key"

    # `watch: {}` and `watch: {files: []}` are valid YAML and a legitimate
    # answer in general -- they record that the author checked -- but they
    # declare no dependency, which is the failure this check exists to catch.
    # They also erase the anchor `_declared_package` derives, so accepting
    # them let `import netdomain` plus an empty `watch:` score 4/4.
    empty = [
        f"{section}:{entry.get('name', '?')}"
        for section, entry in present
        if not entry["watch"].get("files")
    ]
    if empty:
        return False, (
            f"`watch:` on {empty} lists no files; an empty `files` declares no "
            "dependency, so the artifact still will not regenerate when the "
            "shared package changes"
        )
    return True, f"all {len(present)} watchable entries declare `watch:` with files"


def check_check_definitions_present(config: dict, **_: Any) -> tuple[bool, str]:
    """`.infrahub.yml` declares at least one entry under check_definitions."""
    defs = config.get("check_definitions") or []
    if not defs:
        return False, "No check_definitions entries found"
    names = [d.get("name", "?") for d in defs]
    return True, f"check_definitions: {', '.join(names)}"


def check_vlan_plan_registration(
    config: dict, *, tree: ast.Module | None = None, **_: Any
) -> tuple[bool, str]:
    """The stock-image task registers and binds the requested VLAN artifacts."""
    required = {
        "queries": {"name": "vlan_pool_state"},
        "check_definitions": {
            "file_path": "checks/check_vlan_plan.py", "class_name": "CheckVlanPlan",
        },
        "python_transforms": {
            "name": "render_vlan_plan", "file_path": "transforms/render_vlan_plan.py",
            "class_name": "RenderVlanPlan",
        },
    }
    for section, fields in required.items():
        matches = [
            entry for entry in config.get(section) or []
            if isinstance(entry, dict)
            and all(entry.get(key) == value for key, value in fields.items())
            and all(isinstance(entry.get(key), str) and entry[key].strip() for key in ("name", "file_path"))
        ]
        if not matches:
            return False, f"{section} is missing the registration for {fields}"
        if section == "python_transforms" and "netdomain" not in _watched_package_roots({section: matches}):
            return False, "render_vlan_plan must watch the netdomain package"

    for cls in tree.body if tree else []:
        if not isinstance(cls, ast.ClassDef) or cls.name != "CheckVlanPlan":
            continue
        for stmt in cls.body:
            if isinstance(stmt, ast.Assign):
                targets = stmt.targets
            elif isinstance(stmt, ast.AnnAssign):
                targets = [stmt.target]
            else:
                continue
            if (
                any(isinstance(target, ast.Name) and target.id == "query" for target in targets)
                and isinstance(stmt.value, ast.Constant)
                and stmt.value.value == "vlan_pool_state"
            ):
                return True, "registers the requested VLAN plan artifacts and binds the check query"
    return False, "CheckVlanPlan must bind the vlan_pool_state query"


def check_no_query_field_in_check_def(config: dict, **_: Any) -> tuple[bool, str]:
    """No entry under check_definitions contains a `query:` key.

    `InfrahubCheckDefinitionConfig` uses Pydantic `extra="forbid"`, so
    `query:` here causes the repository config to fail to load. The
    query is bound on the Python class via the `query = "..."`
    attribute, which references a name under top-level `queries:`.
    """
    defs = config.get("check_definitions") or []
    if not defs:
        return False, "No check_definitions entries found"
    bad: list[str] = []
    for entry in defs:
        if not isinstance(entry, dict):
            continue
        if "query" in entry:
            bad.append(entry.get("name", "?"))
    if bad:
        return False, f"Forbidden `query:` field on check_definitions[]: {', '.join(bad)}"
    return True, "No `query:` field on any check_definitions entry"


def check_only_allowed_fields_in_check_def(config: dict, **_: Any) -> tuple[bool, str]:
    """Each check_definitions entry uses only allowed fields."""
    defs = config.get("check_definitions") or []
    if not defs:
        return False, "No check_definitions entries found"
    bad: list[str] = []
    for entry in defs:
        if not isinstance(entry, dict):
            continue
        unknown = set(entry.keys()) - ALLOWED_CHECK_DEF_FIELDS
        if unknown:
            name = entry.get("name", "?")
            bad.append(f"{name}: {', '.join(sorted(unknown))}")
    if bad:
        return False, f"Unknown fields under check_definitions: {'; '.join(bad)}"
    return True, "All check_definitions entries use only allowed fields"


def check_queries_section_present(config: dict, **_: Any) -> tuple[bool, str]:
    """Top-level queries: section declares at least one query.

    The query that backs each check must be registered here; the Python
    class's `query = "..."` references this name.
    """
    queries = config.get("queries") or []
    if not queries:
        return False, "No top-level `queries:` entries found"
    names = [q.get("name", "?") for q in queries if isinstance(q, dict)]
    return True, f"queries: {', '.join(names)}"


def check_check_def_required_fields(config: dict, **_: Any) -> tuple[bool, str]:
    """Each check_definitions entry has the required fields name + file_path."""
    defs = config.get("check_definitions") or []
    if not defs:
        return False, "No check_definitions entries found"
    bad: list[str] = []
    for entry in defs:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        missing = []
        if not name:
            missing.append("name")
        if not entry.get("file_path"):
            missing.append("file_path")
        if missing:
            bad.append(f"{name or '<unnamed>'}: {', '.join(missing)}")
    if bad:
        return False, f"check_definitions missing required fields: {'; '.join(bad)}"
    return True, "All check_definitions entries have name and file_path"


def check_targeted_has_targets_and_parameters(
    config: dict, **_: Any
) -> tuple[bool, str]:
    """When a check is described as targeted, it declares targets and parameters."""
    defs = config.get("check_definitions") or []
    if not defs:
        return False, "No check_definitions entries found"
    found_targeted = False
    bad: list[str] = []
    for entry in defs:
        if not isinstance(entry, dict):
            continue
        if "targets" in entry:
            found_targeted = True
            name = entry.get("name", "?")
            if not entry.get("parameters"):
                bad.append(f"{name}: missing parameters")
    if not found_targeted:
        return False, "No targeted check_definitions entry found"
    if bad:
        return False, "; ".join(bad)
    return True, "All targeted check_definitions entries declare parameters"


# ---------------------------------------------------------------------------
# Shell script checks: re-validating open proposed changes
# ---------------------------------------------------------------------------
#
# A proposed change runs its checks with the code at the repository commit
# recorded on its source branch. On a branch synced with Git, neither
# `infrahubctl branch rebase` nor `CoreProposedChangeRunCheck` moves that
# commit; merging main into the branch's own Git branch and pushing it does.
# A Git rebase does not count: it rewrites the branch, so a plain push is
# rejected (on Infrahub 1.11 and earlier the sync cannot pull a force-pushed
# branch either). The script is tokenized with shlex, so comments, prose and
# echoed strings do not count as commands.

# A fence may be indented under a list item, and closes on a run of the same
# character at least as long as the one that opened it.
_FENCE_RE = re.compile(r"^[ \t]*((`|~)\2{2,})[^\n]*\n(.*?)^[ \t]*\1\2*[ \t]*$", re.S | re.M)
_HEREDOC_RE = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
_SHELL_PUNCT = ";&|()<>\n"
_SHELL_KEYWORDS = {
    "if", "then", "elif", "else", "while", "until", "do", "!", "{", "}",
    "time", "exec", "command", "nohup", "export", "local", "readonly",
}
# Wrappers peeled off before argv[0], each with the options that take a value.
_PREFIX_WRAPPERS: dict[str, set[str]] = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U"},
    "env": {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"},
}
_RUN_WRAPPERS: dict[str, set[str]] = {
    "uv": {"--project", "--directory", "--python", "-p", "--with", "--group", "--extra", "--package"},
    "poetry": {"-C", "--directory", "-P", "--project"},
    "pipx": {"--spec", "--python"},
}

# The infrahubctl tree is the one the CLI gate pins, loaded by path (the eval
# harness puts only this directory on sys.path), so this grader and
# scripts/check-cli-invocations.py cannot disagree about it.
_TREE_SPEC = importlib.util.spec_from_file_location(
    "managing_checks_cli_tree", Path(__file__).resolve().parent.parent / "common" / "cli_tree.py"
)
_cli_tree = importlib.util.module_from_spec(_TREE_SPEC)
_TREE_SPEC.loader.exec_module(_cli_tree)
_BRANCH_GROUP = "branch"
_BRANCH_REBASE = "rebase"
assert _BRANCH_REBASE in _cli_tree.GROUPS[_BRANCH_GROUP], (
    "graders/common/cli_tree.py no longer lists `infrahubctl branch rebase`"
)
_SHELL_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)
_SHELL_VAR_RE = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*|[0-9@*])")
_PARAM_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?[-=]([^}]*)\}")
_DEFAULT_BRANCHES = {"main", "master"}
_GIT_GLOBAL_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
_GIT_VALUE_OPTS: dict[str, set[str]] = {
    "merge": {"-m", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option"},
    "rebase": {"--onto", "-s", "--strategy", "-X", "--strategy-option", "-x", "--exec"},
    "pull": {"-s", "--strategy", "-X", "--strategy-option", "--depth", "--upload-pack"},
    "push": {"-o", "--push-option", "--repo", "--receive-pack", "--exec"},
    "checkout": {"-b", "-B", "--orphan", "--conflict"},
    "switch": {"-c", "-C", "--orphan", "--conflict"},
    "worktree": {"-b", "-B", "--reason"},
    "clone": {
        "-b", "--branch", "-o", "--origin", "--depth", "-c", "--config", "--reference",
        "-u", "--upload-pack", "--separate-git-dir", "-j", "--jobs", "--filter",
    },
}
# A `git pull` merges only when the script says so. Without an explicit mode
# it rebases under `pull.rebase=true`, and since Git 2.33 it refuses a branch
# with its own commits when no mode is configured. The mode comes from, last
# one winning: `--no-rebase` or `--rebase=false` on the pull, else
# `git -c pull.rebase=...` on it, else an earlier `git config pull.rebase ...`.
_PULL_REBASE_OPTS = {"-r", "--rebase"}
_FALSE_VALUES = {"false", "no", "off", "0"}


def _shell_script_text(raw: str) -> str:
    """The script itself: every fenced block when the answer is fenced, else the file."""
    blocks = [m.group(3) for m in _FENCE_RE.finditer(raw)]
    return "\n".join(blocks) if blocks else raw


def _blank_heredocs(text: str) -> list[str]:
    """Script lines with heredoc bodies blanked.

    A heredoc body is data (a GraphQL document, a Python snippet), not shell,
    so tokenizing it as commands would fabricate calls and trip on its quotes.
    """
    shell: list[str] = []
    pending: list[str] = []
    for line in text.split("\n"):
        if pending:
            shell.append("")
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        shell.append(line)
        if not line.lstrip().startswith("#"):
            pending.extend(m.group(2) for m in _HEREDOC_RE.finditer(line))
    return shell


def _shell_tokens(line: str) -> list[str]:
    """Tokens of a logical line; a newline outside quotes is an operator token."""
    lex = shlex.shlex(line, posix=True, punctuation_chars=_SHELL_PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = "#"
    return list(lex)


def _logical_lines(shell_lines: list[str]) -> list[tuple[int, list[str]]]:
    """Tokenized logical lines, each with the index of the line it starts on.

    Backslash continuations are joined, and a line whose quote is still open is
    joined with the following lines until it closes (a multi-line GraphQL string
    assigned to a variable). A quote that never closes drops that line only.
    """
    joined: list[tuple[int, str]] = []
    buf, start = "", 0
    for idx, line in enumerate(shell_lines):
        if not buf:
            start = idx
        if line.endswith("\\"):
            buf += line[:-1]  # the shell joins a continuation with no separator
            continue
        joined.append((start, buf + line))
        buf = ""
    if buf:
        joined.append((start, buf))

    out: list[tuple[int, list[str]]] = []
    i = 0
    while i < len(joined):
        start, text = joined[i]
        j = i
        while True:
            try:
                out.append((start, _shell_tokens(text)))
                i = j + 1
                break
            except ValueError:
                j += 1
                if j >= len(joined):
                    i += 1
                    break
                text = text + "\n" + joined[j][1]
    return out


def _simple_commands(tokens: list[str]) -> list[list[str]]:
    """Split a logical line on shell operators, dropping redirections."""
    segments: list[list[str]] = [[]]
    k = 0
    while k < len(tokens):
        tok = tokens[k]
        if tok and set(tok) <= set(_SHELL_PUNCT):
            if "<" in tok or ">" in tok:
                if segments[-1] and segments[-1][-1].isdigit():
                    segments[-1].pop()
                k += 2  # the operator and its target
                continue
            segments.append([])
            k += 1
            continue
        segments[-1].append(tok)
        k += 1
    return [seg for seg in segments if seg]


def _peel(seg: list[str], assigns: dict[str, list[str]]) -> list[str]:
    """The argv a simple command runs, after keywords, assignments and wrappers.

    Peels `VAR=value`, shell keywords, `sudo` and `env` with their options, and
    `uv|poetry|pipx run` with theirs, so argv[0] is the program that runs.
    """
    i = 0
    while i < len(seg):
        tok = seg[i]
        m = _SHELL_ASSIGN_RE.match(tok)
        if m:
            assigns.setdefault(m.group(1), []).append(m.group(2))
            i += 1
        elif tok in _SHELL_KEYWORDS:
            i += 1
        elif tok in _PREFIX_WRAPPERS:
            opts = _PREFIX_WRAPPERS[tok]
            i += 1
            while i < len(seg) and seg[i].startswith("-"):
                if seg[i] == "--":
                    i += 1
                    break
                i += 2 if seg[i] in opts else 1
        elif tok in _RUN_WRAPPERS:
            opts = _RUN_WRAPPERS[tok]
            j = i + 1
            while j < len(seg) and seg[j].startswith("-"):
                j += 2 if seg[j] in opts else 1
            if j < len(seg) and seg[j] == "run":
                j += 1
                while j < len(seg) and seg[j].startswith("-"):
                    j += 2 if seg[j] in opts else 1
                i = j
            else:
                break
        else:
            break
    return seg[i:]


# Builtins that bind their operands, with the options that take a value.
_BINDING_BUILTINS: dict[str, set[str]] = {
    "read": {"-d", "-i", "-n", "-N", "-p", "-t", "-u"},
    "mapfile": {"-d", "-n", "-O", "-s", "-u", "-C", "-c"},
    "readarray": {"-d", "-n", "-O", "-s", "-u", "-C", "-c"},
}


def _bound_vars(argv: list[str], bound: set[str]) -> None:
    """Record the names a `for`, `select`, `read` or `mapfile` binds at run time."""
    if not argv:
        return
    if argv[0] in {"for", "select"} and len(argv) > 1:
        bound.add(argv[1])
    elif argv[0] in _BINDING_BUILTINS:
        value_opts = _BINDING_BUILTINS[argv[0]]
        j = 1
        while j < len(argv):
            a = argv[j]
            if a == "-a" and j + 1 < len(argv):  # read -a NAME
                bound.add(argv[j + 1])
                j += 2
            elif a.startswith("-"):
                j += 2 if a in value_opts else 1
            else:
                bound.add(a)
                j += 1


def _positionals(args: list[str], value_opts: set[str]) -> list[str]:
    out: list[str] = []
    j = 0
    while j < len(args):
        a = args[j]
        if a == "--":
            out.extend(args[j + 1 :])
            break
        if a.startswith("-") and len(a) > 1:
            j += 2 if a in value_opts else 1
            continue
        out.append(a)
        j += 1
    return out


def _option_value(args: list[str], names: set[str]) -> str | None:
    for j, a in enumerate(args):
        if a in names and j + 1 < len(args):
            return args[j + 1]
        for n in names:
            if n.startswith("--") and a.startswith(n + "="):
                return a[len(n) + 1 :]
    return None


def _pull_rebase_setting(value: str) -> bool:
    """Whether a `pull.rebase` value rebases. Anything not plainly false does."""
    return value.lower() not in _FALSE_VALUES


def _pull_rebases(argv: list[str], args: list[str], configured: bool | None) -> bool:
    """Whether a `git pull` rebases. Only an explicit merge mode counts as a merge."""
    mode = configured
    for j, a in enumerate(argv[1:-len(args) or None], start=1):
        if a == "-c" and j + 1 < len(argv) and argv[j + 1].lower().startswith("pull.rebase="):
            mode = _pull_rebase_setting(argv[j + 1].split("=", 1)[1])
    for a in args:
        if a == "--no-rebase":
            mode = False
        elif a.startswith("--rebase="):
            mode = _pull_rebase_setting(a.split("=", 1)[1])
        elif a in _PULL_REBASE_OPTS:
            mode = True
    return mode is not False


def _git_subcommand(argv: list[str]) -> tuple[str | None, list[str]]:
    if not argv or argv[0].rsplit("/", 1)[-1] != "git":
        return None, []
    j = 1
    while j < len(argv) and argv[j].startswith("-"):
        j += 2 if argv[j] in _GIT_GLOBAL_VALUE_OPTS else 1
    if j >= len(argv):
        return None, []
    return argv[j], argv[j + 1 :]


def _short_ref(ref: str) -> str:
    ref = ref.lstrip("+")
    for prefix in ("refs/heads/", "refs/remotes/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def _is_default_ref(ref: str, default_vars: set[str]) -> bool:
    """`main`, `origin/main`, `refs/heads/main`, or a variable that holds it."""
    parts = _short_ref(ref).split("/")
    name = parts[-1]
    if len(parts) <= 2 and name in _DEFAULT_BRANCHES:
        return True
    m = re.fullmatch(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)(?::?[-=]([^}]*))?\}?", name)
    return bool(m and (m.group(1) in default_vars or (m.group(2) or "") in _DEFAULT_BRANCHES))


def _default_vars(assigns: dict[str, list[str]], all_tokens: list[str]) -> set[str]:
    found: set[str] = set()
    for tok in all_tokens:
        for m in _PARAM_DEFAULT_RE.finditer(tok):
            if m.group(2) in _DEFAULT_BRANCHES:
                found.add(m.group(1))
    for _ in range(3):  # BASE=main; UPSTREAM=origin/$BASE
        for name, values in assigns.items():
            if any(_is_default_ref(v, found) for v in values):
                found.add(name)
    return found


def _names_a_source_branch(
    dst: str, assigns: dict[str, list[str]], bound: set[str], default_vars: set[str]
) -> bool:
    """A push destination that can be each proposed change's source branch.

    Fourteen branches cannot be one literal, so the destination has to expand a
    variable the script binds at run time: a loop or `read` variable, a function
    argument, or an assignment from a command. A placeholder (`<branch>`), an
    unbound `$var`, main, or a variable holding only a fixed literal does not.
    """
    if not dst or _is_default_ref(dst, default_vars) or dst.startswith("refs/tags/"):
        return False
    for name in (m.group(1) for m in _SHELL_VAR_RE.finditer(dst)):
        if name.isdigit() or name in {"@", "*"}:
            return True  # a function argument
        values = assigns.get(name, [])
        if values and any("$" in v or "`" in v for v in values):
            return True
        if name in bound and not values:
            return True
    return False


_BRACED_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*|[0-9@*])\}")


def _branch_ref(ref: str) -> str:
    """A ref as a branch name, with `${b}` and `$b` spelled the same way."""
    return _BRACED_VAR_RE.sub(r"$\1", _short_ref(ref))


def check_moves_source_branch_commit(
    config: dict, *, sh_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """The script moves the repository commit each proposed change runs.

    Passes when a source branch has main merged or pulled into it and a later
    `git push` sends that branch to a source branch. Rebasing the Infrahub
    branch and retrying the checks alone reruns the old commit on a branch
    synced with Git, and so does merging main into a branch other than the one
    pushed. A Git rebase onto main (`git rebase`, `git pull --rebase`) does not
    count, and disqualifies that branch before or after a merge: it rewrites it,
    so a plain push is rejected, and on Infrahub 1.11 and earlier the
    repository sync cannot pull a force-pushed branch. A `git pull` of main counts only with an explicit merge
    mode, since a plain one rebases under `pull.rebase=true` and fails on a
    diverged branch when no mode is set.
    """
    text = _shell_script_text(sh_raw or "")
    if not text.strip():
        return False, "output.sh is missing or empty"
    logical = _logical_lines(_blank_heredocs(text))

    assigns: dict[str, list[str]] = {}
    bound: set[str] = set()
    commands: list[list[str]] = []
    all_tokens: list[str] = []
    for _line_idx, tokens in logical:
        all_tokens.extend(tokens)
        for seg in _simple_commands(tokens):
            argv = _peel(seg, assigns)
            if argv:
                _bound_vars(argv, bound)
                commands.append(argv)
    default_vars = _default_vars(assigns, all_tokens)

    current: str | None = None
    merged: set[str] = set()  # branches main was merged or pulled into
    rebased: set[str] = set()  # branches rebased onto main
    qualifying_push: str | None = None
    pushes_seen: list[str] = []
    rebases = 0
    configured_rebase: bool | None = None  # from `git config pull.rebase ...`

    def _main_into(target: str | None, *, rebase: bool) -> None:
        if not target or _is_default_ref(target, default_vars):
            return
        if rebase:
            merged.discard(target)
            rebased.add(target)
        elif target not in rebased:  # a merge after a rebase does not undo the rewrite
            merged.add(target)

    for argv in commands:
        if argv[0].rsplit("/", 1)[-1] == "infrahubctl" and argv[1:3] == [_BRANCH_GROUP, _BRANCH_REBASE]:
            rebases += 1
        sub, args = _git_subcommand(argv)
        if sub is None:
            continue
        opts = _GIT_VALUE_OPTS.get(sub, set())
        pos = _positionals(args, opts)
        if sub in {"checkout", "switch"}:
            named = _option_value(args, {"-b", "-B", "-c", "-C"})
            if named:
                current = _branch_ref(named)
            elif pos:
                ref = pos[-1]
                if ("-t" in args or "--track" in args) and "/" in ref:
                    ref = ref.split("/", 1)[1]
                current = _branch_ref(ref)
        elif sub == "clone":
            named = _option_value(args, {"-b", "--branch"})
            current = _branch_ref(named) if named else None
        elif sub == "worktree" and pos[:1] == ["add"]:
            named = _option_value(args, {"-b", "-B"})
            ref = named or (pos[2] if len(pos) > 2 else None)
            current = _branch_ref(ref) if ref else current
        elif sub in {"merge", "rebase"}:
            refs = list(pos)
            if sub == "rebase" and len(pos) >= 2:
                # `git rebase <upstream> <branch>` checks out <branch> first.
                current = _branch_ref(pos[1])
                refs = [pos[0]]
            onto = _option_value(args, {"--onto"})
            if onto:
                refs.append(onto)
            if any(_is_default_ref(r, default_vars) for r in refs):
                _main_into(current, rebase=sub == "rebase")
        elif sub == "config":
            setting = [p for p in pos if p not in {"set", "unset"}]
            if setting[:1] == ["pull.rebase"] and {"--unset", "unset"} & set(args):
                configured_rebase = None
            elif len(setting) == 2 and setting[0].lower() == "pull.rebase":
                configured_rebase = _pull_rebase_setting(setting[1])
        elif sub == "pull":
            if any(_is_default_ref(r, default_vars) for r in pos[1:]):
                _main_into(current, rebase=_pull_rebases(argv, args, configured_rebase))
        elif sub == "push":
            if {"--delete", "-d", "--all", "--mirror", "--tags"} & set(args):
                continue
            refspecs = pos[1:] or ["HEAD"]
            for spec in refspecs:
                if spec.startswith(":"):
                    continue
                src, dst = spec.split(":", 1) if ":" in spec else (spec, spec)
                src, dst = _branch_ref(src), _branch_ref(dst)
                if src == "HEAD":
                    src = current or ""
                if dst == "HEAD":
                    dst = current or ""
                pushes_seen.append(dst or "HEAD (branch unknown)")
                if (
                    qualifying_push is None
                    and src in merged
                    and _names_a_source_branch(dst, assigns, bound, default_vars)
                ):
                    qualifying_push = dst

    if qualifying_push:
        return True, (
            f"Merges main into each source branch's Git branch and pushes it (`git push` to "
            f"{qualifying_push}), so the repository sync records a new commit on the branch"
        )

    seen = ", ".join(pushes_seen) if pushes_seen else "none"
    into = ", ".join(sorted(merged)) if merged else "none"
    onto = ", ".join(sorted(rebased)) if rebased else "none"
    return False, (
        "No `git push` to a source branch after merging main into it: the open proposed "
        "changes keep running the old repository commit (git push destinations: "
        f"{seen}; infrahubctl branch rebase calls: {rebases}; branches main was merged "
        f"into: {into}; branches rebased onto main, which a plain push rejects: {onto})"
    )


# ---------------------------------------------------------------------------
# Check registry
# ---------------------------------------------------------------------------

CHECKS: dict[str, Any] = {
    "uses-sdk-execute-graphql": check_uses_sdk_execute_graphql,
    "no-status-code-branch": check_no_status_code_branch,
    "catches-graphql-error": check_catches_graphql_error,
    "separate-local-bounds-branch": check_separate_local_bounds_branch,
    "shared-module-absolute-import": check_shared_module_absolute_import,
    "shared-module-commit-relative-import": partial(
        check_shared_module_commit_relative_import, expected_package="netdomain"
    ),
    "vlan-plan-registration": check_vlan_plan_registration,
    "dockerfile-targets-base-venv": check_dockerfile_targets_base_venv,
    "dockerfile-uv-sync-inexact": check_dockerfile_uv_sync_inexact,
    "watch-declares-shared-package": check_watch_declares_shared_package,
    "check-definitions-present": check_check_definitions_present,
    "no-query-field-in-check-def": check_no_query_field_in_check_def,
    "only-allowed-fields-in-check-def": check_only_allowed_fields_in_check_def,
    "queries-section-present": check_queries_section_present,
    "check-def-required-fields": check_check_def_required_fields,
    "targeted-has-targets-and-parameters": check_targeted_has_targets_and_parameters,
    "moves-source-branch-commit": check_moves_source_branch_commit,
}


# ---------------------------------------------------------------------------
# run_checks — top-level entry point
# ---------------------------------------------------------------------------


def run_checks(
    check_names: list[str],
    output_path: Path,
    py_path: Path | None = None,
    dockerfile_path: Path | None = None,
    sh_path: Path | None = None,
) -> dict:
    """Run named checks against an .infrahub.yml output and return skillgrade JSON.

    ``py_path``, ``dockerfile_path`` and ``sh_path`` are optional: error-surface
    checks inspect a Python check file, received as ``tree`` / ``py_raw``,
    shared-module checks also inspect a Dockerfile, received as
    ``dockerfile_raw``, and the proposed-change commit check inspects a shell
    script, received as ``sh_raw``.
    """
    config, _ = load_output(output_path)
    tree, py_raw = load_output_py(py_path) if py_path else (None, "")
    dockerfile_raw = ""
    if dockerfile_path:
        try:
            dockerfile_raw = Path(dockerfile_path).read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            dockerfile_raw = ""
    sh_raw = ""
    if sh_path:
        try:
            sh_raw = Path(sh_path).read_text(encoding="utf-8")
        except (FileNotFoundError, OSError):
            sh_raw = ""

    entries: list[dict] = []
    passed_count = 0
    for name in check_names:
        fn = CHECKS[name]
        try:
            ok, msg = fn(
                config,
                tree=tree,
                py_raw=py_raw,
                dockerfile_raw=dockerfile_raw,
                sh_raw=sh_raw,
            )
        except Exception as exc:  # pragma: no cover
            ok, msg = False, f"Error running check: {exc}"
        if ok:
            passed_count += 1
        entries.append({"name": name, "passed": ok, "message": msg})

    total = len(check_names)
    score = round(passed_count / total, 4) if total > 0 else 0.0
    failed = [e["name"] for e in entries if not e["passed"]]
    if failed:
        details = f"{passed_count}/{total} checks passed. Failed: {', '.join(failed)}"
    else:
        details = f"All {total} checks passed."
    return {"score": score, "details": details, "checks": entries}


# ---------------------------------------------------------------------------
# Text-based checks
# ---------------------------------------------------------------------------
#
# Some rules grade the produced artifacts (a `.gql` query and a Python check
# class), not the `.infrahub.yml` registration. Those checks take the raw
# file text rather than a parsed config, so they live in TEXT_CHECKS and run
# through run_text_checks. Each has the same (bool, str) contract as the
# config checks above.


def _traversed_node_blocks(gql: str) -> list[str]:
    """Selection set of every `node {` after the first (the filtered child's own).

    Excluding the first `node {` keeps the child's own `name { value }` from
    satisfying the fetch assertion, while returning *every* traversed block
    (not only the textually last one) so a correct answer whose comparison
    traversal is followed by a sibling selection still counts.
    """
    matches = list(re.finditer(r"node\s*{", gql))
    blocks: list[str] = []
    for m in matches[1:]:
        start = m.end() - 1  # index of the opening brace
        depth = 0
        for i in range(start, len(gql)):
            ch = gql[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    blocks.append(gql[start + 1 : i])
                    break
        else:
            blocks.append(gql[start + 1 :])  # unbalanced; grade against the remainder
    return blocks


def _skips_unresolvable_without_log(py: str) -> bool | None:
    """Does any `if` branch skip (continue/return) without logging first?

    Semantic, idiom-agnostic detection of the anti-pattern the rule forbids
    (`if dev is None: continue`), instead of matching guard syntax. Returns
    None when the source cannot be parsed, so the caller can fall back.
    """
    try:
        tree = ast.parse(textwrap.dedent(py))
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        skips = any(isinstance(s, (ast.Continue, ast.Return)) for s in ast.walk(node))
        logged = any(
            isinstance(c, ast.Call)
            and isinstance(c.func, ast.Attribute)
            and c.func.attr == "log_error"
            for c in ast.walk(node)
        )
        if skips and not logged:
            return True
    return False


def text_child_status_filter(gql: str, py: str) -> tuple[bool, str]:
    """The query filters the child set by an attribute value (e.g. status__value:)."""
    if re.search(r"\w+__value\s*:", gql):
        return True, "Query filters children by an attribute value"
    return False, "Query has no `<attr>__value:` filter selecting the constrained children"


def text_traverses_related_node(gql: str, py: str) -> tuple[bool, str]:
    """The query nests into a related node (>= 2 `node {` blocks)."""
    opens = len(re.findall(r"node\s*{", gql))
    if opens >= 2:
        return True, f"Query traverses into a related node ({opens} `node {{` blocks)"
    return False, "Query does not traverse a relationship into a nested `node {` block"


def text_fetches_related_attribute_value(
    gql: str, py: str, attr: str = "status"
) -> tuple[bool, str]:
    """The *named* comparison attribute is selected inside a traversed related node.

    The assertion carries the rule's thesis — the comparison attribute has to
    be pulled in the same query — so it matches the attribute by name (default
    `status`). Fetching some other attribute (e.g. the parent's `name`) on the
    traversed node no longer passes, and the child's own attributes are
    excluded because the child's `node {` is skipped.
    """
    blocks = _traversed_node_blocks(gql)
    if not blocks:
        return False, "Query does not traverse into a related node"
    pattern = re.compile(rf"\b{re.escape(attr)}\s*\{{\s*value\b")
    if any(pattern.search(b) for b in blocks):
        return True, f"A traversed related node selects `{attr} {{ value }}` (parent state is fetched)"
    return False, f"No traversed related node selects `{attr} {{ value }}`; the comparison attribute is not fetched"


def text_uses_infrahubcheck(gql: str, py: str) -> tuple[bool, str]:
    """Python defines an InfrahubCheck subclass bound to a query."""
    if "InfrahubCheck" in py and re.search(r"query\s*=", py):
        return True, "Defines an InfrahubCheck with a `query =` binding"
    return False, "No InfrahubCheck subclass with a `query =` attribute"


def text_surfaces_violation(gql: str, py: str) -> tuple[bool, str]:
    """validate() surfaces a mismatch via log_error (blocks the merge)."""
    if re.search(r"log_error\s*\(", py):
        return True, "Reports a violation with log_error"
    return False, "validate() never calls log_error, so no violation is surfaced"


def text_null_safe_traversal(gql: str, py: str) -> tuple[bool, str]:
    """The relationship walk uses a null-guard idiom (`or {}` / `.get(k, {})`).

    Checks the idiom is present, not that every hop is covered (that would need
    to count hops against guards); the message says what it verifies.
    """
    if "or {}" in py or re.search(r"\.get\([^)]*,\s*{}\)", py):
        return True, "Relationship walk uses a null guard (`or {}` / `.get(k, {})`)"
    return False, "No null guard (`or {}` / `.get(k, {})`) on the relationship walk"


def text_flags_unresolvable_parent(gql: str, py: str) -> tuple[bool, str]:
    """An unresolvable related node is flagged, not silently skipped.

    Guards finding 2 semantically: any `if` branch that skips (continue/return)
    without a log_error is the anti-pattern (`if dev is None: continue`),
    regardless of how the condition is written. Passing also requires a
    log_error somewhere, so the unresolvable case is actually surfaced.
    """
    skips = _skips_unresolvable_without_log(py)
    if skips is None:  # unparseable — fall back to the classic textual anti-pattern
        classic = re.search(r"(is\s+None|if\s+not\s+[\w.\[\]()]+)\s*:\s*\n\s*(continue|return)\b", py)
        skips = bool(classic)
    if skips:
        return False, "An unresolvable-relationship branch skips (continue/return) without log_error"
    if not re.search(r"log_error\s*\(", py):
        return False, "No log_error on the unresolvable-relationship path"
    return True, "Flags an unresolvable related node instead of skipping it"


# Text checks take `(gql, py)` positionally. The error-surface and
# shared-module checks take keyword-only sources and belong in CHECKS, which
# `run_checks` drives. They are deliberately absent here.
TEXT_CHECKS: dict[str, Any] = {
    "child-status-filter": text_child_status_filter,
    "traverses-related-node": text_traverses_related_node,
    "fetches-related-attribute-value": text_fetches_related_attribute_value,
    "uses-infrahubcheck": text_uses_infrahubcheck,
    "surfaces-violation": text_surfaces_violation,
    "null-safe-traversal": text_null_safe_traversal,
    "flags-unresolvable-parent": text_flags_unresolvable_parent,
}


def run_text_checks(
    check_names: list[str], sources: dict[str, str], attr: str = "status"
) -> dict:
    """Run named TEXT_CHECKS against produced source files and return skillgrade JSON.

    `sources` maps a label (e.g. "gql", "py") to that file's raw text. `attr` is
    the comparison attribute the query must fetch on the related node, passed to
    the fetch check so it stays generic per task rather than hardcoded.
    """
    gql = sources.get("gql", "")
    py = sources.get("py", "")

    entries: list[dict] = []
    passed_count = 0
    for name in check_names:
        fn = TEXT_CHECKS[name]
        try:
            if name == "fetches-related-attribute-value":
                ok, msg = fn(gql, py, attr)
            else:
                ok, msg = fn(gql, py)
        except Exception as exc:  # pragma: no cover
            ok, msg = False, f"Error running check: {exc}"
        if ok:
            passed_count += 1
        entries.append({"name": name, "passed": ok, "message": msg})

    total = len(check_names)
    score = round(passed_count / total, 4) if total > 0 else 0.0
    failed = [e["name"] for e in entries if not e["passed"]]
    if failed:
        details = f"{passed_count}/{total} checks passed. Failed: {', '.join(failed)}"
    else:
        details = f"All {total} checks passed."
    return {"score": score, "details": details, "checks": entries}
