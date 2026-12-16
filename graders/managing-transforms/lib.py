"""Shared grader library for infrahub-managing-transforms evaluations.

Provides text-parsing helpers for ``.gql`` files, Python AST
helpers for ``.py`` files, individual check functions, a
``CHECKS`` registry, and the top-level ``run_checks`` entry
point that returns skillgrade JSON.

Four output kinds are supported:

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

    def parent_of(self, node: ast.AST) -> ast.AST | None:
        return self._parent.get(node)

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
# Single-target regen checks (artifacts-async-regen-polling, "nodes" payload)
# ---------------------------------------------------------------------------

# Keys a POST helper takes its JSON body under. ``payload`` is the SDK's
# ``client._post``; ``json`` is httpx/requests/aiohttp.
_POST_BODY_KEYWORDS = ("payload", "json", "data", "body")
_MAX_RESOLVE_DEPTH = 6


class _LoopBindings(_Bindings):
    """``_Bindings`` that also binds a ``for`` target to "an element of" its iterable.

    The element is recorded as ``iterable[0]``, a synthetic subscript, so the
    resolver treats ``for a in artifacts`` the same as ``artifacts[0]``.
    """

    def _record(self, node: ast.AST, scope: ast.AST) -> None:
        super()._record(node, scope)
        if isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.target, ast.Name):
            element = ast.Subscript(value=node.iter, slice=ast.Constant(0), ctx=ast.Load())
            self._scopes[scope].setdefault(node.target.id, []).append(element)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, (ast.Tuple, ast.List)):
                    self._record_unpacking(target, node.value, scope)

    def _record_unpacking(self, target: ast.AST, value: ast.AST, scope: ast.AST) -> None:
        """``a, b = x, y`` binds pairwise; ``a, b = f()`` binds each name to ``f()``."""
        pairwise = isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts)
        for i, elt in enumerate(target.elts):
            bound = value.elts[i] if pairwise else value
            if isinstance(elt, ast.Name):
                self._scopes[scope].setdefault(elt.id, []).append(bound)
            elif isinstance(elt, (ast.Tuple, ast.List)):
                self._record_unpacking(elt, bound, scope)


def _is_core_artifact_kind(node: ast.AST) -> bool:
    """True for ``"CoreArtifact"``, a ``CoreArtifact`` name, or ``x.CoreArtifact``."""
    if isinstance(node, ast.Constant):
        return node.value == "CoreArtifact"
    if isinstance(node, ast.Name):
        return node.id == "CoreArtifact"
    if isinstance(node, ast.Attribute):
        return node.attr == "CoreArtifact"
    return False


def _is_core_artifact_read(call: ast.AST) -> bool:
    """True for a client read whose ``kind`` is ``CoreArtifact``."""
    if not isinstance(call, ast.Call):
        return False
    if _call_name(call) not in ("get", "filters", "all"):
        return False
    for kw in call.keywords:
        if kw.arg == "kind" and _is_core_artifact_kind(kw.value):
            return True
    return bool(call.args) and _is_core_artifact_kind(call.args[0])


def _is_target_id(node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 0) -> bool:
    if depth > _MAX_RESOLVE_DEPTH or not isinstance(node, ast.Name):
        return False
    sources = binds.resolve(node.id, scope)
    if not sources:
        return node.id == "target_id"
    return all(_is_target_id(value, binds, scope, depth + 1) for value in sources)


def _targets_requested_object(call: ast.Call, binds: _Bindings, scope: ast.AST | None) -> bool:
    for kw in call.keywords:
        if kw.arg == "object__ids" and isinstance(kw.value, (ast.List, ast.Tuple)):
            return len(kw.value.elts) == 1 and _is_target_id(kw.value.elts[0], binds, scope)
    return False


def _is_artifact_source(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 0,
    *, targeted: bool = False,
) -> bool:
    """True if ``node`` evaluates to a ``CoreArtifact`` node or a list of them.

    Follows local names, ``x[0]`` and ``for`` targets, the wrappers in
    ``_COLLECTION_WRAPPERS``, and the return values of a function defined in
    the same file. ``artifact.object`` is the *target*, not an artifact, so an
    attribute access never counts. With ``targeted``, the source must also
    restrict artifacts to the helper's requested object.
    """
    if depth > _MAX_RESOLVE_DEPTH:
        return False
    node = _unwrap(node)
    def follows(value: ast.AST, owner: ast.AST | None = scope, view: _Bindings = binds) -> bool:
        return _is_artifact_source(value, view, owner, depth + 1, targeted=targeted)

    if isinstance(node, ast.Call) and _is_core_artifact_read(node):
        return not targeted or _targets_requested_object(node, binds, scope)
    if isinstance(node, ast.Subscript):
        return follows(node.value)
    if isinstance(node, ast.Name):
        if targeted and isinstance(binds, _CompBindings) and node.id in binds.filtered_targets:
            return _is_artifact_source(node, binds, scope, depth, targeted=False)
        bound = [b for b in binds.resolve(node.id, scope) if not _is_empty_value(b)]
        return bool(bound) and all(follows(b, binds.scope_of(b) or scope) for b in bound)
    if isinstance(node, ast.Call):
        name = _call_name(node)
        if name in (*_COLLECTION_WRAPPERS, "next", "iter") and node.args:
            if name == "next" and any(not _is_empty_value(arg) for arg in node.args[1:]):
                return False
            return follows(node.args[0])
        returns = binds.returns_of(name) if isinstance(node.func, ast.Name) else []
        values = [r for r in returns if not _is_empty_value(r)]
        return bool(values) and all(follows(r, binds.scope_of(r)) for r in values)
    if isinstance(node, (ast.ListComp, ast.GeneratorExp)):
        return follows(node.elt, view=_comp_scope(node, binds))
    if isinstance(node, ast.IfExp):
        branches = [b for b in (node.body, node.orelse) if not _is_empty_value(b)]
        return bool(branches) and all(follows(b) for b in branches)
    return False


def _is_empty_value(node: ast.AST) -> bool:
    """``None``, ``[]``, ``()`` — the "no artifact yet" branch of a lookup."""
    node = _unwrap(node)
    if isinstance(node, ast.Constant):
        return node.value is None
    return isinstance(node, (ast.List, ast.Tuple)) and not node.elts


class _CompBindings(_Bindings):
    """A view of ``_Bindings`` with a comprehension's targets bound on top."""

    def __init__(self, outer: _Bindings, comp: ast.AST) -> None:  # noqa: D107
        self.__dict__.update(outer.__dict__)
        self._extra: dict[str, ast.AST] = {}
        self.filtered_targets: set[str] = set()
        for gen in getattr(comp, "generators", []):
            if isinstance(gen.target, ast.Name):
                self._extra[gen.target.id] = ast.Subscript(
                    value=gen.iter, slice=ast.Constant(0), ctx=ast.Load()
                )
                scope = outer.scope_of(comp)
                if any(self._filters_object(test, gen.target.id, outer, scope) for test in gen.ifs):
                    self.filtered_targets.add(gen.target.id)

    @staticmethod
    def _filters_object(test: ast.AST, name: str, binds: _Bindings, scope: ast.AST | None) -> bool:
        if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
            return any(_CompBindings._filters_object(part, name, binds, scope) for part in test.values)
        if not isinstance(test, ast.Compare) or len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
            return False
        left, right = test.left, test.comparators[0]
        fields = {f"{name}.object.id", f"{name}.object.peer.id"}
        return any(
            ast.unparse(field) in fields and _is_target_id(value, binds, scope)
            for field, value in ((left, right), (right, left))
        )

    def resolve(self, name: str, scope: ast.AST | None) -> list[ast.AST]:
        if name in self._extra:
            return [self._extra[name]]
        return super().resolve(name, scope)

    def scope_of(self, node: ast.AST) -> ast.AST | None:
        return super().scope_of(node)


