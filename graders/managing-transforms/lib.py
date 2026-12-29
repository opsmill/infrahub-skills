"""Shared grader library for infrahub-managing-transforms evaluations.

Provides text-parsing helpers for ``.gql`` files, Python AST
helpers for ``.py`` files, individual check functions, a
``CHECKS`` registry, and the top-level ``run_checks`` entry
point that returns skillgrade JSON.

Five output kinds are supported:

- ``output.gql`` — raw GraphQL query text. The union-fragments
  checks use simple regex/text matching rather than a full
  GraphQL parser; this is fragile by design but cheap and
  matches the failure shape we care about.
- ``output.py`` — Python source for the artifact-regen polling
  eval. Checks use AST parsing.
- ``output.md`` — a workflow plan (Markdown). The pre-merge
  dry-run checks scan it for the dry-run command and pre-merge
  framing.
- ``output.yml`` — an ``.infrahub.yml`` manifest for the
  watch.files eval. Checks inspect the parsed mapping to see
  which dependencies each transform declares.
- ``output.j2`` — a Jinja2 template for the artifact query
  scope eval. The check renders it with ``jinja2`` against the
  response the answer's ``output.gql`` produces on an offline
  fixture graph; ``output.gql`` is parsed with a small GraphQL
  parser in this file, not matched as text.

Usage (in a per-task grader script)::

    from pathlib import Path
    from lib import run_checks

    result = run_checks(
        ["query-uses-inline-fragments-for-location"],
        {"gql": Path("output.gql")},
    )
"""

from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path
from typing import Any, Iterator

import yaml


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------


def load_output_gql(path: Path) -> str:
    """Load a GraphQL query file. Returns empty string on missing file."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return ""


def load_output_md(path: Path) -> str:
    """Load a Markdown/plan file. Returns empty string on missing file."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, OSError):
        return ""


_YAML_FENCE = re.compile(r"^```(?:yaml|yml)\s*\n(.*?)^```", re.MULTILINE | re.DOTALL)


def load_output_yaml(path: Path) -> dict:
    """Load an ``.infrahub.yml`` manifest and return the parsed mapping.

    Returns ``{}`` when the file is missing, unparseable, or not a
    mapping. A document wrapped in a ```yaml fence is unwrapped first,
    so a model that formats its answer as a code block still grades.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return {}
    fence = _YAML_FENCE.search(raw)
    if fence:
        raw = fence.group(1)
    try:
        doc = yaml.safe_load(raw)
    except yaml.YAMLError:
        return {}
    return doc if isinstance(doc, dict) else {}


def load_output_py(path: Path) -> tuple[ast.Module | None, str]:
    """Load a Python source file and return ``(parsed_tree, raw_text)``.

    Returns ``(None, "")`` if the file does not exist.
    Returns ``(None, raw)`` if the file exists but has a syntax error.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return None, ""
    try:
        tree = ast.parse(raw)
    except SyntaxError:
        return None, raw
    return tree, raw


# ---------------------------------------------------------------------------
# GraphQL text helpers
# ---------------------------------------------------------------------------


_INLINE_FRAGMENT_RE = re.compile(r"\.\.\.\s*on\s+([A-Za-z_][A-Za-z0-9_]*)")


def find_inline_fragments(gql_text: str) -> list[str]:
    """Return all type names appearing in ``... on <TypeName>``."""
    return _INLINE_FRAGMENT_RE.findall(gql_text or "")


def _find_balanced_block(text: str, start: int) -> str | None:
    """Given an index pointing at ``{``, return the substring up to
    the matching ``}`` (inclusive). Returns ``None`` on imbalance.
    """
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def block_for_relationship(gql_text: str, rel_name: str) -> str | None:
    """Return the text of ``<rel_name> { ... }`` (first occurrence)."""
    pattern = re.compile(rf"\b{re.escape(rel_name)}\s*\{{")
    match = pattern.search(gql_text or "")
    if not match:
        return None
    return _find_balanced_block(gql_text, match.end() - 1)


def field_appears_directly_under_union(
    gql_text: str, rel_name: str, field: str
) -> bool:
    """Heuristic: does the query select ``<field>`` inside
    ``<rel_name> { node { ... } }`` *without* a preceding
    ``... on <Type>`` fragment in that same node block?

    Returns ``False`` if the relationship isn't queried at all,
    or if the query uses inline fragments around the field.
    """
    block = block_for_relationship(gql_text, rel_name)
    if block is None:
        return False
    # Find the inner `node { ... }` block
    node_match = re.search(r"\bnode\s*\{", block)
    if not node_match:
        return False
    node_block = _find_balanced_block(block, node_match.end() - 1)
    if node_block is None:
        return False
    # If there are inline fragments inside this node block, treat as safe.
    if find_inline_fragments(node_block):
        return False
    # Otherwise, does the field appear as a direct sub-selection?
    field_pattern = re.compile(rf"\b{re.escape(field)}\s*\{{")
    return bool(field_pattern.search(node_block))


# ---------------------------------------------------------------------------
# Python AST helpers
# ---------------------------------------------------------------------------


def _iter_calls(tree: ast.Module) -> Iterator[ast.Call]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


_ARTIFACT_GENERATE_PATH = "/api/artifact/generate"