def _comp_scope(comp: ast.AST, binds: _Bindings) -> _Bindings:
    return _CompBindings(binds, comp)


def _is_artifact_id(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 0
) -> bool:
    """True if ``node`` is the ``.id`` of a ``CoreArtifact`` node.

    ``artifact.object.id`` and ``artifact.object.peer.id`` are the target's
    ID, which the server's ``limit`` filter never matches, so the ``.id`` has
    to sit directly on the artifact.
    """
    if depth > _MAX_RESOLVE_DEPTH:
        return False
    node = _unwrap(node)
    if isinstance(node, ast.Attribute) and node.attr == "id":
        return _is_artifact_source(node.value, binds, scope, depth + 1, targeted=True)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str":
        return len(node.args) == 1 and _is_artifact_id(node.args[0], binds, scope, depth + 1)
    if isinstance(node, ast.IfExp):
        return all(_is_artifact_id(b, binds, scope, depth + 1) for b in (node.body, node.orelse))
    if isinstance(node, ast.Name):
        bound = [b for b in binds.resolve(node.id, scope) if not _is_empty_value(b)]
        return bool(bound) and all(
            _is_artifact_id(b, binds, binds.scope_of(b) or scope, depth + 1)
            for b in bound
        )
    return False


def _node_id_elements(
    value: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 0
) -> list[tuple[ast.AST, _Bindings]] | None:
    """The ID expressions a ``nodes`` value sends, or ``None`` if unreadable.

    An empty list is ``[]``. A conditional ``[a.id] if a else []`` yields the
    elements of both branches. A comprehension yields its element expression,
    resolved with its loop variable bound.
    """
    if depth > _MAX_RESOLVE_DEPTH:
        return None
    value = _unwrap(value)
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return [(e, binds) for e in value.elts]
    if isinstance(value, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
        return [(value.elt, _comp_scope(value, binds))]
    if isinstance(value, ast.IfExp):
        out: list[tuple[ast.AST, _Bindings]] = []
        for taken, branch in ((True, value.body), (False, value.orelse)):
            got = _node_id_elements(branch, binds, scope, depth + 1)
            if got is None or (
                not got and not _when_artifact_missing(value.test, binds, scope, branch=taken)
            ):
                return None
            out.extend(got)
        return out
    if isinstance(value, ast.Call) and _call_name(value) in _COLLECTION_WRAPPERS and value.args:
        return _node_id_elements(value.args[0], binds, scope, depth + 1)
    if isinstance(value, ast.Name):
        bound = binds.resolve(value.id, scope)
        if not bound:
            return None
        out = []
        for b in bound:
            got = _node_id_elements(b, binds, binds.scope_of(b) or scope, depth + 1)
            if got is None:
                return None
            out.extend(got)
        return out
    if isinstance(value, ast.Constant) and value.value is None:
        return []
    return None


def _dict_nodes_value(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 0
) -> tuple[bool, list[ast.AST]]:
    """Resolve a request body to a dict and return ``(readable, nodes values)``.

    ``readable`` is False when the body is not a dict this check can see. An
    empty values list means the dict has no ``nodes`` key: the request
    regenerates the whole definition.
    """
    if depth > _MAX_RESOLVE_DEPTH:
        return False, []
    node = _unwrap(node)
    if isinstance(node, ast.Dict):
        values = [
            v
            for k, v in zip(node.keys, node.values)
            if isinstance(k, ast.Constant) and k.value == "nodes"
        ]
        return True, values
    if isinstance(node, ast.Call) and _call_name(node) == "dict" and not node.args:
        return True, [kw.value for kw in node.keywords if kw.arg == "nodes"]
    if isinstance(node, ast.IfExp):
        branches = [_dict_nodes_value(b, binds, scope, depth + 1) for b in (node.body, node.orelse)]
        if not all(ok and len(values) <= 1 for ok, values in branches):
            return False, []
        body, otherwise = [values[0] if values else ast.List(elts=[]) for _, values in branches]
        return True, [ast.IfExp(test=node.test, body=body, orelse=otherwise)]
    if isinstance(node, ast.Name):
        bound = binds.resolve(node.id, scope)
        if not bound:
            return False, []
        values: list[ast.AST] = []
        for b in bound:
            ok, got = _dict_nodes_value(b, binds, binds.scope_of(b) or scope, depth + 1)
            if not ok:
                return False, []
            values.extend(got)
        values.extend(_subscript_assignments(node.id, binds, scope))
        return True, values
    return False, []


def _subscript_assignments(name: str, binds: _Bindings, scope: ast.AST | None) -> list[ast.AST]:
    """Values written as ``name["nodes"] = ...`` in ``scope``."""
    if scope is None:
        return []
    out: list[ast.AST] = []
    for node in ast.walk(scope):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if (
                isinstance(target, ast.Subscript)
                and isinstance(target.value, ast.Name)
                and target.value.id == name
                and isinstance(target.slice, ast.Constant)
                and target.slice.value == "nodes"
            ):
                out.append(node.value)
    return out


def _generate_requests(
    tree: ast.Module, py_raw: str
) -> list[tuple[ast.Call, list[ast.AST] | None]]:
    """Every regeneration request with the ``nodes`` values it sends.

    The second element is ``None`` when the body cannot be read, ``[]`` when
    the request sends no ``nodes`` (whole definition), else the values bound
    to ``nodes``. Covers a POST to ``/api/artifact/generate`` and the SDK's
    ``CoreArtifactDefinition.generate(nodes=...)``.
    """
    binds = _LoopBindings(tree)
    requests: list[tuple[ast.Call, list[ast.AST] | None]] = []
    file_names_path = _ARTIFACT_GENERATE_PATH in py_raw
    for call in _iter_calls(tree):
        func = call.func
        if not isinstance(func, ast.Attribute):
            continue
        scope = binds.scope_of(call)
        if func.attr == "generate":
            values = [kw.value for kw in call.keywords if kw.arg == "nodes"]
            if not values and call.args:
                values = [call.args[0]]
            requests.append((call, values))
            continue
        if not _is_post_like_method(func.attr):
            continue
        url_nodes = list(call.args[:1]) + [
            kw.value for kw in call.keywords if kw.arg in ("url", "path", "endpoint")
        ]
        direct = any(_string_contains(u, _ARTIFACT_GENERATE_PATH) for u in url_nodes)
        if not (direct or file_names_path):
            continue
        bodies = [kw.value for kw in call.keywords if kw.arg in _POST_BODY_KEYWORDS]
        if not bodies and len(call.args) > 1:
            bodies = [call.args[1]]
        if not bodies:
            requests.append((call, []))
            continue
        readable, values = _dict_nodes_value(bodies[0], binds, scope)
        requests.append((call, values if readable else None))
    return requests


def _when_artifact_missing(
    test: ast.AST, binds: _Bindings, scope: ast.AST | None, *, branch: bool
) -> bool:
    """Whether this branch is the false or None result of an artifact lookup."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return _when_artifact_missing(test.operand, binds, scope, branch=not branch)
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        op = test.ops[0]
        left, right = test.left, test.comparators[0]
        if isinstance(left, ast.Constant):
            left, right = right, left
        if (
            isinstance(left, ast.Call) and _call_name(left) == "len" and len(left.args) == 1
            and isinstance(right, ast.Constant) and type(right.value) is int and right.value == 0
        ):
            return (
                isinstance(op, ast.Eq if branch else ast.NotEq)
                and _is_artifact_source(left.args[0], binds, scope, targeted=True)
            )
        if isinstance(left, ast.Constant) and left.value is None:
            left, right = right, left
        return (
            isinstance(right, ast.Constant)
            and right.value is None
            and (
                (branch and isinstance(op, ast.Is))
                or (not branch and isinstance(op, ast.IsNot))
            )
            and _is_artifact_source(left, binds, scope, targeted=True)
        )
    return not branch and _is_artifact_source(test, binds, scope, targeted=True)


def _request_on_missing_artifact_path(call: ast.Call, binds: _Bindings) -> bool:
    scope = binds.scope_of(call)
    child: ast.AST = call
    while (parent := binds.parent_of(child)) is not None and parent is not scope:
        if isinstance(parent, ast.If) and child in (*parent.body, *parent.orelse):
            if _when_artifact_missing(
                parent.test, binds, scope, branch=child in parent.body
            ):
                return True
        child = parent
    return False


def check_generate_nodes_are_artifact_ids(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """A single-target regen must send the target's *artifact* ID in ``nodes``.

    ``POST /api/artifact/generate/<def-id>`` passes ``nodes`` to the server's
    ``limit`` filter, which matches existing artifact IDs. A target node's ID
    matches nothing, so the request returns 200 and renders nothing. Every
    ID the answer sends has to be ``.id`` of a ``CoreArtifact`` node it read
    (``client.get``/``client.filters`` with ``kind="CoreArtifact"``) and restricted
    to the requested target. An empty
    ``nodes`` is allowed on the "no artifact yet" branch. An answer that only
    ever sends no ``nodes`` regenerates the whole definition and fails.

    Known shapes not followed: an ID passed through a function parameter, an
    artifact read through raw GraphQL, and IDs collected with ``.append``.
    """
    if tree is None:
        return False, "No Python source to inspect"
    requests = _generate_requests(tree, py_raw)
    if not requests:
        return (
            False,
            "No regeneration request (POST /api/artifact/generate or .generate()) found",
        )
    binds = _LoopBindings(tree)
    selects_artifact = False
    for call, values in requests:
        if values is None:
            return False, "Cannot read the request body of a regeneration request"
        scope = binds.scope_of(call)
        sends_artifact_id = False
        for value in values:
            elements = _node_id_elements(value, binds, scope)
            if elements is None:
                return False, "Cannot read the `nodes` value of a regeneration request"
            for element, ebinds in elements:
                if not _is_artifact_id(element, ebinds, scope):
                    return False, (
                        "`nodes` sends an ID that is not a CoreArtifact's .id for the requested target "
                        f"(`{ast.unparse(element)}`); the endpoint filters on "
                        "artifact IDs, so a target ID regenerates nothing"
                    )
                sends_artifact_id = True
        if not sends_artifact_id and not _request_on_missing_artifact_path(call, binds):
            return False, (
                "A request without artifact IDs regenerates the whole definition "
                "outside the no-artifact fallback"
            )
        selects_artifact |= sends_artifact_id
    if not selects_artifact:
        return False, (
            "No request sends the target's artifact ID in `nodes`; the request "
            "regenerates the whole definition instead of the one target"
        )
    return True, "Every ID sent in `nodes` is a CoreArtifact's .id for the requested target"


def _mentions_storage_marker(node: ast.AST) -> bool:
    """True if ``node`` reads ``storage_id`` or ``checksum`` (attribute or key)."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr in ("storage_id", "checksum"):
            return True
        if (
            isinstance(sub, ast.Subscript)
            and isinstance(sub.slice, ast.Constant)
            and sub.slice.value in ("storage_id", "checksum")
        ):
            return True
    return False


def _reads_storage_marker(
    node: ast.AST, binds: _Bindings, scope: ast.AST | None, depth: int = 0
) -> bool:
    """``_mentions_storage_marker``, following local names it uses."""
    if depth > _MAX_RESOLVE_DEPTH:
        return False
    if _mentions_storage_marker(node):
        return True
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            for b in binds.resolve(sub.id, scope):
                if _reads_storage_marker(b, binds, binds.scope_of(b) or scope, depth + 1):
                    return True
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
            for r in binds.returns_of(sub.func.id):
                if _reads_storage_marker(r, binds, binds.scope_of(r), depth + 1):
                    return True
    return False


class _PredicateBindings(_Bindings):
    """Use a simple predicate's call arguments when tracing its return test."""

    def __init__(  # noqa: D107
        self, outer: _Bindings, scope: ast.AST, call: ast.Call, arguments: dict[str, ast.AST]
    ) -> None:
        self.__dict__.update(outer.__dict__)
        self._predicate_scope = scope
        self._arguments = arguments
        self.caller = outer
        self.call_line = call.lineno

    def resolve(self, name: str, scope: ast.AST | None) -> list[ast.AST]:
        if scope is self._predicate_scope and name in self._arguments:
            return [self._arguments[name]]
        return self.caller.resolve(name, scope)


def _predicate_return(
    call: ast.Call, binds: _Bindings
) -> tuple[ast.AST, _Bindings] | None:
    if not isinstance(call.func, ast.Name):
        return None
    funcs = binds._functions.get(call.func.id, [])
    if len(funcs) != 1:
        return None
    func = funcs[0]
    if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) or func.decorator_list:
        return None
    body = func.body
    if ast.get_docstring(func) is not None:
        body = body[1:]
    if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
        return None
    names = [arg.arg for arg in (*func.args.posonlyargs, *func.args.args)]
    arguments = dict(zip(names, call.args))
    arguments.update({kw.arg: kw.value for kw in call.keywords if kw.arg in names})
    if len(call.args) + len(call.keywords) != len(names) or set(arguments) != set(names):
        return None
    return body[0].value, _PredicateBindings(binds, func, call, arguments)


class _StorageBindings(_LoopBindings):
    """Track regeneration request positions in the helper under test."""

    def __init__(self, tree: ast.Module, helper: ast.AST, py_raw: str) -> None:  # noqa: D107
        super().__init__(tree)
        requests = [
            call for call, _ in _generate_requests(tree, py_raw) if self.scope_of(call) is helper
        ]
        self.request_line = min((call.lineno for call in requests), default=None)
        self.request_end = max(
            ((call.end_lineno, call.end_col_offset) for call in requests),
            default=None,
        )


def _marker_phases(
    expr: ast.AST, binds: _Bindings, scope: ast.AST | None, request_line: int, depth: int = 0
) -> set[bool]:
    """Identify marker reads made before (True) or after (False) the request."""
    if depth > _MAX_RESOLVE_DEPTH:
        return set()
    if _mentions_storage_marker(expr):
        line = getattr(expr, "lineno", None)
        if isinstance(binds, _PredicateBindings) and scope is binds._predicate_scope:
            line = binds.call_line
        return {line < request_line} if line is not None else set()
    phases = set()
    for sub in ast.walk(expr):
        if isinstance(sub, ast.Name):
            for value in binds.resolve(sub.id, scope):
                phases.update(_marker_phases(value, binds, binds.scope_of(value) or scope, request_line, depth + 1))
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
            if any(_reads_storage_marker(value, binds, binds.scope_of(value)) for value in binds.returns_of(sub.func.id)):
                phases.add(sub.lineno < request_line)
    return phases