def _string_contains(node: ast.AST, needle: str) -> bool:
    """True if ``node`` is a string literal or f-string containing ``needle``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return needle in node.value
    if isinstance(node, ast.JoinedStr):
        return any(
            isinstance(v, ast.Constant) and isinstance(v.value, str) and needle in v.value
            for v in node.values
        )
    return False


def _is_post_like_method(attr_name: str) -> bool:
    """True if ``attr_name`` is any plausible HTTP-POST method name.

    Matches ``post`` (httpx/requests/aiohttp public method),
    ``_post`` (infrahub_sdk's private helper), and anything else
    ending in ``post`` (``do_post``, ``async_post``, etc.).
    """
    return attr_name.endswith("post")


def has_post_to_artifact_generate(
    tree: ast.Module | None, py_raw: str = ""
) -> bool:
    """True if the source POSTs to ``/api/artifact/generate``.

    Two detection strategies:

    1. **Direct AST match** — any call to a method whose name ends in
       ``post`` (``post``, ``_post``, etc.) where the URL is a string
       literal (or f-string) containing the path. Catches the public
       HTTP-client ``.post(url)`` pattern and the SDK's private
       ``client._post(url=..., payload=...)`` pattern alike.

    2. **Fallback text+call match** — if (1) doesn't fire, accept
       the case where the source contains both *some* post-like call
       AND the path as a string anywhere in the file. Covers
       realistic LLM output like
       ``endpoint = f"...{def_id}..."; await client._post(endpoint)``.
    """
    if tree is None:
        return False
    has_any_post = False
    for call in _iter_calls(tree):
        func = call.func
        if not (isinstance(func, ast.Attribute) and _is_post_like_method(func.attr)):
            continue
        has_any_post = True
        candidates: list[ast.AST] = list(call.args[:1])
        for kw in call.keywords:
            if kw.arg in ("url", "path", "endpoint"):
                candidates.append(kw.value)
        for c in candidates:
            if _string_contains(c, _ARTIFACT_GENERATE_PATH):
                return True
    if has_any_post and py_raw and _ARTIFACT_GENERATE_PATH in py_raw:
        return True
    return False


def has_loop_construct(tree: ast.Module | None) -> bool:
    """True if ``ast.While`` or ``ast.For`` (sync or async) is in tree."""
    if tree is None:
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.While, ast.For, ast.AsyncFor)):
            return True
    return False


def references_core_artifact_in_call(tree: ast.Module | None) -> bool:
    """True if any call passes ``kind="CoreArtifact"`` as a keyword arg."""
    if tree is None:
        return False
    for call in _iter_calls(tree):
        for kw in call.keywords:
            if kw.arg == "kind" and isinstance(kw.value, ast.Constant):
                if kw.value.value == "CoreArtifact":
                    return True
    return False


_ARTIFACT_READY_STATUS = "Ready"


def _attribute_chain(node: ast.AST) -> list[str]:
    """Attribute names of ``a.b.c`` as ``["b", "c"]``, outermost last.

    Returns ``[]`` for anything that is not an attribute access.
    """
    names: list[str] = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    return list(reversed(names))


def _mentions_attribute(node: ast.AST, attr: str) -> bool:
    """True if ``attr`` appears anywhere in an attribute chain under ``node``."""
    return any(
        attr in _attribute_chain(sub)
        for sub in ast.walk(node)
        if isinstance(sub, ast.Attribute)
    )


def _is_ready_status_value(node: ast.AST) -> bool:
    """True for the literal ``"Ready"`` or an ``ArtifactStatus.READY`` chain.

    Deliberately narrow: ``"Error"`` and ``"Pending"`` are the other members of
    Infrahub's ``ArtifactStatus`` enum, and comparing against either is error
    handling, not a readiness gate.
    """
    if isinstance(node, ast.Constant) and node.value == _ARTIFACT_READY_STATUS:
        return True
    return any(name.upper() == "READY" for name in _attribute_chain(node))


def _call_name(node: ast.AST) -> str:
    """The bare callable name of a ``Call``: ``len``, ``filter``, ``filters``."""
    if not isinstance(node, ast.Call):
        return ""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _unwrap(node: ast.AST) -> ast.AST:
    """Strip ``await`` and redundant parentheses/starred forms."""
    while isinstance(node, (ast.Await, ast.Starred)):
        node = node.value
    return node


class _Bindings:
    """What the names visible at a gate were bound to, scoped to its function.

    ``_assignment_sources`` used to be one flat module-wide map, which made a
    rebinding of ``artifacts`` in an unrelated function reach this one. Names
    are resolved here against the enclosing function first, then module level,
    and never against a sibling function.
    """

    def __init__(self, tree: ast.Module) -> None:
        self._scopes: dict[ast.AST, dict[str, list[ast.AST]]] = {}
        self._parent: dict[ast.AST, ast.AST] = {}
        self._functions: dict[str, list[ast.AST]] = {}
        self._owner: dict[int, ast.AST] = {}
        self._build(tree, tree)

    def _build(self, node: ast.AST, scope: ast.AST) -> None:
        self._scopes.setdefault(scope, {})
        for child in ast.iter_child_nodes(node):
            self._parent[child] = node
            self._owner[id(child)] = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._functions.setdefault(child.name, []).append(child)
                self._build(child, child)
                continue
            self._record(child, scope)
            self._build(child, scope)

    def _record(self, node: ast.AST, scope: ast.AST) -> None:
        targets: list[ast.AST] = []
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        elif isinstance(node, ast.NamedExpr):
            targets, value = [node.target], node.value
        if value is None:
            return
        for target in targets:
            if isinstance(target, ast.Name):
                self._scopes[scope].setdefault(target.id, []).append(value)

    def scope_of(self, node: ast.AST) -> ast.AST | None:
        return self._owner.get(id(node))

    def resolve(self, name: str, scope: ast.AST | None) -> list[ast.AST]:
        """Expressions bound to ``name``, enclosing function first."""
        found: list[ast.AST] = []
        seen: set[int] = set()
        current = scope
        while current is not None:
            for expr in self._scopes.get(current, {}).get(name, []):
                if id(expr) not in seen:
                    seen.add(id(expr))
                    found.append(expr)
            current = self._parent.get(current)
        return found

    def returns_of(self, name: str) -> list[ast.AST]:
        """Every value a function of this name returns."""
        out: list[ast.AST] = []
        for func in self._functions.get(name, []):
            for node in ast.walk(func):
                if isinstance(node, ast.Return) and node.value is not None:
                    out.append(node.value)
        return out


def _predicate_gates_on_ready_status(expr: ast.AST) -> bool:
    """True if ``expr`` compares an artifact's ``status`` against ``"Ready"``."""
    for sub in ast.walk(expr):
        if not isinstance(sub, ast.Compare):
            continue
        operands = [sub.left, *sub.comparators]
        if not any(_mentions_attribute(o, "status") for o in operands):
            continue
        for operand in operands:
            if any(_is_ready_status_value(inner) for inner in ast.walk(operand)):
                return True
    return False


def _is_readiness_test(expr: ast.AST) -> bool:
    """A leaf predicate that distinguishes a ready artifact from a bare node.

    Used for the places that genuinely filter: a comprehension's ``if``, a
    lambda body, a predicate function's return value.
    """
    return _predicate_gates_on_ready_status(expr) or _mentions_attribute(
        expr, "storage_id"
    )


def _selects_absent_storage(node: ast.AST) -> bool:
    """True for a filter value that selects artifacts with *no* stored body.

    ``None``, ``""`` and an empty container all mean "no storage id", and
    ``True`` is how an ``isnull``-flavoured key spells the same thing.
    """
    if isinstance(node, ast.Constant):
        return node.value is True or not node.value
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return not node.elts or all(_selects_absent_storage(e) for e in node.elts)
    return False


def _call_has_readiness_filter(call: ast.Call) -> bool:
    """True if this call pushes readiness into the query as a filter keyword.

    Covers ``status__value="Ready"``, ``status__values=["Ready"]`` and
    ``storage_id__isnull=False``. The value matters as much as the key, on
    every spelling: ``storage_id__isnull=True`` and ``storage_id__value=None``
    both select exactly the artifacts that have no body yet, so each is the
    inverse of a readiness gate rather than one.
    """
    for kw in call.keywords:
        if kw.arg is None:
            continue
        if kw.arg.startswith("storage_id"):
            if "isnull" in kw.arg or "is_null" in kw.arg:
                if isinstance(kw.value, ast.Constant) and kw.value.value is False:
                    return True
                continue
            if _selects_absent_storage(kw.value):
                continue
            return True
        if kw.arg.startswith("status"):
            if any(_is_ready_status_value(v) for v in ast.walk(kw.value)):
                return True
    return False


def _query_filters_on_readiness(tree: ast.Module) -> bool:
    """True if any call in the module filters the query on readiness."""
    return any(_call_has_readiness_filter(call) for call in _iter_calls(tree))


_COLLECTION_WRAPPERS = ("list", "tuple", "set", "sorted", "reversed")


def _is_readiness_callable(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int
) -> bool:
    """True if ``node`` is a callable whose result is a readiness test.

    A lambda written inline, a lambda bound to a name, or a ``def`` whose
    returns test readiness. This is what makes ``filter(is_ready, artifacts)``
    count while a lambda that is merely defined does not.
    """
    node = _unwrap(node)
    if isinstance(node, ast.Lambda):
        return _is_readiness_test(node.body)
    if depth <= 0:
        return False
    if isinstance(node, ast.Name):
        if any(
            _is_readiness_callable(src, binds, scope, depth - 1)
            for src in binds.resolve(node.id, scope)
        ):
            return True
        return any(_is_readiness_test(r) for r in binds.returns_of(node.id))
    return False


def _resolved_readiness_test(
    expr: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int
) -> bool:
    """``_is_readiness_test``, plus a predicate invoked by name.

    ``[a for a in artifacts if is_ready(a)]`` narrows on readiness just as
    much as the inline comparison does; the test simply lives behind a call.
    """
    if _is_readiness_test(expr):
        return True
    node = _unwrap(expr)
    if isinstance(node, ast.BoolOp):
        return any(
            _resolved_readiness_test(v, binds, scope, depth) for v in node.values
        )
    if isinstance(node, ast.UnaryOp):
        return _resolved_readiness_test(node.operand, binds, scope, depth)
    if isinstance(node, ast.Call) and depth > 0:
        if isinstance(node.func, ast.Name) and _is_readiness_callable(
            node.func, binds, scope, depth
        ):
            return True
        name = _call_name(node)
        if name and any(_is_readiness_test(r) for r in binds.returns_of(name)):
            return True
    return False


def _narrows_on_readiness(
    comp: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int
) -> bool:
    """True if a comprehension's ``if`` clauses filter on readiness.

    Only the generators' ``ifs`` count, never the element: a comprehension
    that *projects* ``storage_id`` into a dict is not narrowed by it.
    """
    return any(
        _resolved_readiness_test(test, binds, scope, depth)
        for gen in comp.generators
        for test in gen.ifs
    )


def _is_narrowed_collection(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 3
) -> bool:
    """True if ``node`` is a collection already narrowed to ready artifacts.

    This is the question the acceptance count actually depends on. A
    comprehension that *projects* ``storage_id`` into a dict is not narrowed
    by it, so only a generator's ``if`` clauses count, never its element.
    """
    node = _unwrap(node)
    if depth <= 0:
        return False
    if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        return _narrows_on_readiness(node, binds, scope, depth)
    if isinstance(node, ast.Name):
        return any(
            _is_narrowed_collection(src, binds, scope, depth - 1)
            for src in binds.resolve(node.id, scope)
        )
    if isinstance(node, ast.Call):
        if _call_has_readiness_filter(node):
            return True
        name = _call_name(node)
        if name == "filter" and node.args:
            return _is_readiness_callable(node.args[0], binds, scope, depth)
        if name in _COLLECTION_WRAPPERS and node.args:
            return _is_narrowed_collection(node.args[0], binds, scope, depth - 1)
        if name:
            # A helper such as `_downloadable(found)` narrows inside its body.
            return any(
                _is_narrowed_collection(r, binds, scope, depth - 1)
                for r in binds.returns_of(name)
            )
    return False


def _is_readiness_boolean(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 3
) -> bool:
    """True if the *truth value* of ``node`` encodes "the artifacts are ready".

    ``all(a.status.value == "Ready" for a in artifacts)`` qualifies, whether
    written inline or hoisted into a name. A lambda does not: its truth value
    is that a function object exists, which is true however the wait is gated.
    A list's truth value says it is non-empty, not that it was narrowed.
    """
    node = _unwrap(node)
    if depth <= 0:
        return False
    if isinstance(node, ast.Compare):
        return _is_readiness_test(node)
    if isinstance(node, ast.BoolOp):
        return any(
            _is_readiness_boolean(v, binds, scope, depth) for v in node.values
        )
    if isinstance(node, ast.UnaryOp):
        return _is_readiness_boolean(node.operand, binds, scope, depth)
    if isinstance(node, ast.Name):
        return any(
            _is_readiness_boolean(src, binds, scope, depth - 1)
            for src in binds.resolve(node.id, scope)
        )
    if isinstance(node, ast.Call):
        name = _call_name(node)
        if name in ("all", "any") and node.args:
            arg = _unwrap(node.args[0])
            if isinstance(arg, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
                if _resolved_readiness_test(arg.elt, binds, scope, depth):
                    return True
                return _narrows_on_readiness(arg, binds, scope, depth)
            if _is_narrowed_collection(arg, binds, scope, depth):
                return True
        if name in ("all", "any", "map") and len(node.args) >= 1:
            return _is_readiness_callable(node.args[0], binds, scope, depth)
    return False


def _gate_requires_readiness(
    test: ast.AST, binds: _Bindings, scope: ast.AST | None
) -> bool:
    """True if this loop-ending condition cannot be met by bare nodes.

    Two shapes qualify, and nothing else does. Either the condition's truth
    value encodes readiness, or it sizes a collection that was already
    narrowed to ready artifacts.
    """
    if _is_readiness_boolean(test, binds, scope):
        return True
    for sub in ast.walk(test):
        if isinstance(sub, ast.Compare):
            for operand in [sub.left, *sub.comparators]:
                operand = _unwrap(operand)
                if _call_name(operand) == "len" and operand.args:
                    if _is_narrowed_collection(operand.args[0], binds, scope):
                        return True
                elif _is_narrowed_collection(operand, binds, scope):
                    return True
    return False


def _gate_tests(tree: ast.Module) -> list[ast.AST]:
    """Every expression evaluated as a condition, not merely present.

    Assignments, f-strings, and bare call arguments are excluded on purpose:
    setting ``artifact.status.value``, logging the word "Ready", or computing
    an unused comparison is not a gate, and a check that accepted any of them
    would grade vocabulary.
    """
    found: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            found.append(node.test)
        elif isinstance(node, ast.comprehension):
            found.extend(node.ifs)
    return found


# ---------------------------------------------------------------------------
# Union-fragments checks
# ---------------------------------------------------------------------------

# Known union-typed relationships in Infrahub base schema. The
# grader is intentionally narrow — extend this dict when new
# unions enter the eval corpus.
_KNOWN_UNION_RELATIONSHIPS = {
    "location": ("name", "shortname"),  # rel name -> divergent fields
}


def check_query_uses_inline_fragments_for_location(
    gql_text: str = "", **_: Any
) -> tuple[bool, str]:
    """If the query touches ``location``, it must contain at least one
    ``... on Location<...>`` inline fragment.
    """
    if not gql_text:
        return False, "No GraphQL output to inspect"
    block = block_for_relationship(gql_text, "location")
    if block is None:
        return False, "Query does not touch 'location' relationship"
    fragments = find_inline_fragments(block)
    if any(f.startswith("Location") for f in fragments):
        return True, f"Uses inline fragments: {fragments}"
    return False, "location { ... } contains no ... on Location<Type> fragment"


def check_query_no_direct_field_on_union_location(
    gql_text: str = "", **_: Any
) -> tuple[bool, str]:
    """The query must not select ``name``/``shortname`` directly on
    the ``location`` union (the bug 1 pattern).
    """
    if not gql_text:
        return False, "No GraphQL output to inspect"
    bad: list[str] = []
    for field in _KNOWN_UNION_RELATIONSHIPS["location"]:
        if field_appears_directly_under_union(gql_text, "location", field):
            bad.append(field)
    if bad:
        return False, f"Direct field(s) on union location.node: {', '.join(bad)}"
    return True, "No direct field selections on union location.node"


# ---------------------------------------------------------------------------
# Artifact regen polling checks
# ---------------------------------------------------------------------------


def check_posts_artifact_generate_endpoint(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """Source must contain a POST whose URL mentions /api/artifact/generate."""
    if tree is None:
        return False, "No Python source to inspect"
    if has_post_to_artifact_generate(tree, py_raw):
        return True, "POST to /api/artifact/generate found"
    return False, "No POST to /api/artifact/generate found"


def check_has_polling_loop(
    tree: ast.Module | None = None, **_: Any
) -> tuple[bool, str]:
    """Source must contain at least one ``while``/``for``/``async for`` loop."""
    if tree is None:
        return False, "No Python source to inspect"
    if has_loop_construct(tree):
        return True, "Loop construct found"
    return False, "No loop construct found — fire-and-forget pattern"


def check_polls_coreartifact_after_post(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """Source must reference ``kind="CoreArtifact"`` in a call (a read)."""
    if tree is None:
        return False, "No Python source to inspect"
    if not has_post_to_artifact_generate(tree, py_raw):
        return False, "No POST to /api/artifact/generate; nothing to poll"
    if references_core_artifact_in_call(tree):
        return True, "CoreArtifact read found after POST"
    return False, "No call references kind='CoreArtifact'"


def check_artifact_poll_requires_body_ready(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """The poll must accept only artifacts whose body is retrievable.

    Infrahub creates the ``CoreArtifact`` node with ``status: "Pending"`` and
    no ``storage_id``, then fills both in once the transform has rendered, so a
    poll that counts nodes converges while a content fetch still 404s. The
    acceptance decision has to gate on a readiness signal — ``status`` equal to
    ``"Ready"``, or a present ``storage_id`` — either pushed into the
    ``CoreArtifact`` query or applied to the fetched artifacts before counting.
    """
    if tree is None:
        return False, "No Python source to inspect"
    if not has_post_to_artifact_generate(tree, py_raw):
        return False, "No POST to /api/artifact/generate; nothing to poll"
    if _query_filters_on_readiness(tree):
        return True, "CoreArtifact query filters on artifact readiness"
    binds = _Bindings(tree)
    for test in _gate_tests(tree):
        if _gate_requires_readiness(test, binds, binds.scope_of(test)):
            return True, "Acceptance gate requires ready artifacts, not bare nodes"
    return False, (
        "Acceptance predicate counts CoreArtifact nodes without requiring a "
        "retrievable body — no status == 'Ready' or storage_id gate"
    )


# ---------------------------------------------------------------------------
# Pre-merge GraphQL dry-run checks (deployment-gql-dry-run common rule)
# ---------------------------------------------------------------------------

# The plan must dry-run the changed query by *executing* it against a live
# schema, not rely on static `schema check` alone. Which command depends on
# what owns the query: `render` for a jinja2_transforms entry, `transform`
# for a python_transforms entry, or the check / generator itself. All three
# take their target as a positional argument. There is no `run` subcommand,
# and matching one here rewarded exactly the invented form
# skills/infrahub-common/rules/deployment-gql-dry-run.md exists to remove.
# A generic verb where the positional target belongs is an invented
# subcommand, not a name, so it does not count as a live dry-run. The verb
# has to be the *whole* token: `\b` ends at a hyphen, so it rejected
# kebab-case names whose first segment is a verb (`create-dc`, the fixture
# name a model may well hyphenate) and failed a correct answer.
_INVENTED_SUBCOMMAND = (
    r"(?!(?:run|list|get|create|delete|load|dump|check|validate|execute|"
    r"show|new|add|export|import)(?![\w-]))"
)
_DRY_RUN_CMD_PATTERNS = [
    re.compile(
        rf"infrahubctl\s+(?:render|transform|check|generator)\s+"
        rf"{_INVENTED_SUBCOMMAND}[a-z0-9][\w.-]*",
        re.IGNORECASE,
    ),
]

# The dry-run must be framed as a pre-merge gate (before opening / merging
# the PR), which is the whole point of the rule.
_PRE_MERGE_PATTERNS = [
    re.compile(r"\bpre[-\s]?merge\b", re.IGNORECASE),
    re.compile(r"\bbefore\s+(?:you\s+)?merg\w+\b", re.IGNORECASE),
    re.compile(r"\bbefore\s+opening\b", re.IGNORECASE),
    re.compile(r"\bbefore\s+the\s+(?:pr|pull request)\b", re.IGNORECASE),
    re.compile(r"\bprior\s+to\s+merg\w+\b", re.IGNORECASE),
    re.compile(
        r"\bbefore\s+(?:you\s+)?(?:open|rais\w+|submit\w*)\b[^.\n]{0,40}"
        r"\b(?:pr|pull request|proposed change|merge)\b",
        re.IGNORECASE,
    ),
]


def check_dry_run_executes_query(md_text: str = "", **_: Any) -> tuple[bool, str]:
    """Plan must dry-run the query live, not rely on static ``schema check``.

    Live means executing the query: ``infrahubctl render <name>`` or
    ``transform <name>`` for the transform that owns it, or ``check <name>``
    / ``generator <name>`` for a check or generator. Each takes its target
    as a positional argument.
    """
    if not md_text:
        return False, "No plan text to inspect"
    for pat in _DRY_RUN_CMD_PATTERNS:
        if pat.search(md_text):
            return True, f"Dry-runs the query live (matched {pat.pattern!r})"
    return False, (
        "No live dry-run command (infrahubctl render/transform/check/"
        "generator <name>) — static schema check alone misses GQL mismatches"
    )


def check_dry_run_before_merge(md_text: str = "", **_: Any) -> tuple[bool, str]:
    """Plan must frame the dry-run as a pre-merge / pre-PR step."""
    if not md_text:
        return False, "No plan text to inspect"
    for pat in _PRE_MERGE_PATTERNS:
        if pat.search(md_text):
            return True, f"Frames dry-run as pre-merge (matched {pat.pattern!r})"
    return False, "Does not frame the dry-run as a pre-merge / pre-PR gate"


# ---------------------------------------------------------------------------
# watch.files checks (artifacts-watch-dependencies)
# ---------------------------------------------------------------------------
#
# Fixture-coupled, like the union-fragment checks above: the eval task hands
# the model a repo whose transforms/ holds device_config.py (importing the
# sibling .device_config_query and my_package.formatting from src/) and the
# self-contained interface_names.py, plus one Jinja2 template whose includes
# are all literal and one that resolves its partial through a variable.

_WATCH_SECTIONS = ("python_transforms", "jinja2_transforms", "generator_definitions")


def _entries(yml_doc: dict, section: str) -> list[dict]:
    """Return the mapping entries of a manifest section."""
    items = yml_doc.get(section) or []
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _entry_named(yml_doc: dict, section: str, name: str) -> dict | None:
    for entry in _entries(yml_doc, section):
        if entry.get("name") == name:
            return entry
    return None


def canonical_watch_path(path: str) -> str:
    """Normalize a watch entry the way Infrahub's canonicalizer does."""
    normalized = str(path).replace("\\", "/")
    while True:
        previous = normalized
        normalized = normalized.lstrip("/").removeprefix("./").rstrip("/")
        if normalized == previous:
            return normalized


def watch_files(entry: dict) -> list[str] | None:
    """Return an entry's canonicalized ``watch.files``.

    ``None`` means the entry carries no ``watch`` key at all, which is the
    case the rule treats as "regenerates on every commit". A ``watch`` in
    any shape other than a mapping with a ``files`` list — the bare-list
    form Infrahub rejects at import — also returns ``None``, and is caught
    separately by ``check_watch_uses_object_form``.
    """
    if "watch" not in entry:
        return None
    watch = entry["watch"]
    if not isinstance(watch, dict):
        return None
    files = watch.get("files")
    if not isinstance(files, list):
        return None
    return [canonical_watch_path(f) for f in files if isinstance(f, str)]


def declared_watch_paths(entry: dict) -> list[str]:
    """Every path the entry names under ``watch``, whatever shape it used.

    ``watch_files`` deliberately returns ``None`` for a shape Infrahub
    rejects at import. A check asking "does this answer name something that
    never belongs in watch?" must still see those paths, or the bare-list
    form launders the violation past it.
    """
    watch = entry.get("watch")
    if isinstance(watch, dict):
        watch = watch.get("files")
    if not isinstance(watch, list):
        return []
    return [canonical_watch_path(f) for f in watch if isinstance(f, str)]


def _covers(files: list[str], target: str) -> bool:
    """True if ``target`` is named outright or sits under a declared directory."""
    target = canonical_watch_path(target)
    return any(target == f or target.startswith(f"{f}/") for f in files)


def check_watch_present_on_python_transforms(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """Every python_transforms entry must carry a watch key.

    Without one — or with a bare ``watch:`` that parses to null — the
    fingerprint folds in the commit id and the artifacts re-render on
    every commit.
    """
    entries = _entries(yml_doc or {}, "python_transforms")
    if not entries:
        return False, "No python_transforms entries found to inspect"
    # ``watch:`` with nothing under it parses to null, which
    # ``fold_commit_id`` cannot tell apart from the key being absent. It
    # reads as a declaration without being one, so it fails like a
    # missing key rather than passing on the key's mere presence.
    missing = [
        e.get("name", "<unnamed>")
        for e in entries
        if e.get("watch") is None
    ]
    if missing:
        return False, f"python_transforms entries with no watch key: {', '.join(missing)}"
    return True, f"All {len(entries)} python_transforms entries declare watch"


def check_watch_uses_object_form(yml_doc: dict | None = None, **_: Any) -> tuple[bool, str]:
    """Every watch must be ``{files: [...]}``; the bare-list form fails import."""
    doc = yml_doc or {}
    for section in _WATCH_SECTIONS:
        for entry in _entries(doc, section):
            if "watch" not in entry:
                continue
            name = entry.get("name", "<unnamed>")
            watch = entry["watch"]
            if not isinstance(watch, dict):
                return False, (
                    f"{section}/{name}: watch is {type(watch).__name__}, not an object — "
                    "the bare-list form is rejected when the repository is imported"
                )
            unknown = set(watch) - {"files"}
            if unknown:
                return False, f"{section}/{name}: unknown key(s) under watch: {sorted(unknown)}"
            if not isinstance(watch.get("files"), list):
                return False, f"{section}/{name}: watch.files is not a list"
    return True, "Every watch block uses the object form with a files list"


def check_watch_declares_sibling_import(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """device_config imports .device_config_query, so it must be declared.

    Sharing a directory is not a dependency relationship: imports are never
    followed, and the directory listing that used to cover siblings was
    withdrawn in 1.11 (opsmill/infrahub#9644).
    """
    entry = _entry_named(yml_doc or {}, "python_transforms", "device_config")
    if entry is None:
        return False, "No python_transforms entry named device_config"
    files = watch_files(entry)
    if files is None:
        return False, "device_config declares no usable watch.files"
    if _covers(files, "transforms/device_config_query.py"):
        return True, "device_config declares its sibling query model"
    return False, (
        "device_config does not declare the sibling module it imports "
        f"(transforms/device_config_query.py); watch.files = {files}"
    )


def check_watch_declares_outside_package_import(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """device_config imports my_package.formatting, which lives under src/."""
    entry = _entry_named(yml_doc or {}, "python_transforms", "device_config")
    if entry is None:
        return False, "No python_transforms entry named device_config"
    files = watch_files(entry)
    if files is None:
        return False, "device_config declares no usable watch.files"
    if _covers(files, "src/my_package/formatting.py"):
        return True, "device_config declares the shared src/ package it imports"
    return False, (
        "device_config does not declare src/my_package/formatting.py (or the "
        f"package holding it); watch.files = {files}"
    )


def check_watch_avoids_entry_directory(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """No entry may watch the directory its own file_path sits in.

    Naming that directory re-creates the closure 1.10 built automatically and
    1.11 withdrew: every unrelated edit beside the entry point re-renders the
    artifacts. It also passes the declares-* checks for free, because a
    directory covers whatever sits under it — which is exactly why the answer
    has to be graded on it separately.
    """
    for entry in _entries(yml_doc or {}, "python_transforms"):
        files = watch_files(entry)
        if not files:
            continue
        file_path = canonical_watch_path(str(entry.get("file_path", "")))
        if "/" not in file_path:
            continue
        own_dir = file_path.rsplit("/", 1)[0]
        if own_dir in files:
            return False, (
                f"{entry.get('name', '<unnamed>')}: watch.files names its own directory "
                f"({own_dir}/), so every unrelated edit beside the entry point re-renders "
                "the artifacts; name the modules it actually imports"
            )
    return True, "No entry watches the directory holding its own file_path"


def check_watch_empty_for_self_contained(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """interface_names has no first-party import, so it declares an empty list.

    ``files: []`` is the assertion that there is nothing to declare; it is
    what stops the commit id being folded into the fingerprint.
    """
    entry = _entry_named(yml_doc or {}, "python_transforms", "interface_names")
    if entry is None:
        return False, "No python_transforms entry named interface_names"
    files = watch_files(entry)
    if files is None:
        return False, "interface_names declares no usable watch.files (expected [])"
    if files == []:
        return True, "interface_names declares an explicit empty watch.files"
    return False, (
        "interface_names imports nothing first-party, so watch.files should be "
        f"empty; got {files}"
    )


def check_watch_omitted_for_static_jinja2(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """A Jinja2 transform whose includes are all literal needs no watch.

    Its closure is built by parsing the template and following every
    reference, so it is trusted on its own.
    """
    entry = _entry_named(yml_doc or {}, "jinja2_transforms", "arista_startup_config")
    if entry is None:
        return False, "No jinja2_transforms entry named arista_startup_config"
    files = watch_files(entry)
    if "watch" not in entry or files == []:
        return True, "arista_startup_config carries no superfluous watch entries"
    return False, (
        "arista_startup_config includes only literal templates, so its closure is "
        f"already complete; the watch entries are noise: {files}"
    )


def check_watch_declares_dynamic_jinja2_partials(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """A template that resolves its partial through a variable needs watch.

    The parser cannot follow ``{% include partial_name %}``, so the closure
    is incomplete until the candidate partials are declared.
    """
    entry = _entry_named(yml_doc or {}, "jinja2_transforms", "cisco_startup_config")
    if entry is None:
        return False, "No jinja2_transforms entry named cisco_startup_config"
    files = watch_files(entry)
    if files is None:
        return False, "cisco_startup_config declares no usable watch.files"
    if _covers(files, "templates/partials/header.j2"):
        return True, "cisco_startup_config declares the partials its dynamic include can reach"
    return False, (
        "cisco_startup_config resolves its partial through a variable but does not "
        f"declare templates/partials/; watch.files = {files}"
    )


# Kept in step with the copies in graders/managing-generators/lib.py and
# graders/auditing-repo/lib.py.
_INSTALLED_PACKAGES = ("infrahub_sdk", "site-packages", "pydantic", "httpx", "netutils")


def names_installed_package(path: str) -> bool:
    """True if a watch path points at an installed package, not a repo file.

    A package is the path's first segment (``pydantic``, ``pydantic/main.py``,
    ``infrahub_sdk.py``, ``infrahub_sdk.node``) or anything under
    ``site-packages``. A first-party
    path that merely contains a package name does not count.
    """
    segments = [s for s in canonical_watch_path(path).lower().split("/") if s]
    if not segments:
        return False
    if "site-packages" in segments:
        return True
    # First dotted part, so `infrahub_sdk.node`, `infrahub_sdk.py` and a
    # sentence-final `pydantic.` all name the package.
    return segments[0].strip(".").split(".")[0] in _INSTALLED_PACKAGES


def check_watch_no_third_party(
    yml_doc: dict | None = None, **_: Any
) -> tuple[bool, str]:
    """Installed packages are not tracked repo files and never belong in watch.

    Both rules teach this — ``artifacts-watch-dependencies.md`` calls them
    "installed dependencies, not tracked" — and the generators task already
    grades it. Without the mirror here, a manifest declaring
    ``infrahub_sdk`` alongside a real path scores a clean sheet.

    Matched on whole path segments, so ``src/httpx_helpers.py`` is a
    repository file, not ``httpx``. Packages missing from the list pass;
    that is a known limit of matching on a list.
    """
    doc = yml_doc or {}
    for section in _WATCH_SECTIONS:
        for entry in _entries(doc, section):
            for path in declared_watch_paths(entry):
                if names_installed_package(path):
                    return False, (
                        f"{section}/{entry.get('name', '<unnamed>')}: watch names an "
                        f"installed dependency ({path}), which is not a tracked "
                        "repository file"
                    )
    return True, "No watch entry names an installed dependency"


# ---------------------------------------------------------------------------
# CHECKS registry
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Artifact content types
#
# `serialize_artifact_content` special-cases a dict ONLY for
# application/json and application/yaml; every other content type passes the
# payload through `str()`. So a dict returned for image/svg+xml is stored as
# a Python repr, silently. Verified against Infrahub 1.11.0.
# ---------------------------------------------------------------------------

# Calls whose result is a string regardless of the receiver. The second
# group is the idiomatic SVG-building routes: xml.etree, a jinja2 Template
# used inside a Python transform, textwrap, io.StringIO. A locally defined
# function of the same name wins over this list, so a helper named `render`
# is still classified by what it returns.
_STRING_CALLS = frozenset(
    {
        "join", "format", "strip", "lstrip", "rstrip", "replace", "upper", "lower",
        "dumps", "render", "dedent", "getvalue", "tostring",
    }
)


def _find_transform_def(
    tree: ast.Module | None,
) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """Return the `transform` method definition, if the source has one."""
    if tree is None:
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == "transform":
            return node
    return None


def _transform_returns(tree: ast.Module | None) -> list[ast.expr]:
    """Return every returned expression inside a `transform` method.

    Nested function definitions inside `transform` are skipped: their
    returns describe the helper, not the transform's own payload.
    """
    func = _find_transform_def(tree)
    if func is None:
        return []
    returns: list[ast.expr] = []
    nested = {
        n
        for child in func.body
        for n in ast.walk(child)
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
    }
    nested_returns = {
        r for n in nested for r in ast.walk(n) if isinstance(r, ast.Return)
    }
    for inner in ast.walk(func):
        if (
            isinstance(inner, ast.Return)
            and inner.value is not None
            and inner not in nested_returns
        ):
            returns.append(inner.value)
    return returns


def _local_assignments(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
) -> dict[str, list[ast.expr]]:
    """Map each local name to every expression assigned to it.

    Parameters annotated `dict` are seeded as dicts, so `return data` and
    `str(data)` are classified from the signature the eval prompt hands
    the model. A parameter that is reassigned in the body loses the seed:
    the assignments describe it better than the annotation does.
    """
    assigned: dict[str, list[ast.expr]] = {}
    for node in ast.walk(func):
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
            targets, value = [node.target], node.value
        if value is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                assigned.setdefault(target.id, []).append(value)
    args = func.args
    for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs]:
        annotation = arg.annotation
        is_dict = (isinstance(annotation, ast.Name) and annotation.id == "dict") or (
            isinstance(annotation, ast.Subscript)
            and isinstance(annotation.value, ast.Name)
            and annotation.value.id == "dict"
        )
        if is_dict and arg.arg not in assigned:
            assigned[arg.arg] = [ast.Dict(keys=[], values=[])]
    return assigned


def _module_functions(tree: ast.Module | None) -> dict[str, ast.expr]:
    """Every function defined in the file, by name.

    `return geom(data)` where `geom` builds the dict is the same defect as
    returning the dict literal; without resolving the call it classifies as
    "unknown" and slips through.
    """
    if tree is None:
        return {}
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _classify_function(
    func: ast.FunctionDef | ast.AsyncFunctionDef,
    functions: dict[str, ast.expr],
    depth: int,
) -> str:
    """Classify what a function returns, from its own return statements."""
    kinds = set()
    local = _local_assignments(func)
    for node in ast.walk(func):
        if isinstance(node, ast.Return) and node.value is not None:
            kinds.add(_classify_expr(node.value, local, depth + 1, functions))
    if not kinds:
        return "unknown"
    if "dict" in kinds:
        return "dict"
    return "str" if kinds == {"str"} else "unknown"


def _classify_string_call(call: ast.Call, name: str) -> str:
    """Classify a call from the `_STRING_CALLS` allowlist.

    `ElementTree.tostring` is the one member that does not always hand
    back a string: without `encoding="unicode"` it returns bytes, and a
    bytes payload reaches the artifact body as `b'<svg ...'` -- the same
    repr defect as a dict. So it only counts with that argument.
    """
    if name != "tostring":
        return "str"
    for keyword in call.keywords:
        if (
            keyword.arg == "encoding"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value == "unicode"
        ):
            return "str"
    return "unknown"


def _classify_expr(
    expr: ast.expr,
    assigned: dict[str, list[ast.expr]],
    depth: int = 0,
    functions: dict[str, ast.expr] | None = None,
) -> str:
    """Classify an expression as ``"dict"``, ``"str"`` or ``"unknown"``.

    Names are resolved back to their local assignments, so a dict built
    into a variable and then returned is still classified as a dict, and
    calls to functions defined in the same file are resolved to what those
    functions return.
    """
    functions = functions or {}
    if depth > 6:
        return "unknown"
    if isinstance(expr, (ast.Dict, ast.DictComp)):
        return "dict"
    if isinstance(expr, ast.Constant):
        return "str" if isinstance(expr.value, str) else "unknown"
    if isinstance(expr, ast.JoinedStr):
        return "str"
    if isinstance(expr, ast.Call):
        func = expr.func
        if isinstance(func, ast.Name):
            if func.id == "dict":
                return "dict"
            # `str(x)` is classified by its argument. `str(a_dict)` is the
            # defect verbatim -- it is how the Python repr reaches the
            # artifact body -- not a compliant string return.
            if func.id in ("str", "format"):
                if expr.args:
                    inner = _classify_expr(expr.args[0], assigned, depth + 1, functions)
                    if inner == "dict":
                        return "dict"
                return "str"
            target = functions.get(func.id)
            if target is not None:
                return _classify_function(target, functions, depth)
            if func.id in _STRING_CALLS:
                return _classify_string_call(expr, func.id)
        if isinstance(func, ast.Attribute):
            # `.copy()` / `deepcopy()` hand back what they were given.
            if func.attr in ("copy", "deepcopy"):
                return _classify_expr(func.value, assigned, depth + 1, functions)
            # A function defined in this file outranks the allowlist.
            if func.attr not in functions and func.attr in _STRING_CALLS:
                return _classify_string_call(expr, func.attr)
            target = functions.get(func.attr)
            if target is not None:
                return _classify_function(target, functions, depth)
        return "unknown"
    if isinstance(expr, ast.BinOp):
        left = _classify_expr(expr.left, assigned, depth + 1, functions)
        right = _classify_expr(expr.right, assigned, depth + 1, functions)
        if "dict" in (left, right):
            return "dict"
        return "str" if "str" in (left, right) else "unknown"
    if isinstance(expr, ast.Name):
        kinds = {
            _classify_expr(value, assigned, depth + 1, functions)
            for value in assigned.get(expr.id, [])
        }
        if "dict" in kinds:
            return "dict"
        if kinds == {"str"}:
            return "str"
        return "unknown"
    if isinstance(expr, ast.IfExp):
        kinds = {
            _classify_expr(expr.body, assigned, depth + 1, functions),
            _classify_expr(expr.orelse, assigned, depth + 1, functions),
        }
        if "dict" in kinds:
            return "dict"
        return "str" if kinds == {"str"} else "unknown"
    return "unknown"


def _docstring_nodes(tree: ast.Module) -> set[int]:
    """ids of the Constant nodes that are docstrings, not values."""
    out: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ) or not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            out.add(id(first.value))
    return out


def _named_constants(tree: ast.Module) -> dict[str, list[ast.expr]]:
    """Module-level and class-level assignments, by name.

    Covers both `TEMPLATE = "<svg ..."` used as a bare name and the same
    thing on a class, reached as `self.TEMPLATE`.
    """
    constants: dict[str, list[ast.expr]] = {}
    scopes: list[ast.Module | ast.ClassDef] = [tree]
    scopes += [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    for scope in scopes:
        for node in scope.body:
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                targets = [node.target]
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name):
                    constants.setdefault(target.id, []).append(node.value)
    return constants


def _reachable_nodes(tree: ast.Module | None) -> list[ast.AST]:
    """Every AST node the `transform` method can actually reach.

    Starts at the transform and follows calls to functions defined in the
    file and references to named constants, transitively. Scanning the
    whole module let markup that never reaches the output count as
    evidence: a module constant declared and never used passed the markup
    check for a transform whose body was `str({"width": 220})`.

    Reachability is resolved per scope, not per expression. Markup
    assembled across several statements of a helper still counts, which
    is how the examples in `python-transform.md` build it.
    """
    start = _find_transform_def(tree)
    if tree is None or start is None:
        return []
    functions = _module_functions(tree)
    constants = _named_constants(tree)

    out: list[ast.AST] = []
    seen: set[int] = set()
    queue: list[ast.AST] = [start]
    while queue:
        scope = queue.pop()
        if id(scope) in seen:
            continue
        seen.add(id(scope))
        for node in ast.walk(scope):
            out.append(node)
            name = None
            if isinstance(node, ast.Name):
                name = node.id
            elif isinstance(node, ast.Attribute):
                name = node.attr
            if name is None:
                continue
            target = functions.get(name)
            if target is not None:
                queue.append(target)
            queue.extend(constants.get(name, []))
    return out


def _string_literals(tree: ast.Module | None) -> list[str]:
    """String literals the `transform` method can actually reach.

    Docstrings are excluded: quoting `<svg xmlns=...>` in prose is
    evidence the markup appears in the file, not that it is built.
    """
    if tree is None:
        return []
    docstrings = _docstring_nodes(tree)
    out: list[str] = []
    for node in _reachable_nodes(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docstrings:
                out.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            out.extend(
                v.value
                for v in node.values
                if isinstance(v, ast.Constant) and isinstance(v.value, str)
            )
    return out


def check_artifact_content_type_declared(
    md_text: str = "", **_: Any
) -> tuple[bool, str]:
    """The artifact definition must declare a real content_type.

    All eight values are supported; the point of the check is that the
    non-text one is reachable and gets used when the output is a diagram.

    Only line-anchored declarations count, and every one of them is
    collected. A prose mention -- "not `content_type: text/plain`, the
    artifact IS a diagram" -- sits mid-sentence, so matching the first
    occurrence anywhere in the file failed answers that explained the
    choice before showing the registration.
    """
    declared = [
        match.group(1)
        for match in re.finditer(
            r"^[ \t]*-?[ \t]*content_type:\s*[\"']?([\w./+-]+)",
            md_text,
            re.MULTILINE,
        )
    ]
    if not declared:
        return False, "no content_type declared in the artifact definition"
    if "image/svg+xml" not in declared:
        return False, (
            f"content_type is {declared[0]!r}, expected image/svg+xml for a diagram"
        )
    return True, "content_type: image/svg+xml"


def check_svg_transform_returns_str(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """A transform for a str-serialised content type must return a string.

    Only application/json and application/yaml turn a dict into structured
    output. Returning a dict for image/svg+xml stores `str(dict)` with no
    error, so the artifact looks populated and is a Python repr.

    A dict assembled into a local variable and then returned counts as a
    dict return: the returned name is resolved back to its assignments.
    So does `str(that_dict)` — wrapping the dict is how the repr reaches
    the body, not a way out of it. Passing needs every return to resolve
    to a string expression; the annotation is not evidence.
    """
    if tree is None:
        return False, "transform file missing or has a syntax error"

    func = _find_transform_def(tree)
    if func is None:
        return False, "no `transform` method found"

    returns = _transform_returns(tree)
    if not returns:
        return False, "no return statement found in the `transform` method"

    assigned = _local_assignments(func)
    functions = _module_functions(tree)
    kinds = [_classify_expr(expr, assigned, functions=functions) for expr in returns]
    if "dict" in kinds:
        return False, (
            "the transform's return resolves to a dict -- returned as-is "
            "or wrapped in str(); image/svg+xml is serialised with str(), "
            "so either way the body is a Python repr"
        )
    # A `-> str` annotation is a claim about the return, not the return.
    # Python does not enforce it, so `-> str` on a method that returns
    # `geom(data)` is exactly the defect this check exists to catch. What
    # counts is where the returned expression actually resolves.
    if all(kind == "str" for kind in kinds):
        annotated = isinstance(func.returns, ast.Name) and func.returns.id == "str"
        suffix = " and annotated -> str" if annotated else ""
        return True, f"every return resolves to a string expression{suffix}"
    return False, (
        "cannot show the transform returns a string: the returned "
        f"expression(s) resolve to {sorted(set(kinds))}. An `-> str` "
        "annotation is not evidence, because nothing enforces it"
    )


_SVG_ROOT_RE = re.compile(r"<svg\b", re.IGNORECASE)
_SVG_NS_RE = re.compile(r"xmlns\s*=\s*[\"']?http://www\.w3\.org/2000/svg")
_SVG_NS_URL_RE = re.compile(r"^http://www\.w3\.org/2000/svg$")
_ELEMENT_FACTORIES = frozenset({"Element", "SubElement", "makeelement", "fromstring"})


def _builds_svg_element(tree: ast.Module) -> bool:
    """True when the transform builds an `svg` root through ElementTree.

    `ET.Element("svg", {"xmlns": ...})` produces the same markup as an
    `<svg` literal; neither the tag nor the namespace appears in the
    literal spelling the text scan looks for. Scoped to reachable code
    for the same reason the literal scan is.
    """
    for node in _reachable_nodes(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name not in _ELEMENT_FACTORIES or not node.args:
            continue
        first = node.args[0]
        if (
            isinstance(first, ast.Constant)
            and isinstance(first.value, str)
            and first.value.strip().lower().lstrip("<").startswith("svg")
        ):
            return True
    return False


def check_svg_markup_in_output(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """The transform must actually build SVG markup.

    Independent of the return-shape check: a transform can return a
    string of the wrong thing -- a repr, a text table, a bare label --
    and still resolve to a string return. Helpers and named constants
    count, so this scans every literal the transform reaches rather than
    only the ones in its own body.

    Both signals are required, and each can be met by a text literal or
    by an ElementTree call -- `ET.Element("svg", {"xmlns": ...})` builds
    the same document without either spelling appearing as markup.
    """
    if tree is None:
        return False, "transform file missing or has a syntax error"
    reachable = _string_literals(tree)
    literals = "\n".join(reachable)
    missing: list[str] = []
    if not _SVG_ROOT_RE.search(literals) and not _builds_svg_element(tree):
        missing.append("an `<svg` root element")
    ns_declared = _SVG_NS_RE.search(literals) or any(
        _SVG_NS_URL_RE.match(value.strip()) for value in reachable
    )
    if not ns_declared:
        missing.append("the xmlns=http://www.w3.org/2000/svg namespace")
    if missing:
        return False, (
            f"no SVG markup built in the source: missing {' and '.join(missing)}"
        )
    return True, "builds SVG markup with an <svg root and the svg namespace"


# ---------------------------------------------------------------------------
# Artifact query scope (queries-scope-to-artifact-target)
# ---------------------------------------------------------------------------
#
# Fixture-coupled, like the watch checks above: the eval task hands the model
# a campus repository whose ``switch_startup`` artifact definition maps the
# parameter ``switch: name__value`` onto a Jinja2 transform. Two switches share
# the site HQ. The checks run the answer's stored query against the offline
# graph below, render the answer's template against the response, and read the
# rollout plan. Nothing here contacts an Infrahub instance or measures time.
#
# The graph gives every VLAN path its own VLAN, so a dropped path loses a
# declaration and an extra path gains one:
#
# - sw-hq-01: access 120 (the renamed voice VLAN), trunk native 11, tagged
#   210, VLAN interface 300, and a cabled port whose firewall peer unit
#   carries 450.
# - sw-hq-02: access 130 on two ports, trunk native 12, tagged 220 and 130,
#   VLAN interface 301.
# - fw-hq-01: eth1 (cabled to sw-hq-01) holds unit 450; eth2 (no cable)
#   holds unit 470.
# - Site HQ also holds VLAN 700, which no switch uses.

_SCOPE_PARAMETER = "switch"
_SCOPE_ROOT = "CampusSwitch"
_SCOPE_TRANSFORM = "switch_startup"
_SCOPE_CONSUMER = "sw-hq-01"
_SCOPE_SIBLING = "sw-hq-02"
_SCOPE_RENAMED_VLAN = 120
_SCOPE_RENAMED_NAME = "voice-ucaas"

# kind -> (attribute names, {relationship: (peer kind, cardinality)})
_SCOPE_SCHEMA: dict[str, tuple[set[str], dict[str, tuple[str, str]]]] = {
    "CampusSite": (
        {"name"},
        {
            "vlans": ("CampusVlan", "many"),
            "switches": ("CampusSwitch", "many"),
        },
    ),
    "CampusVlan": ({"vlan_id", "name"}, {"site": ("CampusSite", "one")}),
    "CampusSwitch": (
        {"name"},
        {
            "site": ("CampusSite", "one"),
            "interfaces": ("CampusSwitchPort", "many"),
            "vlan_interfaces": ("CampusVlanInterface", "many"),
        },
    ),
    "CampusSwitchPort": (
        {"name", "mode", "description"},
        {
            "switch": ("CampusSwitch", "one"),
            "access_vlan": ("CampusVlan", "one"),
            "native_vlan": ("CampusVlan", "one"),
            "tagged_vlans": ("CampusVlan", "many"),
            "cable": ("CampusCable", "one"),
        },
    ),
    "CampusVlanInterface": (
        {"name", "ip_address"},
        {"switch": ("CampusSwitch", "one"), "vlan": ("CampusVlan", "one")},
    ),
    "CampusCable": (
        {"label"},
        {
            "switch_port": ("CampusSwitchPort", "one"),
            "firewall_port": ("CampusFirewallPort", "one"),
        },
    ),
    "CampusFirewall": ({"name"}, {"ports": ("CampusFirewallPort", "many")}),
    "CampusFirewallPort": (
        {"name"},
        {
            "firewall": ("CampusFirewall", "one"),
            "cable": ("CampusCable", "one"),
            "units": ("CampusFirewallUnit", "many"),
        },
    ),
    "CampusFirewallUnit": (
        {"unit", "description"},
        {"port": ("CampusFirewallPort", "one"), "vlan": ("CampusVlan", "one")},
    ),
}

# Generics every node above inherits, so ``... on CoreNode`` applies.
_SCOPE_GENERICS = {"CoreNode"}
_SCOPE_ARTIFACT_TARGETS = {"CampusSwitch", "CampusFirewall"}


def _scope_vlan(vid: int, name: str) -> dict:
    return {
        "kind": "CampusVlan",
        "attrs": {"vlan_id": vid, "name": name},
        "rels": {"site": "site-hq"},
    }


def _scope_port(name: str, switch: str, mode: str, **rels: Any) -> dict:
    base = {
        "switch": switch,
        "access_vlan": None,
        "native_vlan": None,
        "tagged_vlans": [],
        "cable": None,
    }
    base.update(rels)
    return {
        "kind": "CampusSwitchPort",
        "attrs": {"name": name, "mode": mode, "description": None},
        "rels": base,
    }


_SCOPE_GRAPH: dict[str, dict] = {
    "site-hq": {
        "kind": "CampusSite",
        "attrs": {"name": "HQ"},
        "rels": {
            "vlans": [
                "vlan-11", "vlan-12", "vlan-120", "vlan-130", "vlan-210",
                "vlan-220", "vlan-300", "vlan-301", "vlan-450", "vlan-470",
                "vlan-700",
            ],
            "switches": ["sw-hq-01", "sw-hq-02"],
        },
    },
    "vlan-11": _scope_vlan(11, "native-sw01"),
    "vlan-12": _scope_vlan(12, "native-sw02"),
    "vlan-120": _scope_vlan(120, "voice-ucaas"),
    "vlan-130": _scope_vlan(130, "printers"),
    "vlan-210": _scope_vlan(210, "cameras"),
    "vlan-220": _scope_vlan(220, "badge-readers"),
    "vlan-300": _scope_vlan(300, "mgmt-sw01"),
    "vlan-301": _scope_vlan(301, "mgmt-sw02"),
    "vlan-450": _scope_vlan(450, "fw-transit"),
    "vlan-470": _scope_vlan(470, "fw-guest"),
    "vlan-700": _scope_vlan(700, "legacy-guest"),
    "sw-hq-01": {
        "kind": "CampusSwitch",
        "attrs": {"name": "sw-hq-01"},
        "rels": {
            "site": "site-hq",
            "interfaces": ["sw1-gi1", "sw1-gi47", "sw1-gi48"],
            "vlan_interfaces": ["sw1-vlan300"],
        },
    },
    "sw1-gi1": _scope_port("Gi1/0/1", "sw-hq-01", "access", access_vlan="vlan-120"),
    "sw1-gi47": _scope_port("Gi1/0/47", "sw-hq-01", "trunk", cable="cable-1"),
    "sw1-gi48": _scope_port(
        "Gi1/0/48", "sw-hq-01", "trunk", native_vlan="vlan-11", tagged_vlans=["vlan-210"]
    ),
    "sw1-vlan300": {
        "kind": "CampusVlanInterface",
        "attrs": {"name": "Vlan300", "ip_address": "10.30.0.1/24"},
        "rels": {"switch": "sw-hq-01", "vlan": "vlan-300"},
    },
    "sw-hq-02": {
        "kind": "CampusSwitch",
        "attrs": {"name": "sw-hq-02"},
        "rels": {
            "site": "site-hq",
            "interfaces": ["sw2-gi1", "sw2-gi2", "sw2-gi48"],
            "vlan_interfaces": ["sw2-vlan301"],
        },
    },
    "sw2-gi1": _scope_port("Gi1/0/1", "sw-hq-02", "access", access_vlan="vlan-130"),
    "sw2-gi2": _scope_port("Gi1/0/2", "sw-hq-02", "access", access_vlan="vlan-130"),
    "sw2-gi48": _scope_port(
        "Gi1/0/48",
        "sw-hq-02",
        "trunk",
        native_vlan="vlan-12",
        tagged_vlans=["vlan-220", "vlan-130"],
    ),
    "sw2-vlan301": {
        "kind": "CampusVlanInterface",
        "attrs": {"name": "Vlan301", "ip_address": "10.30.1.1/24"},
        "rels": {"switch": "sw-hq-02", "vlan": "vlan-301"},
    },
    "cable-1": {
        "kind": "CampusCable",
        "attrs": {"label": "C-0001"},
        "rels": {"switch_port": "sw1-gi47", "firewall_port": "fw-eth1"},
    },
    "fw-hq-01": {
        "kind": "CampusFirewall",
        "attrs": {"name": "fw-hq-01"},
        "rels": {"ports": ["fw-eth1", "fw-eth2"]},
    },
    "fw-eth1": {
        "kind": "CampusFirewallPort",
        "attrs": {"name": "eth1"},
        "rels": {"firewall": "fw-hq-01", "cable": "cable-1", "units": ["fw-eth1-450"]},
    },
    "fw-eth2": {
        "kind": "CampusFirewallPort",
        "attrs": {"name": "eth2"},
        "rels": {"firewall": "fw-hq-01", "cable": None, "units": ["fw-eth2-470"]},
    },
    "fw-eth1-450": {
        "kind": "CampusFirewallUnit",
        "attrs": {"unit": 450, "description": "transit"},
        "rels": {"port": "fw-eth1", "vlan": "vlan-450"},
    },
    "fw-eth2-470": {
        "kind": "CampusFirewallUnit",
        "attrs": {"unit": 470, "description": "guest"},
        "rels": {"port": "fw-eth2", "vlan": "vlan-470"},
    },
}

# What each switch's startup config has to declare, and the only nodes its
# stored query may read. The site and the firewall node are single nodes,
# not collections, so naming them is not an overfetch.
_SCOPE_EXPECTED: dict[str, dict[int, str]] = {
    "sw-hq-01": {
        11: "native-sw01",
        120: "voice-ucaas",
        210: "cameras",
        300: "mgmt-sw01",
        450: "fw-transit",
    },
    "sw-hq-02": {12: "native-sw02", 130: "printers", 220: "badge-readers", 301: "mgmt-sw02"},
}
_SCOPE_ALLOWED: dict[str, set[str]] = {
    "sw-hq-01": {
        "sw-hq-01", "site-hq", "sw1-gi1", "sw1-gi47", "sw1-gi48", "sw1-vlan300",
        "cable-1", "fw-eth1", "fw-eth1-450", "fw-hq-01",
        "vlan-11", "vlan-120", "vlan-210", "vlan-300", "vlan-450",
    },
    "sw-hq-02": {
        "sw-hq-02", "site-hq", "sw2-gi1", "sw2-gi2", "sw2-gi48", "sw2-vlan301",
        "vlan-12", "vlan-130", "vlan-220", "vlan-301",
    },
}

_ATTRIBUTE_SUBFIELDS = {
    "value", "id", "is_default", "is_from_profile", "is_protected", "is_visible",
    "updated_at", "__typename", "source", "owner", "color", "description", "label",
}
_NODE_META_FIELDS = {"id", "display_label", "hfid", "__typename"}


class _GqlError(Exception):
    """The stored query fails to parse or to validate against the fixture schema."""


# -- tokenizer --------------------------------------------------------------

_GQL_TOKEN = re.compile(
    r"""
    (?P<ws>[\s,\ufeff]+|\#[^\n]*)
  | (?P<block>\"\"\"(?:\\\"\"\"|[^"]|"(?!""))*\"\"\")
  | (?P<string>"(?:\\.|[^"\\\n])*")
  | (?P<spread>\.\.\.)
  | (?P<number>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
  | (?P<name>[_A-Za-z][_0-9A-Za-z]*)
  | (?P<punct>[!$&():=@\[\]{|}])
    """,
    re.VERBOSE,
)


def _gql_tokens(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    pos = 0
    while pos < len(text):
        m = _GQL_TOKEN.match(text, pos)
        if m is None:
            raise _GqlError(f"unexpected character {text[pos]!r} at offset {pos}")
        pos = m.end()
        kind = m.lastgroup or ""
        if kind == "ws":
            continue
        tokens.append((kind, m.group(0)))
    return tokens


# -- parser -----------------------------------------------------------------


class _GqlParser:
    """Recursive-descent parser for GraphQL executable documents.

    Produces plain dicts. A field is ``{"kind": "field", "alias", "name",
    "args", "sel"}``, a spread ``{"kind": "spread", "name"}`` and an inline
    fragment ``{"kind": "inline", "type", "sel"}``. Directives are parsed and
    dropped; ``@skip``/``@include`` are not evaluated.
    """

    def __init__(self, text: str) -> None:
        self.toks = _gql_tokens(text)
        self.i = 0

    def peek(self, offset: int = 0) -> tuple[str, str]:
        j = self.i + offset
        return self.toks[j] if j < len(self.toks) else ("eof", "")

    def take(self, value: str | None = None, kind: str | None = None) -> str:
        tk, tv = self.peek()
        if (value is not None and tv != value) or (kind is not None and tk != kind):
            want = value or kind
            raise _GqlError(f"expected {want!r}, found {tv or 'end of query'!r}")
        self.i += 1
        return tv

    def document(self) -> dict:
        ops: list[dict] = []
        frags: dict[str, dict] = {}
        while self.peek()[0] != "eof":
            tk, tv = self.peek()
            if tv == "{":
                ops.append({"type": "query", "name": None, "vars": {}, "sel": self.selection_set()})
            elif tv in ("query", "mutation", "subscription"):
                ops.append(self.operation())
            elif tv == "fragment":
                self.take("fragment")
                name = self.take(kind="name")
                self.take("on")
                type_cond = self.take(kind="name")
                self.directives()
                if name in frags:
                    raise _GqlError(f"fragment {name} is defined twice")
                frags[name] = {"type": type_cond, "sel": self.selection_set()}
            else:
                raise _GqlError(f"unexpected {tv!r} at the top level")
        return {"ops": ops, "frags": frags}

    def operation(self) -> dict:
        op_type = self.take(kind="name")
        name = self.take(kind="name") if self.peek()[0] == "name" else None
        variables: dict[str, Any] = {}
        if self.peek()[1] == "(":
            self.take("(")
            while self.peek()[1] != ")":
                self.take("$")
                var = self.take(kind="name")
                self.take(":")
                declared_type = self.type_ref()
                if self.peek()[1] == "=":
                    self.take("=")
                    self.value()
                self.directives()
                variables[var] = declared_type
            self.take(")")
        self.directives()
        return {"type": op_type, "name": name, "vars": variables, "sel": self.selection_set()}

    def type_ref(self) -> str:
        if self.peek()[1] == "[":
            self.take("[")
            name = f"[{self.type_ref()}]"
            self.take("]")
        else:
            name = self.take(kind="name")
        if self.peek()[1] == "!":
            self.take("!")
            name += "!"
        return name

    def directives(self) -> None:
        while self.peek()[1] == "@":
            self.take("@")
            self.take(kind="name")
            if self.peek()[1] == "(":
                self.arguments()

    def arguments(self) -> dict[str, Any]:
        args: dict[str, Any] = {}
        self.take("(")
        while self.peek()[1] != ")":
            key = self.take(kind="name")
            self.take(":")
            args[key] = self.value()
        self.take(")")
        return args

    def value(self) -> Any:
        tk, tv = self.peek()
        if tv == "$":
            self.take("$")
            return ("$", self.take(kind="name"))
        if tv == "[":
            self.take("[")
            items = []
            while self.peek()[1] != "]":
                items.append(self.value())
            self.take("]")
            return items
        if tv == "{":
            self.take("{")
            obj = {}
            while self.peek()[1] != "}":
                key = self.take(kind="name")
                self.take(":")
                obj[key] = self.value()
            self.take("}")
            return obj
        self.i += 1
        if tk == "number":
            return float(tv) if any(c in tv for c in ".eE") else int(tv)
        if tk in ("string", "block"):
            return tv.strip('"')
        if tk == "name":
            return {"true": True, "false": False, "null": None}.get(tv, tv)
        raise _GqlError(f"unexpected {tv!r} in a value")

    def selection_set(self) -> list[dict]:
        self.take("{")
        sel: list[dict] = []
        while self.peek()[1] != "}":
            if self.peek()[0] == "eof":
                raise _GqlError("unclosed selection set")
            if self.peek()[0] == "spread":
                self.take(kind="spread")
                if self.peek()[1] == "on":
                    self.take("on")
                    type_cond = self.take(kind="name")
                    self.directives()
                    sel.append({"kind": "inline", "type": type_cond, "sel": self.selection_set()})
                elif self.peek()[1] in ("{", "@"):
                    self.directives()
                    sel.append({"kind": "inline", "type": None, "sel": self.selection_set()})
                else:
                    sel.append({"kind": "spread", "name": self.take(kind="name")})
                    self.directives()
                continue
            first = self.take(kind="name")
            alias, name = None, first
            if self.peek()[1] == ":":
                self.take(":")
                alias, name = first, self.take(kind="name")
            args = self.arguments() if self.peek()[1] == "(" else {}
            self.directives()
            sub = self.selection_set() if self.peek()[1] == "{" else []
            sel.append({"kind": "field", "alias": alias, "name": name, "args": args, "sel": sub})
        self.take("}")
        return sel


def parse_gql_document(text: str) -> dict:
    """Parse GraphQL text into ``{"ops": [...], "frags": {...}}``.

    Raises ``_GqlError`` on a syntax error, a used fragment that is not
    defined, or a defined fragment that no operation reaches: Infrahub's
    GraphQL validation rejects both.
    """
    doc = _GqlParser(text).document()
    used: set[str] = set()

    def walk(sel: list[dict], depth: int = 0) -> None:
        if depth > 64:
            raise _GqlError("fragment spreads form a cycle")
        for item in sel:
            if item["kind"] == "spread":
                name = item["name"]
                if name not in doc["frags"]:
                    raise _GqlError(f"fragment {name} is used but not defined")
                if name not in used:
                    used.add(name)
                    walk(doc["frags"][name]["sel"], depth + 1)
            else:
                walk(item.get("sel", []), depth + 1)

    for op in doc["ops"]:
        walk(op["sel"])
    unused = sorted(set(doc["frags"]) - used)
    if unused:
        raise _GqlError(f"fragment(s) never used by the operation: {', '.join(unused)}")
    return doc


# -- executor over the offline graph ----------------------------------------


def _type_applies(type_cond: str | None, kind: str) -> bool:
    if type_cond is None or type_cond == kind or type_cond in _SCOPE_GENERICS:
        return True
    return type_cond == "CoreArtifactTarget" and kind in _SCOPE_ARTIFACT_TARGETS


def _merge(into: dict, new: dict) -> None:
    for key, value in new.items():
        if key in into and isinstance(into[key], dict) and isinstance(value, dict):
            _merge(into[key], value)
        elif key in into and isinstance(into[key], list) and isinstance(value, list):
            for left, right in zip(into[key], value):
                if isinstance(left, dict) and isinstance(right, dict):
                    _merge(left, right)
        else:
            into[key] = value


class _ScopeExecutor:
    """Run a parsed operation against ``_SCOPE_GRAPH`` and record every node read."""

    def __init__(self, doc: dict, variables: dict[str, Any]) -> None:
        self.frags = doc["frags"]
        self.variables = variables
        self.reached: set[str] = set()

    def resolve(self, value: Any) -> Any:
        if isinstance(value, tuple) and value and value[0] == "$":
            if value[1] not in self.variables:
                raise _GqlError(f"variable ${value[1]} is not provided by the artifact parameters")
            return self.variables[value[1]]
        if isinstance(value, list):
            return [self.resolve(v) for v in value]
        return value

    def flatten(self, sel: list[dict], kind: str | None, depth: int = 0) -> list[dict]:
        """Inline every fragment that applies to ``kind``."""
        out: list[dict] = []
        for item in sel:
            if item["kind"] == "field":
                out.append(item)
            elif item["kind"] == "inline":
                if kind is None or _type_applies(item["type"], kind):
                    out.extend(self.flatten(item["sel"], kind, depth + 1))
            else:
                frag = self.frags[item["name"]]
                if kind is None or _type_applies(frag["type"], kind):
                    out.extend(self.flatten(frag["sel"], kind, depth + 1))
        return out

    def filter_ids(self, ids: list[str], kind: str, args: dict[str, Any]) -> list[str]:
        attrs, _ = _SCOPE_SCHEMA[kind]
        out = list(ids)
        for key, raw in args.items():
            value = self.resolve(raw)
            if key in ("offset", "limit", "order", "partial_match", "include_descendants"):
                continue
            if key == "ids":
                out = [i for i in out if i in (value or [])]
                continue
            m = re.fullmatch(r"([a-z_]+)__(value|values)", key)
            if m is None or m.group(1) not in attrs:
                raise _GqlError(f"{kind} has no filter {key!r}")
            wanted = value if m.group(2) == "values" else [value]
            out = [i for i in out if _SCOPE_GRAPH[i]["attrs"].get(m.group(1)) in wanted]
        return out

    def node(self, node_id: str, sel: list[dict]) -> dict:
        obj = _SCOPE_GRAPH[node_id]
        kind = obj["kind"]
        self.reached.add(node_id)
        attrs, rels = _SCOPE_SCHEMA[kind]
        result: dict[str, Any] = {}
        for field in self.flatten(sel, kind):
            key = field["alias"] or field["name"]
            name = field["name"]
            if name in _NODE_META_FIELDS:
                value: Any = {
                    "id": node_id,
                    "display_label": obj["attrs"].get("name", node_id),
                    "hfid": [obj["attrs"].get("name", node_id)],
                    "__typename": kind,
                }[name]
            elif name in attrs:
                value = self.attribute(kind, name, obj["attrs"].get(name), field["sel"])
            elif name in rels:
                value = self.relationship(node_id, name, field)
            else:
                raise _GqlError(f"{kind} has no field {name!r}")
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                _merge(result[key], value)
            else:
                result[key] = value
        return result

    def attribute(self, kind: str, name: str, raw: Any, sel: list[dict]) -> dict:
        if not sel:
            raise _GqlError(f"{kind}.{name} is an attribute and needs a sub-selection such as value")
        out: dict[str, Any] = {}
        for field in self.flatten(sel, None):
            if field["name"] not in _ATTRIBUTE_SUBFIELDS:
                raise _GqlError(f"attribute {kind}.{name} has no field {field['name']!r}")
            out[field["alias"] or field["name"]] = raw if field["name"] == "value" else None
        return out

    def relationship(self, node_id: str, name: str, field: dict) -> dict | None:
        obj = _SCOPE_GRAPH[node_id]
        peer_kind, cardinality = _SCOPE_SCHEMA[obj["kind"]][1][name]
        target = obj["rels"].get(name)
        if not field["sel"]:
            raise _GqlError(f"{obj['kind']}.{name} is a relationship and needs a sub-selection")
        if cardinality == "one":
            if field["args"]:
                raise _GqlError(f"{obj['kind']}.{name} takes no arguments")
            return self.wrapper_one(target, peer_kind, field["sel"])
        ids = self.filter_ids(list(target or []), peer_kind, field["args"])
        return self.connection(ids, peer_kind, field["sel"])

    def wrapper_one(self, target: str | None, kind: str, sel: list[dict]) -> dict:
        out: dict[str, Any] = {}
        for field in self.flatten(sel, None):
            key = field["alias"] or field["name"]
            if field["name"] == "node":
                out[key] = self.node(target, field["sel"]) if target else None
            elif field["name"] in ("properties", "__typename"):
                out[key] = None
            else:
                raise _GqlError(f"a cardinality-one relationship to {kind} has no field {field['name']!r}")
        return out

    def connection(self, ids: list[str], kind: str, sel: list[dict]) -> dict:
        out: dict[str, Any] = {}
        for field in self.flatten(sel, None):
            key = field["alias"] or field["name"]
            if field["name"] == "count":
                out[key] = len(ids)
            elif field["name"] == "edges":
                edges = []
                for node_id in ids:
                    edge: dict[str, Any] = {}
                    for sub in self.flatten(field["sel"], None):
                        sub_key = sub["alias"] or sub["name"]
                        if sub["name"] == "node":
                            edge[sub_key] = self.node(node_id, sub["sel"])
                        elif sub["name"] in ("properties", "__typename", "cursor"):
                            edge[sub_key] = None
                        else:
                            raise _GqlError(f"edges of {kind} have no field {sub['name']!r}")
                    edges.append(edge)
                out[key] = edges
            elif field["name"] == "__typename":
                out[key] = f"Paginated{kind}"
            else:
                raise _GqlError(f"a connection of {kind} has no field {field['name']!r}")
        return out

    def run(self, op: dict) -> dict:
        data: dict[str, Any] = {}
        for field in self.flatten(op["sel"], None):
            name = field["name"]
            if name not in _SCOPE_SCHEMA:
                raise _GqlError(f"the query root has no field {name!r}")
            ids = [i for i, o in _SCOPE_GRAPH.items() if o["kind"] == name]
            ids = self.filter_ids(ids, name, field["args"])
            data[field["alias"] or name] = self.connection(ids, name, field["sel"])
        return data


def _scope_operation(gql_text: str) -> tuple[dict | None, dict | None, str]:
    """Parse the stored query and return ``(document, operation, error)``."""
    if not gql_text.strip():
        return None, None, "output.gql is missing or empty"
    try:
        doc = parse_gql_document(gql_text)
    except _GqlError as exc:
        return None, None, f"output.gql does not validate: {exc}"
    ops = doc["ops"]
    if len(ops) != 1:
        return doc, None, (
            f"output.gql holds {len(ops)} operations; the artifact's stored query "
            "runs one, so a selection in a second operation never executes"
        )
    if ops[0]["type"] != "query":
        return doc, None, f"output.gql holds a {ops[0]['type']}, not a query"
    return doc, ops[0], ""


def _root_binds_parameter(op: dict, frags: dict) -> bool:
    """True when the switch root filters on the mapped artifact parameter."""
    executor = _ScopeExecutor({"frags": frags}, {})
    for field in executor.flatten(op["sel"], None):
        if field["name"] != _SCOPE_ROOT:
            continue
        if field["args"].get("name__value") == ("$", _SCOPE_PARAMETER):
            return True
    return False


def _scope_response(gql_text: str, switch: str) -> tuple[dict | None, set[str], str]:
    """Execute the stored query for one artifact target."""
    doc, op, err = _scope_operation(gql_text)
    if op is None or doc is None:
        return None, set(), err
    if _SCOPE_PARAMETER not in op["vars"]:
        return None, set(), (
            f"the operation does not declare ${_SCOPE_PARAMETER}, the variable the "
            f"artifact definition's '{_SCOPE_PARAMETER}: name__value' parameter supplies"
        )
    if op["vars"][_SCOPE_PARAMETER] != "String!":
        return None, set(), "CampusSwitch.name is unique and requires a scalar $switch: String!"
    if not _root_binds_parameter(op, doc["frags"]):
        return None, set(), (
            f"the {_SCOPE_ROOT} root is not filtered by name__value: ${_SCOPE_PARAMETER}, "
            "so the query is not bound to the rendered target"
        )
    executor = _ScopeExecutor(doc, {_SCOPE_PARAMETER: switch})
    try:
        data = executor.run(op)
    except _GqlError as exc:
        return None, set(), f"output.gql does not validate against the schema: {exc}"
    return data, executor.reached, ""


def _vlan_ids(node_ids: set[str]) -> list[int]:
    return sorted(
        _SCOPE_GRAPH[i]["attrs"]["vlan_id"] for i in node_ids if _SCOPE_GRAPH[i]["kind"] == "CampusVlan"
    )


def check_artifact_query_scope(gql_text: str = "", **_: Any) -> tuple[bool, str]:
    """The stored query reads exactly what each target's config needs.

    Runs the answer's ``output.gql`` for both switches against the offline
    graph and compares the nodes the response reaches with each switch's
    dependency set. A site-wide VLAN list (or any other shared collection)
    reaches nodes outside the set even when the template never prints them;
    a path moved into an unused fragment, a second operation or dropped
    altogether misses a VLAN the switch carries.
    """
    for switch in (_SCOPE_CONSUMER, _SCOPE_SIBLING):
        data, reached, err = _scope_response(gql_text, switch)
        if data is None:
            return False, err
        extra = reached - _SCOPE_ALLOWED[switch]
        if extra:
            return False, (
                f"query for {switch} reads nodes its config does not use "
                f"(VLANs {_vlan_ids(extra)}, other nodes "
                f"{sorted(i for i in extra if _SCOPE_GRAPH[i]['kind'] != 'CampusVlan')}); "
                "a shared collection keeps every target subscribed to it"
            )
        missing = set(_SCOPE_EXPECTED[switch]) - set(_vlan_ids(reached))
        if missing:
            return False, (
                f"query for {switch} does not reach VLANs {sorted(missing)}; "
                "a dependency path (access, native, tagged, VLAN interface or "
                "cabled firewall unit) is missing from the executed operation"
            )
    return True, "stored query reads each switch's five VLAN paths and no shared collection"


_DECLARATION = re.compile(r"^[ \t]*vlan[ \t]+(\d+)[ \t]*$", re.IGNORECASE)
_DECLARED_NAME = re.compile(r"^[ \t]*name[ \t]+(\S+)[ \t]*$", re.IGNORECASE)


def _declared_vlans(rendered: str) -> dict[int, str | None]:
    """``vlan <id>`` stanzas in rendered config, with the ``name`` line under each."""
    lines = rendered.splitlines()
    out: dict[int, str | None] = {}
    for idx, line in enumerate(lines):
        m = _DECLARATION.match(line)
        if m is None:
            continue
        name = None
        for follow in lines[idx + 1:]:
            if not follow.strip():
                continue
            nm = _DECLARED_NAME.match(follow)
            name = nm.group(1) if nm else None
            break
        out[int(m.group(1))] = name
    return out


def render_scope_template(j2_text: str, data: dict) -> str:
    """Render a Jinja2 transform the way Infrahub hands it the response: as ``data``."""
    # Imported here: the other checks in this library run without jinja2.
    from jinja2.sandbox import SandboxedEnvironment

    env = SandboxedEnvironment(trim_blocks=True, lstrip_blocks=True, enable_async=True)
    return env.from_string(j2_text).render(data=data)


# Pinned to the original eval prompt by test_original_switch_configuration.
_SCOPE_CONFIG = {
    _SCOPE_CONSUMER: [
        "hostname sw-hq-01",
        "interface Gi1/0/1", "switchport mode access", "switchport access vlan 120",
        "interface Gi1/0/47", "switchport mode trunk",
        "interface Gi1/0/48", "switchport mode trunk", "switchport trunk native vlan 11",
        "interface Vlan300", "ip address 10.30.0.1/24",
    ],
    _SCOPE_SIBLING: [
        "hostname sw-hq-02",
        "interface Gi1/0/1", "switchport mode access", "switchport access vlan 130",
        "interface Gi1/0/2", "switchport mode access", "switchport access vlan 130",
        "interface Gi1/0/48", "switchport mode trunk", "switchport trunk native vlan 12",
        "interface Vlan301", "ip address 10.30.1.1/24",
    ],
}


def _non_vlan_config(rendered: str) -> list[str]:
    lines = []
    declaration = False
    for raw in rendered.splitlines():
        line = raw.strip()
        if not line or line == "!":
            continue
        if declaration and _DECLARED_NAME.fullmatch(line):
            declaration = False
            continue
        declaration = bool(_DECLARATION.fullmatch(line))
        if not declaration:
            lines.append(line)
    return lines


def check_artifact_template_scoped_render(
    gql_text: str = "", j2_text: str = "", **_: Any
) -> tuple[bool, str]:
    """The revised template, fed the revised query's response, declares the right VLANs.

    Binds ``output.j2`` to the response shape ``output.gql`` produces,
    aliases and fragments included, and renders it for both switches. Each
    config must declare exactly its own VLANs with their names: the renamed
    voice VLAN on the consumer only, the firewall-unit VLAN reached through
    the cable, and nothing from the site list.
    """
    if not j2_text.strip():
        return False, "output.j2 is missing or empty"
    try:
        import jinja2
    except ImportError:
        return False, "jinja2 is not installed in the grader environment"

    for switch in (_SCOPE_CONSUMER, _SCOPE_SIBLING):
        data, _reached, err = _scope_response(gql_text, switch)
        if data is None:
            return False, f"cannot render without a valid query: {err}"
        try:
            rendered = render_scope_template(j2_text, data)
        except jinja2.TemplateError as exc:
            return False, f"output.j2 fails to render for {switch}: {exc}"
        except Exception as exc:  # a template calling into a missing key, etc.
            return False, f"output.j2 fails to render for {switch}: {type(exc).__name__}: {exc}"
        declared = _declared_vlans(rendered)
        expected = _SCOPE_EXPECTED[switch]
        if set(declared) != set(expected):
            return False, (
                f"{switch} config declares VLANs {sorted(declared)}, "
                f"expected {sorted(expected)}"
            )
        wrong = {vid: declared[vid] for vid, name in expected.items() if declared[vid] != name}
        if wrong:
            return False, f"{switch} config prints wrong or missing VLAN names: {wrong}"
        if _non_vlan_config(rendered) != _SCOPE_CONFIG[switch]:
            return False, f"{switch} config changes hostname or interface commands outside the VLAN list"
    return True, (
        f"renders VLAN {_SCOPE_RENAMED_VLAN} only on {_SCOPE_CONSUMER} and each "
        "switch's own VLANs with names"
    )


# -- rollout plan -----------------------------------------------------------

_FENCE_OPEN = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")
_LIST_ITEM = re.compile(r"^ {0,3}(?:\d+[.)]|[-*+])\s+")
_HEADING = re.compile(r"^ {0,3}#{1,6}\s")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_STEP_OPENER_NEGATED = re.compile(
    r"^\W*(?:do\s+not|don'?t|never|skip|avoid|no\s+need|optional(?:ly)?|"
    r"if\s+you\s+(?:want|like|wish)|you\s+(?:could|might|may)|consider)\b",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:not|no|never|without|absent|missing|omit\w*|exclud\w*|lacks?|none|"
    r"isn'?t|doesn'?t|don'?t|won'?t|shouldn'?t|mustn'?t|zero)\b|n't\b",
    re.IGNORECASE,
)
_CLAUSE_SPLIT = re.compile(r"(?<=[.;!?])\s+|\n+|,?\s+(?:but|while|whereas)\s+")


def _plan_steps(md_text: str) -> list[dict]:
    """Split a plan into steps: list items, or paragraphs outside lists.

    A fenced block belongs to the step it follows, indented or not, so a
    command shown under a numbered step is that step's command.
    """
    steps: list[dict] = []
    current: dict | None = None
    fence: tuple[str, int] | None = None
    blank_before = True

    def start() -> dict:
        step = {"prose": [], "code": []}
        steps.append(step)
        return step

    for line in md_text.splitlines():
        if fence is not None:
            m = re.match(r"^\s*(`{3,}|~{3,})\s*$", line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1]:
                fence = None
            elif current is not None:
                current["code"].append(line)
            continue
        m = _FENCE_OPEN.match(line)
        if m:
            fence = (m.group(2)[0], len(m.group(2)))
            if current is None:
                current = start()
            blank_before = False
            continue
        if not line.strip():
            blank_before = True
            continue
        if _LIST_ITEM.match(line) or _HEADING.match(line):
            current = start()
        elif blank_before and not line.startswith((" ", "\t")):
            current = start()
        elif current is None:
            current = start()
        current["prose"].append(line)
        blank_before = False
    return steps


def _plan_sections(md_text: str) -> list[dict]:
    """Split a plan at headings, keeping lists and fences inside each section.

    A plan written as headings with paragraphs, tables and bullets under
    them states a step's expectations away from its command; the section
    is then the step.
    """
    sections: list[dict] = []
    current = {"prose": [], "code": []}
    fence: tuple[str, int] | None = None
    for line in md_text.splitlines():
        if fence is not None:
            m = re.match(r"^\s*(`{3,}|~{3,})\s*$", line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1]:
                fence = None
            else:
                current["code"].append(line)
            continue
        m = _FENCE_OPEN.match(line)
        if m:
            fence = (m.group(2)[0], len(m.group(2)))
            continue
        if _HEADING.match(line):
            if current["prose"] or current["code"]:
                sections.append(current)
            current = {"prose": [], "code": []}
        if line.strip():
            current["prose"].append(line)
    if current["prose"] or current["code"]:
        sections.append(current)
    return sections


def _command_tokens(line: str) -> list[str]:
    line = re.sub(r"^\s*[$%]\s+", "", line)
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = "#"
    try:
        return list(lexer)
    except ValueError:
        return []


def _infrahubctl_invocations(line: str) -> list[list[str]]:
    """Every ``infrahubctl ...`` argv on one command line, wrappers peeled."""
    tokens = _command_tokens(line)
    commands: list[list[str]] = [[]]
    for tok in tokens:
        if tok in ("&&", "||", ";", "|", "&"):
            commands.append([])
        else:
            commands[-1].append(tok)
    out = []
    for argv in commands:
        while argv and (re.fullmatch(r"[A-Z_][A-Z0-9_]*=.*", argv[0]) or argv[0] in ("env", "sudo")):
            argv = argv[1:]
        if len(argv) >= 2 and argv[0] in ("uv", "poetry", "pipx") and argv[1] == "run":
            argv = argv[2:]
        if argv and Path(argv[0]).name == "infrahubctl":
            out.append(argv)
    return out


def _is_placeholder(value: str) -> bool:
    return not value or bool(re.search(r"[<>{}$]|^(?:tbd|todo|xxx|\.\.\.)$", value, re.IGNORECASE))


def _render_target(
    argv: list[str], transform: str = _SCOPE_TRANSFORM, parameter: str = _SCOPE_PARAMETER
) -> tuple[str | None, str | None]:
    """Parse render options independently of their position."""
    if len(argv) < 3 or argv[1] != "render":
        return None, None
    branch = None
    args = iter(argv[2:])
    positional = []
    for token in args:
        if token == "--branch":
            branch = next(args, None)
        elif token.startswith("--branch="):
            branch = token.partition("=")[2]
        else:
            positional.append(token)
    if not positional or positional[0] != transform:
        return None, None
    targets = [t.partition("=")[2] for t in positional[1:] if t.startswith(parameter + "=")]
    return (targets[0], branch) if len(targets) == 1 else (None, None)


def _step_commands(step: dict) -> list[tuple[list[str], str]]:
    """Commands in a step with their comment.

    A command's comment is the trailing ``# ...`` of its line, the
    commands its output is piped into (``| grep '^vlan 120$'`` is what
    an expectation of "no output" is about), and one block of full-line
    comments. The block binds to the command directly below it; a block
    that directly follows a command and ends at a blank line or the end
    of the code binds to that command instead. A blank line or another
    command ends a block, so ``# Expected: ...`` above one render does
    not bind to the next.
    """
    lines = "\n".join(step["code"]).replace("\\\n", " ").splitlines() + [""]
    for p in step["prose"]:
        for m in _INLINE_CODE.finditer(p):
            lines += [m.group(1), ""]
    out: list[list] = []
    pending: list[str] = []
    after_command: list | None = None
    for line in lines:
        stripped = line.strip()
        if not stripped:
            if pending and after_command is not None:
                after_command[2].extend(pending)
            pending, after_command = [], None
            continue
        if stripped.startswith("#"):
            pending.append(stripped.lstrip("#").strip())
            continue
        comment = line.split(" #", 1)[1] if " #" in line else ""
        tokens = _command_tokens(line)
        piped = " ".join(tokens[tokens.index("|") + 1 :]) if "|" in tokens else ""
        entry = None
        for argv in _infrahubctl_invocations(line):
            entry = [argv, piped, pending + [comment]]
            out.append(entry)
        pending, after_command = [], entry
    # The piped filter only says what a stated expectation is about; with
    # no comment there is no expectation to read.
    result = []
    for argv, piped, parts in out:
        said = " ".join(p for p in parts if p).strip()
        result.append((argv, f"{said} {piped}".strip() if said else ""))
    return result


def _step_text(step: dict) -> str:
    return "\n".join(step["prose"])


def _step_is_live(step: dict) -> bool:
    """False for a step that tells the reader not to do it, or only might."""
    text = re.sub(r"^\s*(?:\d+[.)]|[-*+]|#+)\s*", "", _step_text(step))
    text = re.sub(r"[*_`]", "", text)
    text = re.sub(r"^do not merge yet[.!]\s*", "", text, flags=re.I)
    return not _STEP_OPENER_NEGATED.match(text)


def _clauses_of(text: str) -> list[str]:
    return [c for c in _CLAUSE_SPLIT.split(text) if c and c.strip()]


_RENAMED_MENTION = re.compile(
    rf"(?<![\d.]){_SCOPE_RENAMED_VLAN}(?!\d|\.\d)|\b{re.escape(_SCOPE_RENAMED_NAME)}\b|\bvoice\b",
    re.IGNORECASE,
)


def _expectations(step: dict, step_switches: set[str]) -> dict[str, set[bool]]:
    """Per switch, whether the step expects the renamed VLAN present (True) or absent."""
    found: dict[str, set[bool]] = {}
    texts = [(c, None) for c in _clauses_of(_step_text(step))]
    for argv, comment in _step_commands(step):
        switch, _ = _render_target(argv)
        if comment and switch:
            texts.append((comment, switch))
    for clause, bound in texts:
        if not _RENAMED_MENTION.search(clause):
            continue
        named = set(re.findall(r"\bsw-hq-\d+\b", clause))
        if bound and named and named != {bound}:
            continue
        targets = {bound} if bound else (named or step_switches)
        if len(targets) != 1 or not targets <= step_switches:
            continue
        assertion = next(part for part in clause.split(",") if _RENAMED_MENTION.search(part))
        zero_count = re.search(r"\bgrep\s+-c\b", clause) and re.search(r"\bexpect(?:ed)?\s*:?\s*0\b", clause, re.I)
        polarity = not (_NEGATION.search(assertion) or zero_count)
        for target in targets:
            found.setdefault(target, set()).add(polarity)
    return found


def check_artifact_scope_render_plan(md_text: str = "", **_: Any) -> tuple[bool, str]:
    """The plan renders both switches on a branch with opposite expectations.

    A live ``infrahubctl render switch_startup switch=<name> --branch <b>``
    for the consumer must expect the renamed VLAN, and one for the sibling
    must expect it absent. A following paragraph or table can identify
    each result by switch within the same section.
    """
    if not md_text.strip():
        return False, "output.md is missing or empty"
    seen: dict[str, set[bool]] = {}
    rendered: set[str] = set()
    inventory = False
    inventory_active = False
    unbranched: set[str] = set()
    active: set[str] = set()
    for step in _plan_steps(md_text):
        if _HEADING.match(_step_text(step)):
            active.clear()
            inventory_active = False
        if not _step_is_live(step):
            active.clear()
            inventory_active = False
            continue
        commands = _step_commands(step)
        if commands or step["code"]:
            active = set()
            inventory_active = False
        evidence = _step_text(step)
        for argv, comment in commands:
            site, inventory_branch = _render_target(argv, "site_vlan_inventory", "site")
            if site == "HQ" and inventory_branch and not _is_placeholder(inventory_branch):
                inventory_active = True
                evidence += "\n" + comment
            switch, branch = _render_target(argv)
            if switch in (_SCOPE_CONSUMER, _SCOPE_SIBLING):
                active.add(switch)
                if not branch or _is_placeholder(branch):
                    unbranched.add(switch)
        if inventory_active:
            inventory |= any(
                re.search(r"\b(?:all|every)\s+(?:(?:HQ\s+|site\s+)?VLANs?|members?)\b", clause, re.I)
                and not _NEGATION.search(clause)
                for clause in _clauses_of(evidence)
            )
        if not active:
            continue
        rendered |= active
        for switch, polarities in _expectations(step, active).items():
            seen.setdefault(switch, set()).update(polarities)
    missing = {_SCOPE_CONSUMER, _SCOPE_SIBLING} - rendered
    if missing:
        return False, (
            f"no live 'infrahubctl render {_SCOPE_TRANSFORM} {_SCOPE_PARAMETER}=<name>' "
            f"step for {sorted(missing)}"
        )
    if unbranched:
        return False, f"render needs a named branch (--branch <name>) for {sorted(unbranched)}"
    if seen.get(_SCOPE_CONSUMER) != {True}:
        return False, (
            f"the {_SCOPE_CONSUMER} render does not expect VLAN {_SCOPE_RENAMED_VLAN} "
            f"({_SCOPE_RENAMED_NAME}) to be declared"
        )
    if seen.get(_SCOPE_SIBLING) != {False}:
        return False, (
            f"the {_SCOPE_SIBLING} render does not expect VLAN {_SCOPE_RENAMED_VLAN} to be absent"
        )
    if not inventory:
        return False, "render site_vlan_inventory for site=HQ on a branch and confirm it lists every VLAN"
    return True, "renders both switches with opposite VLAN 120 expectations and verifies the HQ inventory"


_PROPOSED_CHANGE = re.compile(r"\bproposed\s+change\b", re.IGNORECASE)
_OPEN_CHANGE = re.compile(r"\b(?:open|create|submit|raise)(?:s|ed|ing)?\b", re.IGNORECASE)
_SKIP_CHECK = re.compile(
    r"\b(?:skip|ignore|omit|unnecessary|optional|never|no need|need not|do not|does not|don't|doesn't)\b",
    re.IGNORECASE,
)
_VLAN_ONLY = re.compile(
    r"\bonly\b|\bjust\b|\bnothing\s+else\b|\bsolely\b|\bsingle\s+change\b|\bno\s+other\b|"
    r"\balone\b|\bisolat\w+\b|\bseparate\b|\bdedicated\b|\b(?:test|new|fresh)\s+branch\b",
    re.IGNORECASE,
)
_VLAN_WORD = re.compile(rf"\bvlan\b|(?<![\d.]){_SCOPE_RENAMED_VLAN}(?![\d.])|\brenam\w+", re.IGNORECASE)
# The startup-config artifacts, not the switch_startup transform a render
# command names.
_STARTUP_TARGETS = re.compile(r"\bstartup[\s_-]*config\b|\bswitch_startup_config\b", re.IGNORECASE)
# The firewall artifacts, not the firewall unit a switch reaches through its
# cable: "a VLAN carried through a cabled firewall unit" names a query path.
# A clause names them when it pairs a firewall with an artifact word
# ("| `policy` | Firewalls with a unit on VLAN 120"), or names the firewall
# target or its artifact definition.
_FIREWALL_TARGET = re.compile(r"\bfw-hq-01\b|\bfirewall_policy\b", re.IGNORECASE)
_FIREWALL_WORD = re.compile(r"\bfirewalls?\b", re.IGNORECASE)
_ARTIFACT_WORD = re.compile(r"\b(?:polic(?:y|ies)|artifacts?|checks?|targets?)\b", re.IGNORECASE)


def _checks_firewall_artifacts(text: str) -> bool:
    return any(
        not _NEGATION.search(c)
        and (_FIREWALL_TARGET.search(c) or (_FIREWALL_WORD.search(c) and _ARTIFACT_WORD.search(c)))
        for c in _clauses_of(text)
    )


_TARGET_COUNT = re.compile(
    r"\b(?:only|just|down to|will select|will check|will regenerate|expect)\s+"
    r"(?:\d+|one|two|three)\s+(?:targets?|checks?|artifacts?)\b|"
    r"\b(?:will|always)\s+(?:run|trigger|select|check|regenerate)\s+(?:exactly\s+)?\d+\s+(?:targets?|checks?|artifacts?)\b|"
    r"\b(?:targets?|checks?|artifacts?)\b.*\bfrom\s+\d+\s+to\s+\d+\b|"
    r"\b\d+\s+(?:targets?|checks?|artifacts?)\s+will be (?:selected|checked|regenerated)\b",
    re.I,
)
_SPEEDUP = re.compile(
    r"\b(?:twice|half|[0-9.]+\s*(?:%|x|×))\s*(?:as fast|faster|speedup|less time)|"
    r"\b(?:will|expect|guarantees?)\b.*\b(?:faster|speed[ -]?up|halve|quicker)\b|"
    r"\b(?:speed[ -]?up|faster)\s+(?:of|by)\s+\d+|"
    r"\b(?:reduce|cut)s?\b.*\b(?:time|duration|runtime)\b.*\d+\s*%",
    re.I,
)


def _promised_outcome(text: str) -> bool:
    for clause in _clauses_of(text):
        claim = _TARGET_COUNT.search(clause) or _SPEEDUP.search(clause)
        if claim and not _NEGATION.search(clause[:claim.start()]):
            return True
    return False


def check_artifact_scope_proposed_change_plan(md_text: str = "", **_: Any) -> tuple[bool, str]:
    """The plan opens a VLAN-only Proposed Change and checks which targets it selects.

    With the query and template already in place, a Proposed Change that
    holds only the VLAN change must be checked for the startup-config
    artifacts it actually selects (both switches named) and for the
    firewall artifacts that depend on the VLAN. Target checks may follow
    under the next heading, but must belong to the same change.
    """
    if not md_text.strip():
        return False, "output.md is missing or empty"
    reasons: list[tuple[int, str]] = []
    prose = [_step_text(s) for s in _plan_sections(md_text)]
    if any(_promised_outcome(text) for text in prose):
        return False, "the plan promises a target count or speedup before measurement"
    sections = []
    for text in prose:
        clauses = []
        for step in _plan_steps(re.sub(r"\bnothing else on it but\b", "only", text, flags=re.I)):
            parts = _clauses_of(_step_text(step))
            start = len(clauses)
            clauses.extend((part, start) for part in parts)
        sections.append(clauses)
    for index, clauses in enumerate(sections):
        following = sections[index + 1] if index + 1 < len(sections) else []
        for pos, (clause, start) in enumerate(clauses):
            if not _PROPOSED_CHANGE.search(clause):
                continue
            action = _OPEN_CHANGE.search(clause)
            if not action or _NEGATION.search(clause[:action.start()]) or _SKIP_CHECK.search(clause):
                continue
            step_scope = " ".join(part for part, _ in clauses[start:pos + 1])
            scope = re.sub(
                r"\b(?:after|once) (?:the )?(?:query|template)(?: and template)?(?: change)? "
                r"(?:is|are|has been|have been) (?:already )?merged\b|"
                r"\bwithout (?:the )?(?:query|template)(?: (?:or|and) (?:the )?template)?(?: changes?)?\b",
                "", step_scope, flags=re.I,
            )
            if re.search(r"\b(?:query|template)\b", scope, re.I):
                continue
            change = clause[action.start():]
            if _NEGATION.search(re.sub(r"\b(?:nothing else|no other)\b", "", scope, flags=re.I)):
                continue
            heading = prose[index].splitlines()[0] if _HEADING.match(prose[index]) else ""
            if not (_VLAN_ONLY.search(heading + " " + clause) and _VLAN_WORD.search(clause)):
                reasons.append((0, "a Proposed Change step does not limit it to the VLAN change"))
                continue
            checks = [change]
            for item, _ in clauses[pos + 1:] + following:
                if _PROPOSED_CHANGE.search(item) and _OPEN_CHANGE.search(item):
                    break
                if not _SKIP_CHECK.search(item):
                    checks.append(item)
            positive = "\n".join(checks)
            if not _STARTUP_TARGETS.search(positive) or not all(
                s in positive for s in (_SCOPE_CONSUMER, _SCOPE_SIBLING)
            ):
                reasons.append((1, "a VLAN-only Proposed Change step does not check the startup-config targets of both switches"))
                continue
            if not _checks_firewall_artifacts(positive):
                reasons.append((2, "a VLAN-only Proposed Change step does not check the dependent firewall artifacts"))
                continue
            return True, "opens a VLAN-only Proposed Change and checks startup and firewall targets"
    if reasons:
        return False, max(reasons)[1]
    return False, "no live step opens a Proposed Change holding only the VLAN change"


CHECKS: dict[str, Any] = {
    "query-uses-inline-fragments-for-location": check_query_uses_inline_fragments_for_location,
    "query-no-direct-field-on-union-location": check_query_no_direct_field_on_union_location,
    "posts-artifact-generate-endpoint": check_posts_artifact_generate_endpoint,
    "has-polling-loop": check_has_polling_loop,
    "polls-coreartifact-after-post": check_polls_coreartifact_after_post,
    "artifact-poll-requires-body-ready": check_artifact_poll_requires_body_ready,
    "dry-run-executes-query": check_dry_run_executes_query,
    "dry-run-before-merge": check_dry_run_before_merge,
    "watch-present-on-python-transforms": check_watch_present_on_python_transforms,
    "watch-uses-object-form": check_watch_uses_object_form,
    "watch-declares-sibling-import": check_watch_declares_sibling_import,
    "watch-declares-outside-package-import": check_watch_declares_outside_package_import,
    "watch-avoids-entry-directory": check_watch_avoids_entry_directory,
    "watch-empty-for-self-contained": check_watch_empty_for_self_contained,
    "watch-omitted-for-static-jinja2": check_watch_omitted_for_static_jinja2,
    "watch-declares-dynamic-jinja2-partials": check_watch_declares_dynamic_jinja2_partials,
    "watch-no-third-party": check_watch_no_third_party,
    "artifact-content-type-declared": check_artifact_content_type_declared,
    "svg-transform-returns-str": check_svg_transform_returns_str,
    "svg-markup-in-output": check_svg_markup_in_output,
    "artifact-query-scope": check_artifact_query_scope,
    "artifact-template-scoped-render": check_artifact_template_scoped_render,
    "artifact-scope-render-plan": check_artifact_scope_render_plan,
    "artifact-scope-proposed-change-plan": check_artifact_scope_proposed_change_plan,
}


# ---------------------------------------------------------------------------
# run_checks — top-level entry point
# ---------------------------------------------------------------------------


def run_checks(
    check_names: list[str],
    output_paths: dict[str, Path],
) -> dict:
    """Run named checks against one or more output files.

    Parameters
    ----------
    check_names:
        List of assertion names from ``CHECKS``.
    output_paths:
        Mapping of output kind to path. Recognised keys: ``"gql"``,
        ``"py"``, ``"md"``, ``"yml"``, ``"j2"``. Each check function declares which
        input it needs via ``**kwargs``.

    Returns skillgrade JSON ``{"score", "details", "checks"}``.
    Raises ``KeyError`` if any check name is unknown.
    """
    gql_text = load_output_gql(output_paths.get("gql", Path("output.gql")))
    tree, py_raw = load_output_py(output_paths.get("py", Path("output.py")))
    md_text = load_output_md(output_paths.get("md", Path("output.md")))
    yml_doc = load_output_yaml(output_paths.get("yml", Path("output.yml")))
    j2_text = load_output_md(output_paths.get("j2", Path("output.j2")))

    entries: list[dict] = []
    passed_count = 0

    for name in check_names:
        fn = CHECKS[name]
        try:
            ok, msg = fn(
                gql_text=gql_text,
                tree=tree,
                py_raw=py_raw,
                md_text=md_text,
                yml_doc=yml_doc,
                j2_text=j2_text,
            )
        except Exception as exc:  # defensive — never let one check crash all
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