def _is_clock_read(expr: ast.AST) -> bool:
    return isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and (
        expr.func.attr in {"time", "monotonic"}
        and not expr.args and not expr.keywords
    )


def _is_positive_duration(expr: ast.AST, binds: _Bindings, scope: ast.AST | None) -> bool:
    values = binds.resolve(expr.id, scope) if isinstance(expr, ast.Name) else [expr]
    return bool(values) and all(
        isinstance(value, ast.Constant)
        and type(value.value) in (int, float)
        and 0 < value.value < 60
        for value in values
    )


def _is_grace_comparison(
    before: ast.AST, after: ast.AST, op: ast.cmpop, binds: _Bindings,
    scope: ast.AST | None, *, branch: bool,
) -> bool:
    request_end = getattr(binds, "request_end", None)
    if request_end is None:
        return False

    # Normalize to elapsed >= duration (including equivalent inverse guards).
    if isinstance(op, (ast.Lt, ast.LtE) if branch else (ast.Gt, ast.GtE)):
        before, after = after, before
    elif not isinstance(op, (ast.Gt, ast.GtE) if branch else (ast.Lt, ast.LtE)):
        return False

    elapsed = binds.resolve(before.id, scope) if isinstance(before, ast.Name) else [before]
    if not elapsed or not _is_positive_duration(after, binds, scope):
        return False
    for value in elapsed:
        if not isinstance(value, ast.BinOp) or not isinstance(value.op, ast.Sub):
            return False
        if not _is_clock_read(value.left) or not isinstance(value.right, ast.Name):
            return False
        start = binds.resolve(value.right.id, binds.scope_of(value) or scope)
        if not start or not all(
            _is_clock_read(read)
            and ast.unparse(read) == ast.unparse(value.left)
            and (read.lineno, read.col_offset) >= request_end
            for read in start
        ):
            return False
    return True


# The first flag guarantees a changed marker or elapsed grace. The second
# records whether the predicate can gate completion on a marker comparison.
_Guard = tuple[bool, bool]
_NO_GUARD = (False, False)


def _completion_guard(  # noqa: PLR0911
    expr: ast.AST, binds: _Bindings, scope: ast.AST | None, *, branch: bool, depth: int = 0
) -> _Guard:
    if depth > _MAX_RESOLVE_DEPTH + 4:
        return _NO_GUARD

    def trace(value: ast.AST, taken: bool = branch, view: _Bindings = binds) -> _Guard:
        return _completion_guard(value, view, view.scope_of(value) or scope, branch=taken, depth=depth + 1)

    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return trace(expr.operand, not branch)
    if isinstance(expr, ast.BoolOp):
        guards = [trace(value) for value in expr.values]
        # A true AND or false OR needs every operand in that direction.
        combine = any if isinstance(expr.op, ast.And) == branch else all
        safe = combine(safe for safe, _ in guards)
        return safe, safe and any(edge and marker for edge, marker in guards)
    if isinstance(expr, ast.Name):
        values = binds.resolve(expr.id, scope)
        # A helper parameter can have the same spelling as its argument.
        if isinstance(binds, _PredicateBindings) and scope is binds._predicate_scope and expr.id in binds._arguments:
            return trace(binds._arguments[expr.id], view=binds.caller)
        guards = [trace(value) for value in values]
        if guards:
            return all(safe for safe, _ in guards), all(marker for _, marker in guards)
        return _NO_GUARD
    if isinstance(expr, ast.Call) and (predicate := _predicate_return(expr, binds)):
        value, view = predicate
        return trace(value, view=view)
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1:
        op = expr.ops[0]
        older, newer = expr.left, expr.comparators[0]
        change_ops = (ast.NotEq, ast.NotIn) if branch else (ast.Eq, ast.In)
        request_line = getattr(binds, "request_line", None)
        changed = False
        if isinstance(op, change_ops) and request_line is not None:
            left = _marker_phases(older, binds, scope, request_line)
            right = _marker_phases(newer, binds, scope, request_line)
            changed = (left, right) in (({True}, {False}), ({False}, {True}))
        return changed or _is_grace_comparison(older, newer, op, binds, scope, branch=branch), changed
    return _NO_GUARD


def _extend_guard(guard: _Guard, test: ast.AST, branch: bool, binds: _Bindings) -> _Guard:
    safe, marker = _completion_guard(test, binds, binds.scope_of(test), branch=branch)
    return guard[0] or safe, guard[1] or marker


# A statement may pass control to the next statement or leave its current
# suite. Track each possible outcome without evaluating answer source.
_Outcome = tuple[str, _Guard]


def _polling_paths(
    statements: list[ast.stmt], guards: set[_Guard], binds: _Bindings
) -> set[_Outcome]:
    exits: set[_Outcome] = set()
    for stmt in statements:
        outcomes = {
            outcome for guard in guards for outcome in _polling_step(stmt, guard, binds)
        }
        exits.update((kind, guard) for kind, guard in outcomes if kind != "next")
        guards = {guard for kind, guard in outcomes if kind == "next"}
        if not guards:
            break
    return exits | {("next", guard) for guard in guards}


def _test_paths(test: ast.AST, guard: _Guard, binds: _Bindings) -> dict[bool, _Guard]:
    if isinstance(test, ast.Constant):
        return {bool(test.value): guard}
    return {branch: _extend_guard(guard, test, branch, binds) for branch in (True, False)}


def _return_paths(value: ast.AST | None, guard: _Guard, binds: _Bindings) -> set[_Outcome]:
    if isinstance(value, ast.IfExp):
        return {
            outcome
            for branch, edge in _test_paths(value.test, guard, binds).items()
            for outcome in _return_paths(value.body if branch else value.orelse, edge, binds)
        }
    if value is None or isinstance(value, ast.Constant) and value.value is None:
        return set()
    return {("return", guard)}


def _polling_step(stmt: ast.stmt, guard: _Guard, binds: _Bindings) -> set[_Outcome]:  # noqa: PLR0911
    if isinstance(stmt, ast.If):
        return {
            outcome
            for branch, edge in _test_paths(stmt.test, guard, binds).items()
            for outcome in _polling_paths(stmt.body if branch else stmt.orelse, {edge}, binds)
        }
    if isinstance(stmt, (ast.While, ast.For, ast.AsyncFor)):
        edges = _test_paths(stmt.test, guard, binds) if isinstance(stmt, ast.While) else {
            True: guard, False: guard,
        }
        paths = _polling_paths(stmt.body, {edges[True]}, binds) if True in edges else set()
        exits = _polling_paths(stmt.orelse, {edges[False]}, binds) if False in edges else set()
        return exits | {
            ("next" if kind == "break" else kind, edge)
            for kind, edge in paths if kind in {"return", "break"}
        }
    if isinstance(stmt, ast.Return):
        return _return_paths(stmt.value, guard, binds)
    if isinstance(stmt, ast.Break):
        return {("break", guard)}
    if isinstance(stmt, ast.Continue):
        return {("continue", guard)}
    if isinstance(stmt, ast.Raise):
        return set()
    if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and any(
        isinstance(node, (ast.Return, ast.Break, ast.Continue)) for node in ast.walk(stmt)
    ):
        # Unsupported compound statements with exits cannot establish a guard.
        return {("return", _NO_GUARD)}
    return {("next", guard)}


def check_regen_compares_storage_id(
    tree: ast.Module | None = None, py_raw: str = "", **_: Any
) -> tuple[bool, str]:
    """Require every completion path to wait for a changed marker or grace.

    An existing artifact can stay Ready while its re-render is still queued.
    Verify that each artifact return requires a changed storage_id/checksum
    or a positive clock-based grace period started after the request, and
    that at least one path uses the marker comparison. Inspect the helper
    the eval asks the answer to fix.
    """
    if tree is None:
        return False, "No Python source to inspect"
    helpers = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "regenerate_target_and_wait"
    ]
    paths = [
        guard for helper in helpers
        for kind, guard in _polling_paths(
            helper.body, {_NO_GUARD}, _StorageBindings(tree, helper, py_raw)
        )
        if kind == "return"
    ]
    if paths and all(safe for safe, _ in paths) and any(marker for _, marker in paths):
        return True, "Every success path requires a changed storage_id/checksum or elapsed post-request grace"
    return False, (
        "Every success path must wait for a changed storage_id/checksum or elapsed post-request grace "
        "and the helper must compare against a marker read before the request"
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


CHECKS: dict[str, Any] = {
    "query-uses-inline-fragments-for-location": check_query_uses_inline_fragments_for_location,
    "query-no-direct-field-on-union-location": check_query_no_direct_field_on_union_location,
    "posts-artifact-generate-endpoint": check_posts_artifact_generate_endpoint,
    "has-polling-loop": check_has_polling_loop,
    "polls-coreartifact-after-post": check_polls_coreartifact_after_post,
    "artifact-poll-requires-body-ready": check_artifact_poll_requires_body_ready,
    "generate-nodes-are-artifact-ids": check_generate_nodes_are_artifact_ids,
    "regen-compares-storage-id": check_regen_compares_storage_id,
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
        ``"py"``, ``"md"``, ``"yml"``. Each check function declares which
        input it needs via ``**kwargs``.

    Returns skillgrade JSON ``{"score", "details", "checks"}``.
    Raises ``KeyError`` if any check name is unknown.
    """
    gql_text = load_output_gql(output_paths.get("gql", Path("output.gql")))
    tree, py_raw = load_output_py(output_paths.get("py", Path("output.py")))
    md_text = load_output_md(output_paths.get("md", Path("output.md")))
    yml_doc = load_output_yaml(output_paths.get("yml", Path("output.yml")))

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
