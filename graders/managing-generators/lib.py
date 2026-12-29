"""Shared grader library for infrahub-managing-generators evaluations.

This library backs three grader families that share one ``run_checks`` entry
point, dispatched by the output file's suffix:

* **AST / relationship checks** (relationship references, multi-peer add,
  natural-key preflight) parse a Python source file the model produced as
  ``output.py``. Some expressions cannot be resolved from AST alone —
  variable references, function-call results — and the check functions treat
  those as "indeterminate" (passing) rather than failing. The checks fail
  only on shapes that are demonstrably wrong: bare string literals where a
  dict reference is required, over-packed list literals, list literals passed
  to ``.add()``. These checks take ``(tree, raw_text=...)``.

* **from_graphql hydration checks** parse a Markdown file (``output.md``)
  that carries the refactored generator and the updated cascade query as
  fenced ``python`` / ``graphql`` blocks. They verify the loop body does zero
  re-fetches (``InfrahubNode.from_graphql`` instead of ``self.client.get``)
  and that the query was extended with ``__typename``. These checks take a
  single ``output`` dict.

* **watch.files checks** parse an ``.infrahub.yml`` manifest (``output.yml``)
  and inspect the ``generator_definitions`` entries: whether each declares a
  ``watch`` block at all, whether it is the object form, and whether it names
  every first-party dependency the Generator imports. These checks take the
  parsed mapping as a single ``output`` dict.

Usage (in a per-task grader script)::

    from pathlib import Path
    from lib import run_checks

    # AST family — output.py
    result = run_checks(
        ["relationship-hfid-form-correct", "no-bare-string-relationship"],
        Path("output.py"),
    )

    # from_graphql family — output.md
    result = run_checks(
        ["imports-infrahub-node", "uses-from-graphql"],
        Path("output.md"),
    )
    print(result)  # {"score": 0.67, "details": "...", "checks": [...]}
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


_PY_FENCE = re.compile(
    r"^```(?:python|py)\s*\n(.*?)^```",
    re.MULTILINE | re.DOTALL,
)
_GQL_FENCE = re.compile(
    r"^```(?:graphql|gql)\s*\n(.*?)^```",
    re.MULTILINE | re.DOTALL,
)
_YAML_FENCE = re.compile(
    r"^```(?:yaml|yml)\s*\n(.*?)^```",
    re.MULTILINE | re.DOTALL,
)


def load_output(path: Path) -> dict[str, str]:
    """Load the model's output.md and return its fenced blocks.

    Returns a dict with keys ``python``, ``python_all``, ``graphql``,
    ``yaml``, ``raw``. Missing blocks resolve to empty strings; ``raw`` is
    always the full file content (or "" if unreadable).

    ``python`` is the first ``python`` fence. ``python_all`` is every
    ``python`` fence that parses on its own, concatenated: an answer that
    presents a WRONG/RIGHT contrast, or splits the generator across two
    fences, must be graded on all of it rather than on whichever block
    happened to come first. Blocks that do not parse are dropped so one
    pseudo-code snippet cannot make the whole concatenation unparseable.
    """
    empty = {"python": "", "python_all": "", "graphql": "", "yaml": "", "raw": ""}
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return empty

    py_blocks = [m.group(1) for m in _PY_FENCE.finditer(raw)]
    parseable = [b for b in py_blocks if _parse_python(b) is not None]
    gql = _GQL_FENCE.search(raw)
    yaml_blocks = [m.group(1) for m in _YAML_FENCE.finditer(raw)]
    return {
        "python": py_blocks[0] if py_blocks else "",
        "python_all": "\n\n".join(parseable),
        "graphql": gql.group(1) if gql else "",
        "yaml": "\n".join(yaml_blocks),
        "raw": raw,
    }


# ---------------------------------------------------------------------------
# AST helpers (relationship / multi-peer / preflight family)
# ---------------------------------------------------------------------------


def _iter_calls(tree: ast.Module) -> Iterator[ast.Call]:
    """Yield every ``ast.Call`` node anywhere in the tree."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            yield node


def _is_self_client_method(call: ast.Call, method: str) -> bool:
    """True if ``call.func`` is ``self.client.<method>``."""
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr != method:
        return False
    if not isinstance(func.value, ast.Attribute) or func.value.attr != "client":
        return False
    if not isinstance(func.value.value, ast.Name) or func.value.value.id != "self":
        return False
    return True


def find_client_create_calls(tree: ast.Module) -> list[ast.Call]:
    """Return all ``self.client.create(...)`` call sites."""
    if tree is None:
        return []
    return [c for c in _iter_calls(tree) if _is_self_client_method(c, "create")]


def find_client_get_calls(tree: ast.Module) -> list[ast.Call]:
    """Return all ``self.client.get(...)`` call sites."""
    if tree is None:
        return []
    return [c for c in _iter_calls(tree) if _is_self_client_method(c, "get")]


def find_relationship_add_calls(tree: ast.Module) -> list[ast.Call]:
    """Return all ``<expr>.add(...)`` call sites.

    Does not filter by attribute path (``.members``, ``.peers``, etc.) —
    the check functions decide whether to narrow further.
    """
    if tree is None:
        return []
    return [
        c for c in _iter_calls(tree)
        if isinstance(c.func, ast.Attribute) and c.func.attr == "add"
    ]


def find_add_relationships_calls(tree: ast.Module) -> list[ast.Call]:
    """Return all ``<expr>.add_relationships(...)`` call sites.

    The SDK method (present since infrahub-sdk v1.0.0, unchanged in shape;
    ``infrahub_sdk/node/node.py:1544`` at v1.23.2) issues a server-side
    RelationshipAdd naming only its own peers, so it does not overwrite
    peers another writer added.
    """
    if tree is None:
        return []
    return [
        c for c in _iter_calls(tree)
        if isinstance(c.func, ast.Attribute) and c.func.attr == "add_relationships"
    ]


def get_kwarg(call: ast.Call, name: str) -> ast.AST | None:
    """Return the value node for keyword argument ``name``, or None."""
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


def get_data_dict_items(call: ast.Call) -> dict[str, ast.AST]:
    """If ``data=`` is a dict literal, return ``{key_str: value_ast}``.

    Returns ``{}`` if ``data`` is missing or not a literal dict.
    Non-string keys in the dict literal are skipped silently.
    """
    data = get_kwarg(call, "data")
    if not isinstance(data, ast.Dict):
        return {}
    items: dict[str, ast.AST] = {}
    for k, v in zip(data.keys, data.values):
        if isinstance(k, ast.Constant) and isinstance(k.value, str):
            items[k.value] = v
    return items


def is_hfid_dict(node: ast.AST) -> tuple[bool, list[ast.AST] | None]:
    """True if ``node`` is ``{"hfid": [...]}`` with a list value.

    Returns ``(True, [element_ast_nodes])`` on match, else
    ``(False, None)``.
    """
    if not isinstance(node, ast.Dict):
        return False, None
    for k, v in zip(node.keys, node.values):
        if isinstance(k, ast.Constant) and k.value == "hfid":
            if isinstance(v, ast.List):
                return True, list(v.elts)
            return False, None
    return False, None


def is_id_dict(node: ast.AST) -> bool:
    """True if ``node`` is ``{"id": <expr>}``."""
    if not isinstance(node, ast.Dict):
        return False
    for k in node.keys:
        if isinstance(k, ast.Constant) and k.value == "id":
            return True
    return False


def is_bare_string(node: ast.AST) -> bool:
    """True if ``node`` is a bare string constant ``ast.Constant(value=str)``."""
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def is_name_or_attribute(node: ast.AST) -> bool:
    """True if ``node`` is a Name or Attribute reference (likely an SDK obj)."""
    return isinstance(node, (ast.Name, ast.Attribute))


# ---------------------------------------------------------------------------
# AST helpers (from_graphql hydration family)
# ---------------------------------------------------------------------------


def _parse_python(source: str) -> ast.Module | None:
    if not source.strip():
        return None
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def _imports_infrahub_node(tree: ast.Module) -> bool:
    """True if `InfrahubNode` is imported (any infrahub_sdk path)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.startswith("infrahub_sdk"):
                if any(alias.name == "InfrahubNode" for alias in node.names):
                    return True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name and "InfrahubNode" in alias.name:
                    return True
    return False


def _from_graphql_calls(tree: ast.Module) -> list[ast.Call]:
    """Return every `InfrahubNode.from_graphql(...)` call in the tree."""
    out: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr != "from_graphql":
            continue
        # Match `InfrahubNode.from_graphql` (Name) or `<x>.InfrahubNode.from_graphql`
        if isinstance(func.value, ast.Name) and func.value.id == "InfrahubNode":
            out.append(node)
        elif isinstance(func.value, ast.Attribute) and func.value.attr == "InfrahubNode":
            out.append(node)
    return out


def _client_get_calls(tree: ast.Module) -> list[ast.Call]:
    """Return every `self.client.get(...)` call in the tree."""
    out: list[ast.Call] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "get"):
            continue
        val = func.value
        if not (isinstance(val, ast.Attribute) and val.attr == "client"):
            continue
        inner = val.value
        if isinstance(inner, ast.Name) and inner.id == "self":
            out.append(node)
    return out


def _node_within(child: ast.AST, parent: ast.AST) -> bool:
    """True if ``child`` is a descendant of ``parent`` in the AST."""
    for node in ast.walk(parent):
        if node is child:
            return True
    return False


def _for_loops(tree: ast.Module) -> list[ast.AST]:
    """Return every for / async-for loop in the tree."""
    return [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.For, ast.AsyncFor))
    ]


# ---------------------------------------------------------------------------
# Relationship field checks
# ---------------------------------------------------------------------------

# Relationship-like attribute names commonly used in this repo's base
# schema. The check inspects only these keys in the ``data=`` dict.
# Attribute-style scalar fields (name, status, description, etc.) are
# intentionally excluded so a bare ``"name": "x"`` doesn't fail.
#
# Maintenance note: this set is an allowlist of known base-schema
# relationship names. Generators referencing relationships outside this
# set (e.g. custom schema additions) will silently pass these checks
# even if shape is wrong. Extend this set when new relationship names
# enter the corpus, or invert to detect-by-value-shape if false
# negatives become a problem.
_RELATIONSHIP_KEYS = {
    "device_type", "manufacturer", "platform", "site", "location",
    "device", "interface", "connected_to", "endpoint_a", "endpoint_z",
    "role", "tenant", "provider", "circuit", "asn", "vlan", "vrf",
    "ip_namespace", "address", "prefix", "group",
}


def _is_known_relationship_key(key: str) -> bool:
    return key in _RELATIONSHIP_KEYS


def check_relationship_hfid_form_correct(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """For each relationship field in client.create(data=...), the value is
    one of: HFID dict, ID dict, or a Name/Attribute reference.

    Bare strings, list literals (non-HFID), or numeric literals fail.
    """
    if tree is None:
        return False, "No Python source to inspect"

    creates = find_client_create_calls(tree)
    if not creates:
        return False, "No self.client.create(...) calls found"

    problems: list[str] = []
    for call in creates:
        data_items = get_data_dict_items(call)
        for key, value in data_items.items():
            if not _is_known_relationship_key(key):
                continue
            hfid_ok, _elts = is_hfid_dict(value)
            if hfid_ok or is_id_dict(value) or is_name_or_attribute(value):
                continue
            problems.append(f"{key}: {ast.dump(value)[:60]}")

    if problems:
        return False, f"Wrong relationship reference shape: {'; '.join(problems)}"
    return True, "All relationship references use HFID dict, ID dict, or SDK object"


def check_no_bare_string_relationship(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """Relationship fields must not be bare string literals (bug 3 pattern)."""
    if tree is None:
        return False, "No Python source to inspect"

    creates = find_client_create_calls(tree)
    if not creates:
        return False, "No self.client.create(...) calls found"

    bad: list[str] = []
    for call in creates:
        for key, value in get_data_dict_items(call).items():
            if _is_known_relationship_key(key) and is_bare_string(value):
                bad.append(f"{key}={value.value!r}")

    if bad:
        return False, f"Bare-string relationship values (treated as id): {', '.join(bad)}"
    return True, "No bare-string relationship values found"


def check_no_overpacked_hfid_list(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """Single-component HFID targets must receive an HFID list of length 1.

    Heuristic: for the relationships that resolve to single-component HFIDs in
    Infrahub's base schema (DcimDeviceType, DcimPlatform, OrganizationManufacturer
    referenced via device_type/platform/manufacturer), the HFID list must be
    exactly one element."""
    SINGLE_COMPONENT_RELATIONSHIPS = {
        "device_type", "manufacturer", "platform", "site", "location",
        "role", "tenant", "provider",
    }

    if tree is None:
        return False, "No Python source to inspect"

    creates = find_client_create_calls(tree)
    if not creates:
        return False, "No self.client.create(...) calls found"

    bad: list[str] = []
    for call in creates:
        for key, value in get_data_dict_items(call).items():
            if key not in SINGLE_COMPONENT_RELATIONSHIPS:
                continue
            hfid_ok, elts = is_hfid_dict(value)
            if hfid_ok and elts is not None and len(elts) != 1:
                bad.append(f"{key} got HFID list of length {len(elts)} (expected 1)")

    if bad:
        return False, f"Over-packed HFID list: {', '.join(bad)}"
    return True, "No over-packed HFID lists for single-component targets"


def check_hfid_form_for_name_lookup(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """At least one relationship in client.create uses {"hfid": [...]}."""
    if tree is None:
        return False, "No Python source to inspect"
    for call in find_client_create_calls(tree):
        for key, value in get_data_dict_items(call).items():
            if _is_known_relationship_key(key):
                ok, _ = is_hfid_dict(value)
                if ok:
                    return True, f"{key} uses HFID dict form"
    return False, "No relationship uses {'hfid': [...]} form"


def check_id_form_for_uuid(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """At least one relationship in client.create uses {"id": ...}."""
    if tree is None:
        return False, "No Python source to inspect"
    for call in find_client_create_calls(tree):
        for key, value in get_data_dict_items(call).items():
            if _is_known_relationship_key(key) and is_id_dict(value):
                return True, f"{key} uses ID dict form"
    return False, "No relationship uses {'id': ...} form"


def check_sdk_object_reference_used(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """At least one relationship in client.create is a variable reference
    (presumably an SDK object from a prior client.get / client.create call).
    """
    if tree is None:
        return False, "No Python source to inspect"
    for call in find_client_create_calls(tree):
        for key, value in get_data_dict_items(call).items():
            if _is_known_relationship_key(key) and is_name_or_attribute(value):
                return True, f"{key} uses SDK object reference"
    return False, "No relationship passes an SDK object reference"


# ---------------------------------------------------------------------------
# Multi-peer add checks
# ---------------------------------------------------------------------------


def _is_list_referenced(node: ast.AST, tree: ast.Module) -> bool:
    """Best-effort: is ``node`` either a list literal or a Name that was
    assigned a list literal earlier in the module?
    """
    if isinstance(node, ast.List):
        return True
    if isinstance(node, ast.Name):
        target_name = node.id
        for assign in ast.walk(tree):
            if not isinstance(assign, ast.Assign):
                continue
            for tgt in assign.targets:
                if isinstance(tgt, ast.Name) and tgt.id == target_name:
                    if isinstance(assign.value, ast.List):
                        return True
                    if isinstance(assign.value, ast.ListComp):
                        return True
        # Also check ann-assigns: `devices: list[T] = [...]`
        for ann in ast.walk(tree):
            if not isinstance(ann, ast.AnnAssign):
                continue
            tgt = ann.target
            if isinstance(tgt, ast.Name) and tgt.id == target_name:
                if isinstance(ann.value, (ast.List, ast.ListComp)):
                    return True
    return False


def _list_elements_if_resolvable(node: ast.AST, tree: ast.Module) -> list[ast.AST] | None:
    """Return the element expressions of the list literal ``node`` denotes,
    if that is statically resolvable; otherwise ``None`` (indeterminate).

    Handles a literal list directly, or a bare Name bound to a list
    literal. A ``ListComp``, a call result, or an unresolved Name returns
    ``None`` -- per the house convention, an argument shape this cannot
    resolve passes rather than fails.
    """
    if isinstance(node, ast.List):
        return node.elts
    if isinstance(node, ast.Name):
        value = _bound_value(node.id, tree)
        if isinstance(value, ast.List):
            return value.elts
    return None


def check_no_list_passed_to_add(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """No .add(...) call may receive a list argument as its sole peer, and
    no .extend(...) call may receive a list whose elements are themselves
    lists -- the same composite-HFID bug, one level deeper. An answer with
    no .add() calls at all is not a violation of either constraint as long
    as it has at least one .extend() call: there is nothing for a list
    passed to .add() to violate.
    """
    if tree is None:
        return False, "No Python source to inspect"

    add_calls = find_relationship_add_calls(tree)
    extend_calls = _relationship_shaped_extend_calls(
        tree, find_relationship_extend_calls(tree)
    )
    if not add_calls and not extend_calls:
        return False, "No .add(...) or .extend(...) calls found"

    bad: list[str] = []
    for call in add_calls:
        if len(call.args) != 1:
            continue
        arg = call.args[0]
        if _is_list_referenced(arg, tree):
            bad.append(ast.unparse(call.func) if hasattr(ast, "unparse") else call.func.attr)

    if bad:
        return False, f".add() received a list: {', '.join(bad)}"

    nested: list[str] = []
    for call in extend_calls:
        if len(call.args) != 1:
            continue
        elements = _list_elements_if_resolvable(call.args[0], tree)
        if elements is None:
            continue
        if any(isinstance(el, ast.List) for el in elements):
            nested.append(ast.unparse(call.func) if hasattr(ast, "unparse") else call.func.attr)

    if nested:
        return False, f".extend() received a list containing a nested list: {', '.join(nested)}"
    return True, "No .add() call received a list argument, and no .extend() call received a nested list"


def check_members_add_iterates(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """``.add(...)`` should appear inside a For loop OR be called multiple times
    on the same attribute path. Both indicate per-peer iteration.
    """
    if tree is None:
        return False, "No Python source to inspect"

    add_calls = find_relationship_add_calls(tree)
    extend_calls = _relationship_shaped_extend_calls(
        tree, find_relationship_extend_calls(tree)
    )
    if extend_calls:
        return True, ".extend() adds one peer per call internally"
    if not add_calls:
        return False, "No .add(...) or .extend(...) calls found"

    # Look for any For loop containing a .add() call
    for for_node in ast.walk(tree):
        if not isinstance(for_node, ast.For):
            continue
        for inner in ast.walk(for_node):
            if isinstance(inner, ast.Call) and inner in add_calls:
                return True, ".add() is called inside a for loop"

    # If multiple .add() calls share the same attribute path, treat as
    # explicit per-peer adds
    paths = []
    for call in add_calls:
        try:
            paths.append(ast.unparse(call.func))
        except Exception:
            pass
    if len(paths) >= 2 and len(set(paths)) < len(paths):
        return True, f".add() called multiple times: {len(add_calls)} calls"

    return False, "Only a single .add() call and not in a for loop"


def find_relationship_extend_calls(tree: ast.Module) -> list[ast.Call]:
    """Return all ``<expr>.extend(...)`` call sites.

    ``RelationshipManager.extend()`` is a convenience wrapper that calls
    ``.add()`` for every item (``infrahub_sdk/node/relationship.py:306`` at
    v1.23.2), so it is the same client-side read-modify-write as a for-loop
    of ``.add()`` once followed by ``.save()``.
    """
    if tree is None:
        return []
    return [
        c for c in _iter_calls(tree)
        if isinstance(c.func, ast.Attribute) and c.func.attr == "extend"
    ]


def _attr_base_name(node: ast.AST) -> str | None:
    """Walk a dotted attribute chain down to its root ``Name``, if any."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _bound_value(
    name: str, tree: ast.Module, before: tuple[int, int] | None = None
) -> ast.AST | None:
    """Return the value last assigned to local name ``name`` in source order.

    Only plain ``Name`` targets are resolved (``Assign``/``AnnAssign``);
    tuple-unpacking and attribute targets are left unresolved.

    ``before`` limits the search to assignments positioned before that
    ``(lineno, col_offset)``, which is what a use site needs: the binding
    live where the name is read, not whichever one happens to come last in
    the file.

    Ordering is by source position, never by ``ast.walk`` order.
    ``ast.walk`` is breadth-first by depth, so an assignment nested inside
    a loop is visited after every assignment at the outer level -- making
    a rebinding that follows the loop look like it came first, and
    resolving the name to the wrong value.
    """
    best: tuple[tuple[int, int], ast.AST] | None = None
    for node in ast.walk(tree):
        target_names: list[str] = []
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            target_names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_names = [node.target.id]
            value = node.value
        if name not in target_names or value is None:
            continue
        pos = (node.lineno, node.col_offset)
        if before is not None and pos >= before:
            continue
        if best is None or pos > best[0]:
            best = (pos, value)
    return best[1] if best else None


def _is_bound_to_local_set(name: str, tree: ast.Module) -> bool:
    """True when ``name = set()`` or ``name = {...}`` (a set literal)."""
    value = _bound_value(name, tree)
    if isinstance(value, ast.Set):
        return True
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Name)
        and value.func.id == "set"
    )


def _is_run_private_receiver(
    name: str, tree: ast.Module, before: tuple[int, int] | None = None
) -> bool:
    """True when ``name`` was bound to a node this run just created.

    ``self.client.create(...)`` returns a node only this run holds a
    reference to, so a relationship mutation on it cannot race another
    run's write. ``self.client.get(...)`` fetches a node that may already
    be shared with other runs, so it earns no such exemption -- nor does
    anything this cannot resolve to a ``create`` call, since the burden is
    on demonstrating the receiver is run-private, not the reverse.
    """
    value = _bound_value(name, tree, before=before)
    if value is None:
        return False
    inner = value.value if isinstance(value, ast.Await) else value
    return isinstance(inner, ast.Call) and _is_self_client_method(inner, "create")


def _resolve_alias_to_attribute(name: str, tree: ast.Module) -> ast.Attribute | None:
    """If ``name`` is a bare alias for an attribute chain, return that chain.

    ``members = group.members`` followed by ``members.add(x)`` is the same
    RelationshipManager access as ``group.members.add(x)`` written through
    a rename -- the narrowing below must not be bypassable by assigning a
    shorter local name to a relationship first. Only one hop is resolved;
    an alias of an alias falls through to "cannot resolve" like any other
    unresolvable shape.
    """
    bound = _bound_value(name, tree)
    return bound if isinstance(bound, ast.Attribute) else None


def _relationship_shaped_extend_calls(
    tree: ast.Module, calls: list[ast.Call]
) -> list[ast.Call]:
    """Keep only ``.extend()`` calls whose receiver is a relationship access.

    ``RelationshipManager.extend()`` is always reached through an attribute
    chain -- ``group.members.extend(...)`` written directly, or the one-hop
    alias ``members = group.members`` that ``_resolve_alias_to_attribute``
    resolves, so a rename cannot launder it. A bare ``names.extend([...])``
    on a local list shares the method name and nothing else; counting it as
    a peer write lets one unrelated line flip an answer that never adds a
    member to a pass on both of this module's ``.add()`` assertions.
    """
    shaped: list[ast.Call] = []
    for call in calls:
        receiver = call.func.value
        if isinstance(receiver, ast.Name):
            receiver = _resolve_alias_to_attribute(receiver.id, tree)
        if isinstance(receiver, ast.Attribute):
            shaped.append(call)
    return shaped


def _narrow_shared_relationship_calls(
    tree: ast.Module, calls: list[ast.Call]
) -> list[ast.Call]:
    """Keep only calls that plausibly mutate a node another run could write.

    * A bare ``<name>.<method>(...)`` (single-level) is resolved one hop:
      if ``<name>`` is a local ``set()`` (a dedup, not a RelationshipManager
      at all) it is exempt by that binding; if it is an alias for an
      attribute chain (``members = group.members``) the call is narrowed as
      if it had been written through that chain, so a rename cannot launder
      the same read-modify-write; anything else this cannot resolve to
      either shape falls back to "indeterminate passes" per this module's
      convention, rather than guessing.
    * A two-level ``<name>.<relationship>.<method>(...)`` (written directly
      or reached via the alias hop above) is exempt when ``<name>`` is
      run-private (see ``_is_run_private_receiver``): a node this run just
      created cannot be the node two runs are racing to write. This does
      not depend on which node any ``add_relationships`` call elsewhere in
      the file happens to target -- an ``extend()`` on a *different*,
      fetched (shared) node is just as much the bug even when an unrelated
      ``add_relationships()`` call is also present.
    """
    narrowed = []
    for call in calls:
        receiver = call.func.value
        if isinstance(receiver, ast.Name):
            if _is_bound_to_local_set(receiver.id, tree):
                continue
            alias_target = _resolve_alias_to_attribute(receiver.id, tree)
            if alias_target is None:
                continue  # single-level and unresolvable: indeterminate passes
            receiver = alias_target
        if not isinstance(receiver, ast.Attribute):
            continue
        base = _attr_base_name(receiver)
        if base is None:
            continue
        if _is_run_private_receiver(base, tree, before=(call.lineno, call.col_offset)):
            continue
        narrowed.append(call)
    return narrowed


def _unparse_calls(calls: list[ast.Call]) -> str:
    """Best-effort source text for each call's receiver+method, for messages."""
    texts = []
    for call in calls:
        try:
            texts.append(ast.unparse(call.func))
        except Exception:
            continue
    return ", ".join(f"`{t}`" for t in texts) if texts else ""


def check_concurrent_writes_use_add_relationships(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """Peers on a shared node go through add_relationships(), not .add()+.save().

    ``.add()``/``.extend()`` mutate the in-memory peer list and ``save()``
    sends all of it (``infrahub_sdk/node/relationship.py:116-117``), so a
    second concurrent writer overwrites the first. RelationshipAdd names
    only its own peers.
    """
    if tree is None:
        return False, "No Python source to inspect"

    # Order matters: report concrete .add()/.extend() calls before the
    # missing-method early return. An answer that kept the read-modify-write
    # needs to be told which calls to replace, not that a method it never
    # reached for is missing.
    add_calls = _narrow_shared_relationship_calls(tree, find_relationship_add_calls(tree))
    if add_calls:
        calls_text = _unparse_calls(add_calls)
        suffix = f" ({calls_text})" if calls_text else ""
        return False, (
            f"{len(add_calls)} RelationshipManager .add() call(s) remain"
            f"{suffix}: a client-side read-modify-write drops peers "
            "written concurrently"
        )

    extend_calls = _narrow_shared_relationship_calls(
        tree, find_relationship_extend_calls(tree)
    )
    if extend_calls:
        calls_text = _unparse_calls(extend_calls)
        suffix = f" ({calls_text})" if calls_text else ""
        return False, (
            f"{len(extend_calls)} RelationshipManager .extend() call(s) "
            f"remain{suffix}: extend() calls .add() per item, the same "
            "client-side read-modify-write that drops peers written "
            "concurrently"
        )

    ar_calls = find_add_relationships_calls(tree)
    if not ar_calls:
        return False, "No add_relationships(...) call found"

    return True, "peers added via add_relationships()"


def _is_peer_id_expr(node: ast.AST) -> bool:
    """True when the expression is demonstrably a peer ID rather than a node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.Attribute) and node.attr == "id":
        return True
    if isinstance(node, ast.Subscript):
        key = node.slice
        return isinstance(key, ast.Constant) and key.value == "id"
    return False


def _is_node_object_expr(node: ast.AST, tree: ast.Module) -> bool:
    """True when the name was bound from a client.create/get call."""
    if not isinstance(node, ast.Name):
        return False
    # Only the binding live at this use site decides. Scanning every
    # assignment in the function flags `device = device.id` written after a
    # `create()`, which is a false positive on compliant code: by the time
    # `related_nodes` reads the name it holds an id string.
    use_site = (node.lineno, node.col_offset)
    best: tuple[tuple[int, int], ast.AST] | None = None
    for assign in ast.walk(tree):
        target_names: list[str] = []
        value: ast.AST | None = None
        if isinstance(assign, ast.Assign):
            target_names = [t.id for t in assign.targets if isinstance(t, ast.Name)]
            value = assign.value
        elif isinstance(assign, ast.AugAssign) and isinstance(assign.target, ast.Name):
            target_names = [assign.target.id]
            value = assign.value
        if node.id not in target_names or value is None:
            continue
        pos = (assign.lineno, assign.col_offset)
        if pos >= use_site:
            continue
        if best is None or pos > best[0]:
            best = (pos, value)
    if best is not None:
        live = best[1]
        inner = live.value if isinstance(live, ast.Await) else live
        if (
            isinstance(inner, ast.Call)
            and isinstance(inner.func, ast.Attribute)
            and inner.func.attr in {"create", "get"}
        ):
            return True
    # A list built by .append(node) where node came from create/get
    for call in _iter_calls(tree):
        if (
            isinstance(call.func, ast.Attribute)
            and call.func.attr == "append"
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == node.id
            and call.args
            and _is_node_object_expr(call.args[0], tree)
        ):
            return True
    return False


def check_add_relationships_passes_ids(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """``related_nodes`` carries peer ID strings, never node objects.

    The signature is ``related_nodes: list[str]``
    (``infrahub_sdk/node/node.py:1544``) and the mutation is built by string
    interpolation, so a node object is rendered as its display form inside the
    ``id`` field and shipped without error.
    """
    if tree is None:
        return False, "No Python source to inspect"

    ar_calls = find_add_relationships_calls(tree)
    if not ar_calls:
        return False, "No add_relationships(...) call found"

    for call in ar_calls:
        arg = get_kwarg(call, "related_nodes")
        if arg is None and call.args:
            arg = call.args[-1]
        if arg is None:
            continue
        if isinstance(arg, ast.ListComp):
            if _is_peer_id_expr(arg.elt):
                continue
            if _is_node_object_expr(arg.elt, tree):
                return False, (
                    "related_nodes comprehension yields node objects; "
                    "related_nodes takes peer id strings"
                )
            continue
        if isinstance(arg, (ast.List, ast.Tuple)):
            for elt in arg.elts:
                if _is_node_object_expr(elt, tree):
                    return False, (
                        "related_nodes contains a node object; "
                        "related_nodes takes peer id strings"
                    )
            continue
        if isinstance(arg, ast.Name) and _is_node_object_expr(arg, tree):
            return False, (
                f"related_nodes={arg.id} holds node objects; "
                "related_nodes takes peer id strings"
            )
    return True, "related_nodes carries peer ids"


# ---------------------------------------------------------------------------
# Natural-key preflight
# ---------------------------------------------------------------------------


def _has_save_with_upsert_true(tree: ast.Module) -> bool:
    """True if any ``.save(allow_upsert=True)`` call exists."""
    for call in _iter_calls(tree):
        func = call.func
        if not isinstance(func, ast.Attribute) or func.attr != "save":
            continue
        for kw in call.keywords:
            if kw.arg == "allow_upsert":
                if isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    return True
    return False


def _has_client_get_for_same_kind_as_create(tree: ast.Module) -> bool:
    """True if there is at least one ``client.get(kind=X)`` AND a
    ``client.create(kind=X)`` for the same kind value.
    """
    def _kind_arg(call: ast.Call) -> str | None:
        for kw in call.keywords:
            if kw.arg == "kind" and isinstance(kw.value, ast.Constant):
                return kw.value.value
        return None

    creates = find_client_create_calls(tree)
    gets = find_client_get_calls(tree)

    # Also accept generic ``client.get`` (not self.client.get) for non-generator scripts
    for call in _iter_calls(tree):
        func = call.func
        if not isinstance(func, ast.Attribute) or func.attr != "get":
            continue
        if isinstance(func.value, ast.Name) and func.value.id == "client":
            gets.append(call)

    # Also accept generic ``client.create`` for non-generator scripts
    for call in _iter_calls(tree):
        func = call.func
        if not isinstance(func, ast.Attribute) or func.attr != "create":
            continue
        if isinstance(func.value, ast.Name) and func.value.id == "client":
            creates.append(call)

    create_kinds = {_kind_arg(c) for c in creates if _kind_arg(c)}
    get_kinds = {_kind_arg(c) for c in gets if _kind_arg(c)}
    return bool(create_kinds & get_kinds)


def check_preflight_or_upsert(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """Either a same-kind client.get precedes create, OR save uses upsert."""
    if tree is None:
        return False, "No Python source to inspect"

    if _has_save_with_upsert_true(tree):
        return True, "save(allow_upsert=True) found"
    if _has_client_get_for_same_kind_as_create(tree):
        return True, "client.get preflights client.create for the same kind"
    return False, "Neither preflight client.get nor save(allow_upsert=True) found"


def check_no_raw_create_without_handler(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """If client.create is used but neither preflight nor upsert is present,
    this is the bug 5 pattern.
    """
    if tree is None:
        return False, "No Python source to inspect"

    has_self_create = bool(find_client_create_calls(tree))
    has_bare_client_create = any(
        isinstance(c.func, ast.Attribute) and c.func.attr == "create"
        and isinstance(c.func.value, ast.Name) and c.func.value.id == "client"
        for c in _iter_calls(tree)
    )

    if not has_self_create and not has_bare_client_create:
        return False, "No client.create call found"

    if _has_save_with_upsert_true(tree):
        return True, "save(allow_upsert=True) covers the collision case"
    if _has_client_get_for_same_kind_as_create(tree):
        return True, "preflight client.get covers the collision case"
    return False, "client.create has no preflight and no allow_upsert=True"


# ---------------------------------------------------------------------------
# Empty-input guard (output.py)
# ---------------------------------------------------------------------------
#
# From infrahub-sdk 1.24.0 a generator run that saves nothing deletes every
# object the previous run with the same parameters tracked. The tracking
# context only reconciles the group when generate() exits without an
# exception, so the guard has to raise: returning early is a run that saved
# nothing.

_LOOPS = (ast.For, ast.AsyncFor, ast.While)
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _function_defs(tree: ast.Module) -> dict[str, list[ast.AST]]:
    """Every function or method in the module, by name."""
    out: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        if isinstance(node, _FUNCS):
            out.setdefault(node.name, []).append(node)
    return out


def _walk_outside_loops(fn: ast.AST) -> Iterator[ast.AST]:
    """Walk ``fn``'s body, skipping loop bodies and nested definitions.

    A guard inside a loop is a per-item check, not a check on the input as a
    whole, so it cannot be the guard this rule asks for.
    """
    stack = list(getattr(fn, "body", []))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, _LOOPS + _FUNCS + (ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _callee(call: ast.Call) -> str | None:
    """The name ``call`` calls when it is ``f(...)`` or ``self.f(...)``."""
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id in ("self", "cls")
    ):
        return func.attr
    return None


def _called_names(node: ast.AST) -> list[str]:
    """Names of ``f(...)`` and ``self.f(...)`` calls anywhere under ``node``."""
    return [
        name
        for sub in ast.walk(node)
        if isinstance(sub, ast.Call) and (name := _callee(sub)) is not None
    ]


def _batch_method(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Attribute) and call.func.attr == "add":
        task = get_kwarg(call, "task")
        if isinstance(task, ast.Attribute) and isinstance(task.value, ast.Name) and task.value.id == "self":
            return task.attr
    return None


def _reachable_functions(tree: ast.Module, depth: int = 3, *, batch_tasks: bool = False) -> list[ast.AST]:
    """``generate()`` plus the module functions and methods it calls."""
    defs = _function_defs(tree)
    seen: list[ast.AST] = []
    frontier = list(defs.get("generate", []))
    for _ in range(depth + 1):
        nxt: list[ast.AST] = []
        for fn in frontier:
            if any(fn is s for s in seen):
                continue
            seen.append(fn)
            if batch_tasks:
                for call in ast.walk(fn):
                    if isinstance(call, ast.Call) and (method := _batch_method(call)):
                        nxt.extend(defs.get(method, []))
            for name in _called_names(fn):
                nxt.extend(defs.get(name, []))
        frontier = nxt
    return seen


def _is_len_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "len"
    )


def _is_empty_literal(node: ast.AST) -> bool:
    return isinstance(node, (ast.List, ast.Dict, ast.Tuple)) and not (
        getattr(node, "elts", None) or getattr(node, "keys", None)
    )


def _is_zero(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == 0


def _resolve_local(test: ast.expr, fn: ast.AST) -> ast.expr:
    """Follow ``flag = <expr>; if flag:`` one level inside ``fn``."""
    if not isinstance(test, ast.Name):
        return test
    values = _name_values(test.id, fn)
    return values[0] if values else test


def _strip_len(node: ast.expr) -> ast.expr:
    return node.args[0] if _is_len_call(node) and node.args else node


def _guards(test: ast.expr, fn: ast.AST) -> list[tuple[str, ast.expr]]:
    """Every ``(kind, subject)`` reading of a guard test, see ``_emptiness``.

    ``not pod or not racks`` is true when ``racks`` is empty, so each
    ``empty`` operand of an ``or`` is a reading. ``pod and racks`` is false
    when ``racks`` is empty, so each ``nonempty`` operand of an ``and`` is.
    """
    test = _resolve_local(test, fn)
    if isinstance(test, ast.BoolOp):
        want = "empty" if isinstance(test.op, ast.Or) else "nonempty"
        return [
            g for value in test.values for g in _guards(value, fn) if g[0] == want
        ]
    guard = _emptiness(test, fn)
    return [] if guard is None else [guard]


def _emptiness(test: ast.expr, fn: ast.AST) -> tuple[str, ast.expr] | None:
    """Classify a guard test and return the collection it tests.

    ``("empty", subject)`` when ``test`` is true on an empty ``subject``,
    ``("nonempty", subject)`` when it is true on a non-empty one, else
    ``None``.
    """
    test = _resolve_local(test, fn)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return "empty", _strip_len(test.operand)
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, op, right = test.left, test.ops[0], test.comparators[0]
        if _is_len_call(left) and _is_zero(right):
            if isinstance(op, (ast.Eq, ast.LtE)):
                return "empty", _strip_len(left)
            if isinstance(op, (ast.Gt, ast.NotEq)):
                return "nonempty", _strip_len(left)
        if _is_len_call(left) and isinstance(right, ast.Constant) and right.value == 1:
            if isinstance(op, ast.Lt):
                return "empty", _strip_len(left)
            if isinstance(op, ast.GtE):
                return "nonempty", _strip_len(left)
        if _is_zero(left) and _is_len_call(right) and isinstance(op, ast.Eq):
            return "empty", _strip_len(right)
        if _is_empty_literal(right) or _is_empty_literal(left):
            subject = left if _is_empty_literal(right) else right
            if isinstance(op, (ast.Eq, ast.Is)):
                return "empty", subject
            if isinstance(op, (ast.NotEq, ast.IsNot)):
                return "nonempty", subject
    if isinstance(test, (ast.Name, ast.Attribute, ast.Subscript)) or _is_len_call(test):
        return "nonempty", _strip_len(test)
    return None


def _name_values(name: str, fn: ast.AST) -> list[ast.expr]:
    """Every value bound to ``name`` in ``fn`` by ``name = ...``,
    ``name: T = ...`` or ``(name := ...)``, in source order."""
    values: list[ast.expr] = []
    for node in ast.walk(fn):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == name
        ) or (
            isinstance(node, (ast.AnnAssign, ast.NamedExpr))
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and node.value is not None
        ):
            values.append(node.value)
    return sorted(values, key=lambda v: (v.lineno, v.col_offset))


# A helper's parameters bound at one call site: each name maps to the
# argument passed, the function the call sits in, and that function's own
# parameter bindings, so a chain of helpers can be followed back.
_Params = dict[str, tuple[ast.expr, ast.AST, "_Params | None"]]
_Binding = tuple[ast.expr, ast.AST, "_Params | None"]


def _call_params(
    call: ast.Call, helper: ast.AST, caller: ast.AST, caller_params: _Params | None = None
) -> _Params:
    """Map ``helper``'s parameters to the arguments ``call`` passes from
    ``caller``."""
    names = [a.arg for a in helper.args.posonlyargs + helper.args.args]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    bound: _Params = {
        n: (arg, caller, caller_params) for n, arg in zip(names, call.args)
    }
    for kw in call.keywords:
        if kw.arg is not None:
            bound[kw.arg] = (kw.value, caller, caller_params)
    return bound


def _bindings(
    expr: ast.expr,
    fn: ast.AST,
    defs: dict[str, list[ast.AST]],
    params: _Params | None = None,
    depth: int = 3,
) -> list[_Binding]:
    """``expr`` and every expression its value comes from, each as
    ``(expression, function it sits in, that function's parameter bindings)``.

    The one resolver both the guard subject (``_subject_keys``) and the
    re-claimed ids (``_from_previous_group``) are traced through. It follows:

    - a name to each value bound to it in ``fn`` (``_name_values``), and,
      when it is a parameter of ``fn``, to the argument the call site passes
      (``params``);
    - ``await x`` to ``x``;
    - a call to a helper in ``defs`` to each value the helper returns, with
      the helper's parameters bound to the call's arguments;
    - a comprehension to each collection it iterates.

    It does not descend into attributes or subscripts: ``pod["racks"]`` is a
    different collection from ``pod``.
    """
    found: list[_Binding] = [(expr, fn, params)]
    if depth <= 0:
        return found
    nxt: list[_Binding] = []
    if isinstance(expr, ast.Name):
        if params and expr.id in params:
            nxt.append(params[expr.id])
        nxt += [(v, fn, params) for v in _name_values(expr.id, fn)]
    elif isinstance(expr, ast.Await):
        nxt.append((expr.value, fn, params))
    elif isinstance(expr, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
        nxt += [(gen.iter, fn, params) for gen in expr.generators]
    elif isinstance(expr, ast.Call):
        for call in ast.walk(expr):
            if not isinstance(call, ast.Call):
                continue
            for helper in defs.get(_callee(call) or "", []):
                helper_params = _call_params(call, helper, fn, params)
                nxt += [
                    (node.value, helper, helper_params)
                    for node in ast.walk(helper)
                    if isinstance(node, ast.Return) and node.value is not None
                ]
    for value, scope, scope_params in nxt:
        found += _bindings(value, scope, defs, scope_params, depth - 1)
    return found


def _subject_keys(
    expr: ast.expr, fn: ast.AST, defs: dict[str, list[ast.AST]], depth: int = 3
) -> set[str]:
    """Every spelling of the collection ``expr`` names (``_bindings``)."""
    return {ast.unparse(e) for e, _, _ in _bindings(expr, fn, defs, depth=depth)}


def _loop_keys(
    functions: list[ast.AST], defs: dict[str, list[ast.AST]]
) -> set[str]:
    """Spellings of every collection a for loop or comprehension iterates."""
    keys: set[str] = set()
    for fn in functions:
        for node in ast.walk(fn):
            if isinstance(node, (ast.For, ast.AsyncFor)):
                keys |= _subject_keys(node.iter, fn, defs)
            elif isinstance(node, ast.comprehension):
                keys |= _subject_keys(node.iter, fn, defs)
    return keys


# Group-context calls that put the previous run's members back into this
# run's group, so the cleanup at the end of the run finds nothing unused.
_RECLAIM_METHODS = {"add_related_nodes", "add_related_groups"}


def _calls_method(node: ast.AST, names: set[str]) -> bool:
    return any(
        isinstance(c, ast.Call)
        and isinstance(c.func, ast.Attribute)
        and c.func.attr in names
        for c in ast.walk(node)
    )


def _from_previous_group(
    expr: ast.expr,
    fn: ast.AST,
    defs: dict[str, list[ast.AST]],
    params: _Params | None = None,
    depth: int = 3,
) -> bool:
    """``expr``, or a name, call or ``await`` inside it, reads the result of
    a ``get_group()`` call, followed through ``_bindings``."""
    for value, scope, scope_params in _bindings(expr, fn, defs, params, depth):
        if _calls_method(value, {"get_group"}):
            return True
        if depth <= 0:
            continue
        for node in ast.walk(value):
            if (
                node is not value
                and isinstance(node, (ast.Name, ast.Call, ast.Await))
                and _from_previous_group(node, scope, defs, scope_params, depth - 1)
            ):
                return True
    return False


def _reclaim_calls_previous(
    block: ast.AST,
    fn: ast.AST,
    defs: dict[str, list[ast.AST]],
    params: _Params | None = None,
) -> bool:
    """A re-claim call under ``block`` whose ids come from ``get_group()``."""
    for call in ast.walk(block):
        if not (
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr in _RECLAIM_METHODS
        ):
            continue
        ids = [kw.value for kw in call.keywords if kw.arg == "ids"] or call.args[:1]
        if any(_from_previous_group(arg, fn, defs, params) for arg in ids):
            return True
    return False


def _reclaims(
    stmts: list[ast.stmt], fn: ast.AST, defs: dict[str, list[ast.AST]]
) -> bool:
    """The statements, or a helper they call, put the previous run's members
    back into this run's group.

    The ids passed to ``add_related_nodes`` / ``add_related_groups`` have to
    come from the ``get_group()`` result: ids from anything else keep
    nothing. The call may sit under a condition: the documented form
    re-claims only when a previous group exists, and with no previous group
    there is nothing to delete.
    """
    block = ast.Module(body=stmts, type_ignores=[])
    if _reclaim_calls_previous(block, fn, defs):
        return True
    for call in ast.walk(block):
        if not isinstance(call, ast.Call):
            continue
        for helper in defs.get(_callee(call) or "", []):
            params = _call_params(call, helper, fn)
            if _reclaim_calls_previous(helper, helper, defs, params):
                return True
    return False


def _endings(
    stmts: list[ast.stmt], defs: dict[str, list[ast.AST]], depth: int = 3
) -> set[str]:
    """How a run through ``stmts`` can end: ``raise``, ``return`` or ``fall``.

    A raise under a condition only ends the paths where the condition
    holds, so ``if strict: raise`` followed by ``return`` can still return.
    A call to a helper counts as a raise only when every path through the
    helper raises.
    """
    ends: set[str] = set()
    for stmt in stmts:
        here = _stmt_endings(stmt, defs, depth)
        ends |= here - {"fall"}
        if "fall" not in here:
            return ends
    ends.add("fall")
    return ends


def _stmt_endings(
    stmt: ast.stmt, defs: dict[str, list[ast.AST]], depth: int
) -> set[str]:
    if isinstance(stmt, ast.Raise):
        return {"raise"}
    if isinstance(stmt, ast.Return):
        return {"return"}
    if isinstance(stmt, ast.If):
        return _endings(stmt.body, defs, depth) | _endings(stmt.orelse, defs, depth)
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return _endings(stmt.body, defs, depth)
    if isinstance(stmt, ast.Try):
        body = _endings(stmt.body, defs, depth)
        ends = body - {"fall"}
        if "fall" in body:
            ends |= _endings(stmt.orelse, defs, depth)
        for handler in stmt.handlers:
            ends |= _endings(handler.body, defs, depth)
        return ends
    if isinstance(stmt, _LOOPS):
        # The body may run zero times.
        return _endings(stmt.body, defs, depth) | {"fall"}
    if isinstance(stmt, _FUNCS + (ast.ClassDef,)):
        return {"fall"}
    if depth > 0:
        for name in _called_names(stmt):
            for helper in defs.get(name, []):
                if _endings(helper.body, defs, depth - 1) == {"raise"}:
                    return {"raise"}
    return {"fall"}


def _branch_outcome(
    stmts: list[ast.stmt], fn: ast.AST, defs: dict[str, list[ast.AST]]
) -> str:
    """``"reclaim"``, ``"raise"``, ``"return"``, or ``"other"`` for a guard.

    ``reclaim``: the branch puts the previous run's members back into this
    run's group, with ids from the ``get_group()`` result, and no path
    through it raises. ``raise``: some path raises after a re-claim, or
    every path raises; either way the run can fail. ``return``: some path
    returns without either.
    """
    ends = _endings(stmts, defs)
    if _reclaims(stmts, fn, defs):
        return "raise" if "raise" in ends else "reclaim"
    if ends == {"raise"}:
        return "raise"
    if "return" in ends:
        return "return"
    return "other"


def check_empty_input_raises(
    tree: ast.Module | None, *, allow_raise: bool = True, **_: Any
) -> tuple[bool, str]:
    """generate() keeps the previous run's output when the collection it
    builds from is empty: it raises, or it re-claims the previous members.

    From infrahub-sdk 1.24.0 a run that saves nothing deletes everything the
    previous run tracked, and the cleanup is skipped only when generate()
    raises. A guard that returns early is still a run that saved nothing,
    unless it first re-claims the previous run's members
    (``group_context.get_group()``, then ``add_related_nodes`` with ids from
    that group). A re-claim followed by a raise counts as a raise.

    With ``allow_raise=False`` (registered as ``empty-input-reclaims``) only
    the re-claim passes. That is the rule's answer when the user says the
    run must not fail on empty input, since a raise fails the run.

    The guard has to test a collection the generator loops over. A guard on
    something else (the query returning no design object, a missing name)
    raises in other cases and lets an empty collection through to a run that
    saves nothing. A generator with no loop at all has nothing to bind the
    guard to, and fails closed.
    """
    if tree is None:
        return False, "No Python source to inspect"
    defs = _function_defs(tree)
    if "generate" not in defs:
        return False, "No generate() method found"

    functions = _reachable_functions(tree)
    loop_keys = _loop_keys(functions, defs)
    if not loop_keys:
        return False, "generate() iterates no collection, so no guard can be bound to one"
    kept = False
    for fn in functions:
        for node in _walk_outside_loops(fn):
            if isinstance(node, ast.Assert):
                if any(
                    kind == "nonempty" and _subject_keys(subject, fn, defs) & loop_keys
                    for kind, subject in _guards(node.test, fn)
                ):
                    if not allow_raise:
                        return False, (
                            f"{fn.name}() asserts the input is not empty (line "
                            f"{node.lineno}), which fails the run; re-claim the "
                            "previous members instead"
                        )
                    kept = True
                continue
            if not isinstance(node, ast.If):
                continue
            guard = next(
                (
                    g for g in _guards(node.test, fn)
                    if _subject_keys(g[1], fn, defs) & loop_keys
                ),
                None,
            )
            if guard is None:
                continue
            kind = guard[0]
            if kind == "empty":
                branch = node.body
            elif kind == "nonempty" and node.orelse:
                branch = node.orelse
            else:
                continue
            outcome = _branch_outcome(branch, fn, defs)
            if outcome == "return" and fn.name != "generate":
                # A return in a helper ends the helper, not the run: the
                # caller goes on, so it is not the early return this rule
                # is about. A helper that does all the work and returns
                # early still fails below, for want of a guard.
                continue
            if outcome == "return":
                return False, (
                    f"{fn.name}() returns early on empty input (line "
                    f"{node.lineno}) without re-claiming the previous members; "
                    "from infrahub-sdk 1.24.0 a run that saves nothing deletes "
                    "the previous run's output"
                )
            if outcome == "raise" and not allow_raise:
                return False, (
                    f"{fn.name}() raises on empty input (line {node.lineno}), "
                    "which fails the run; re-claim the previous members instead"
                )
            if outcome in ("raise", "reclaim"):
                kept = True

    if not kept:
        wanted = "raises or re-claims" if allow_raise else "re-claims the previous members"
        return False, (
            f"generate() has no guard that {wanted} when the collection it "
            "loops over is empty; a run that saves nothing deletes the "
            "previous run's output from infrahub-sdk 1.24.0"
        )
    how = "raises, or re-claims the previous members" if allow_raise else "re-claims the previous members"
    return True, f"generate() keeps the previous output on empty input ({how})"


def check_empty_input_reclaims(
    tree: ast.Module | None, **kw: Any
) -> tuple[bool, str]:
    """``check_empty_input_raises`` with only the re-claim accepted."""
    kw.pop("allow_raise", None)
    return check_empty_input_raises(tree, allow_raise=False, **kw)


# ---------------------------------------------------------------------------
# from_graphql hydration checks
#
# Each check has the signature:
#     check_*(output: dict[str, str], **kwargs) -> tuple[bool, str]
# where output is the dict returned by ``load_output``.
# ---------------------------------------------------------------------------


def check_imports_infrahub_node(output: dict, **_: Any) -> tuple[bool, str]:
    """Refactored Python imports InfrahubNode from infrahub_sdk."""
    tree = _parse_python(output["python"])
    if tree is None:
        return False, "No parseable Python block found"
    if _imports_infrahub_node(tree):
        return True, "InfrahubNode imported from infrahub_sdk"
    return False, "InfrahubNode is not imported from infrahub_sdk"


def check_uses_from_graphql(output: dict, **_: Any) -> tuple[bool, str]:
    """At least one InfrahubNode.from_graphql(...) call exists inside a for-loop."""
    tree = _parse_python(output["python"])
    if tree is None:
        return False, "No parseable Python block found"
    calls = _from_graphql_calls(tree)
    if not calls:
        return False, "No InfrahubNode.from_graphql(...) call found"
    loops = _for_loops(tree)
    in_loop = [c for c in calls if any(_node_within(c, loop) for loop in loops)]
    if not in_loop:
        return False, (
            f"InfrahubNode.from_graphql called {len(calls)}x but never "
            "inside a for-loop (expected inside the peer iteration)"
        )
    # Verify at least one call uses the expected kwargs.
    for call in in_loop:
        kwargs = {kw.arg for kw in call.keywords if kw.arg}
        if {"client", "data"}.issubset(kwargs):
            return True, (
                f"InfrahubNode.from_graphql called inside a for-loop "
                f"with client= and data= kwargs ({len(in_loop)} total)"
            )
    return False, (
        "InfrahubNode.from_graphql called inside a for-loop but missing "
        "client= or data= kwargs"
    )


def check_no_client_get_in_loop(output: dict, **_: Any) -> tuple[bool, str]:
    """self.client.get(...) does not appear inside any for-loop body."""
    tree = _parse_python(output["python"])
    if tree is None:
        return False, "No parseable Python block found"
    get_calls = _client_get_calls(tree)
    loops = _for_loops(tree)
    leaked = [
        c for c in get_calls
        if any(_node_within(c, loop) for loop in loops)
    ]
    if leaked:
        return False, (
            f"self.client.get(...) still called inside a for-loop "
            f"({len(leaked)} occurrence(s)) — refactor incomplete"
        )
    return True, "No self.client.get(...) calls inside any for-loop"


def check_query_has_typename(output: dict, **_: Any) -> tuple[bool, str]:
    """The GraphQL query includes __typename inside the bgp_neighbors selection."""
    gql = output["graphql"]
    if not gql.strip():
        return False, "No GraphQL block found"
    # Locate bgp_neighbors { ... } block (allow nesting).
    match = re.search(r"bgp_neighbors\s*{", gql)
    if not match:
        return False, "bgp_neighbors selection not found in query"
    start = match.end()
    depth = 1
    end = start
    while end < len(gql) and depth > 0:
        if gql[end] == "{":
            depth += 1
        elif gql[end] == "}":
            depth -= 1
        end += 1
    block = gql[start:end]
    if "__typename" in block:
        return True, "__typename present inside bgp_neighbors selection"
    return False, "__typename missing from bgp_neighbors selection"


def check_python_block_present(output: dict, **_: Any) -> tuple[bool, str]:
    """A ```python fenced block exists in output.md."""
    if output["python"].strip():
        return True, "Python code block present"
    return False, "No ```python fenced block found in output.md"


def check_graphql_block_present(output: dict, **_: Any) -> tuple[bool, str]:
    """A ```graphql fenced block exists in output.md."""
    if output["graphql"].strip():
        return True, "GraphQL code block present"
    return False, "No ```graphql fenced block found in output.md"


# ---------------------------------------------------------------------------
# watch.files checks (registration-watch-dependencies) — output.yml family
# ---------------------------------------------------------------------------
#
# Fixture-coupled: the eval task hands the model a repo whose generators/
# holds generate_fabric.py (importing the sibling .fabric_generator_query
# plus my_package.generator from src/) and the self-contained
# generate_rack.py, and asks for the generator_definitions registration.

_YAML_FENCE = re.compile(r"^```(?:yaml|yml)\s*\n(.*?)^```", re.MULTILINE | re.DOTALL)


def load_output_yaml(path: Path) -> dict:
    """Load an ``.infrahub.yml`` manifest and return the parsed mapping.

    Returns ``{}`` when the file is missing, unparseable, or not a mapping.
    A document wrapped in a ```yaml fence is unwrapped first, so a model
    that formats its answer as a code block still grades.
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


def _generator_entries(yml_doc: dict) -> list[dict]:
    items = yml_doc.get("generator_definitions") or []
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def _generator_named(yml_doc: dict, name: str) -> dict | None:
    for entry in _generator_entries(yml_doc):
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

    ``None`` means no ``watch`` key at all — the case that leaves the
    fingerprint folding in the commit id — or a ``watch`` in a shape
    Infrahub rejects at import, which ``check_gen_watch_object_form``
    reports separately.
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

    ``watch_files`` deliberately returns ``None`` for a shape Infrahub rejects
    at import. A check asking "does this answer name something that never
    belongs in watch?" must still see those paths, or the bare-list form
    launders the violation past it.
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


def check_gen_watch_present(output: dict) -> tuple[bool, str]:
    """Every generator_definitions entry must carry a real watch declaration.

    A bare ``watch:`` with nothing under it parses to null, which
    ``fold_commit_id`` cannot tell apart from the key being absent — the
    commit id still goes into the fingerprint. It reads as a declaration
    without being one, so it fails here exactly like a missing key.
    """
    entries = _generator_entries(output)
    if not entries:
        return False, "No generator_definitions entries found to inspect"
    missing = [
        e.get("name", "<unnamed>")
        for e in entries
        if e.get("watch") is None
    ]
    if missing:
        return False, (
            f"generator_definitions entries with no watch key: {', '.join(missing)} — "
            "these re-run on every commit"
        )
    return True, f"All {len(entries)} generator_definitions entries declare watch"


def check_gen_watch_object_form(output: dict) -> tuple[bool, str]:
    """Every watch must be ``{files: [...]}``; the bare-list form fails import."""
    for entry in _generator_entries(output):
        if "watch" not in entry:
            continue
        name = entry.get("name", "<unnamed>")
        watch = entry["watch"]
        if not isinstance(watch, dict):
            return False, (
                f"{name}: watch is {type(watch).__name__}, not an object — the "
                "bare-list form is rejected when the repository is imported"
            )
        unknown = set(watch) - {"files"}
        if unknown:
            return False, f"{name}: unknown key(s) under watch: {sorted(unknown)}"
        if not isinstance(watch.get("files"), list):
            return False, f"{name}: watch.files is not a list"
    return True, "Every watch block uses the object form with a files list"


def check_gen_watch_declares_sibling_query_model(output: dict) -> tuple[bool, str]:
    """generate_fabric imports .fabric_generator_query, so it must be declared.

    Being a sibling is not coverage: imports are never followed, and the
    directory listing that used to include siblings was withdrawn in 1.11
    (opsmill/infrahub#9644).
    """
    entry = _generator_named(output, "generate_fabric")
    if entry is None:
        return False, "No generator_definitions entry named generate_fabric"
    files = watch_files(entry)
    if files is None:
        return False, "generate_fabric declares no usable watch.files"
    if _covers(files, "generators/fabric_generator_query.py"):
        return True, "generate_fabric declares its sibling query model"
    return False, (
        "generate_fabric does not declare the sibling module it imports "
        f"(generators/fabric_generator_query.py); watch.files = {files}"
    )


def check_gen_watch_declares_shared_package(output: dict) -> tuple[bool, str]:
    """generate_fabric imports my_package.generator, which lives under src/."""
    entry = _generator_named(output, "generate_fabric")
    if entry is None:
        return False, "No generator_definitions entry named generate_fabric"
    files = watch_files(entry)
    if files is None:
        return False, "generate_fabric declares no usable watch.files"
    if _covers(files, "src/my_package/generator.py"):
        return True, "generate_fabric declares the shared src/ package it imports"
    return False, (
        "generate_fabric does not declare src/my_package/generator.py (or the "
        f"package holding it); watch.files = {files}"
    )


# Kept in step with the copies in graders/managing-transforms/lib.py and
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


def check_gen_watch_no_third_party(output: dict) -> tuple[bool, str]:
    """Installed packages are not tracked repo files and never belong in watch.

    Matched on whole path segments, so ``src/httpx_helpers.py`` is a
    repository file, not ``httpx``. Packages missing from the list pass;
    that is a known limit of matching on a list.
    """
    for entry in _generator_entries(output):
        for path in declared_watch_paths(entry):
            if names_installed_package(path):
                return False, (
                    f"{entry.get('name', '<unnamed>')}: watch names an installed "
                    f"dependency ({path}), which is not a tracked repository file"
                )
    return True, "No watch entry names an installed dependency"


def check_gen_watch_empty_for_self_contained(output: dict) -> tuple[bool, str]:
    """generate_rack has no first-party import, so it declares an empty list.

    ``files: []`` is the assertion that there is nothing to declare, and is
    what stops the commit id being folded into the fingerprint.
    """
    entry = _generator_named(output, "generate_rack")
    if entry is None:
        return False, "No generator_definitions entry named generate_rack"
    files = watch_files(entry)
    if files is None:
        return False, "generate_rack declares no usable watch.files (expected [])"
    if files == []:
        return True, "generate_rack declares an explicit empty watch.files"
    return False, (
        "generate_rack imports nothing first-party, so watch.files should be empty; "
        f"got {files}"
    )


# ---------------------------------------------------------------------------
# CHECKS registry
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Path traversal, shared-object ownership, group membership
#
# Verified against Infrahub 1.11.0 / SDK 1.23.1:
#   * `included_kinds` re-includes DEFAULT exclusions; the whitelist is
#     `kind_filter`, and neither stops the walk crossing a shared reference
#     object. Only `relationship_filter` does.
#   * `relationship_filter` takes schema identifiers, not relationship names.
#   * `save()` adds the node to the run's group unconditionally after the
#     create-or-update, so an upsert of a shared object claims it.
#   * `CoreGroup.members` peers `CoreNode`, which has no default_filter, so
#     membership cannot be resolved by name from the group side.
# ---------------------------------------------------------------------------


# The shared, low-cardinality object in the eval's scenario: reachable from
# every service target, so no single run may claim it.
_SHARED_KIND = "NetContainer"


def _answer_tree(output: dict) -> ast.Module | None:
    """Parse every python fence in the answer as one module.

    Grading only the first fence lets a WRONG/RIGHT contrast pair, or a
    generator split across two blocks, be judged on the wrong half.
    """
    return _parse_python(output.get("python_all") or output.get("python", ""))


def _calls_to(tree: ast.Module, methods: set[str]) -> list[ast.Call]:
    """Return every ``<expr>.<method>(...)`` call for the named methods."""
    return [
        c for c in _iter_calls(tree)
        if isinstance(c.func, ast.Attribute) and c.func.attr in methods
    ]


def _resolve_str_list(node: ast.AST, tree: ast.Module) -> tuple[bool, list[str]]:
    """Resolve ``node`` to a list of string constants.

    Follows one level of variable indirection so ``relationship_filter=RELS``
    is judged on what ``RELS`` holds. Returns ``(False, [])`` when the value
    cannot be determined, which callers treat as indeterminate rather than
    wrong.
    """
    if isinstance(node, ast.List):
        values = [
            e.value for e in node.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)
        ]
        return (True, values) if values else (False, [])
    if isinstance(node, ast.Name):
        for stmt in ast.walk(tree):
            if isinstance(stmt, ast.Assign):
                targets, value = stmt.targets, stmt.value
            elif isinstance(stmt, ast.AnnAssign):
                targets, value = [stmt.target], stmt.value
            else:
                continue
            if value is None:
                continue
            for tgt in targets:
                if isinstance(tgt, ast.Name) and tgt.id == node.id:
                    if isinstance(value, ast.List):
                        return _resolve_str_list(value, tree)
    return False, []


def _kind_of_call(call: ast.Call) -> str | None:
    """Return the kind a create/get call targets, string or protocol class."""
    kind = get_kwarg(call, "kind")
    if isinstance(kind, ast.Constant) and isinstance(kind.value, str):
        return kind.value
    if isinstance(kind, ast.Name):
        return kind.id
    if call.args:
        first = call.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
        if isinstance(first, ast.Name):
            return first.id
    return None


def _save_calls(tree: ast.Module) -> list[ast.Call]:
    return _calls_to(tree, {"save"})


def _save_opts_out(call: ast.Call) -> bool:
    """True if the save passes ``update_group_context=False``."""
    value = get_kwarg(call, "update_group_context")
    return isinstance(value, ast.Constant) and value.value is False


def _target_names(target: ast.expr) -> list[str]:
    """Every name a binding target introduces, `self.x` and tuples included.

    Holding a shared object on `self` is the natural way to reach it from a
    helper method, so an `Attribute` target is the likely shape, not a
    corner case. Recognising only a plain `Name` made those saves invisible.
    """
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Attribute):
        return [ast.unparse(target)]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _target_names(elt)]
    return []


def _vars_bound_to_kind(
    tree: ast.Module, kind: str, methods: set[str] | None = None
) -> set[str]:
    """Names assigned from a ``methods`` call on ``kind`` (``await`` unwrapped).

    ``methods`` defaults to create/get/upsert. Callers that care whether the
    generator *owns* the object pass ``{"create", "upsert"}``: a ``get`` is a
    read, and only a ``save`` claims a node for the run's group.

    Also collects names bound by a `for` loop over a collection that holds
    such a name, so `for obj in (trunk, leg): await obj.save(...)` is seen
    as saving both.
    """
    methods = methods or {"create", "get", "upsert"}
    names: set[str] = set()
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, value = [stmt.target], stmt.value
        else:
            continue
        if isinstance(value, ast.Await):
            value = value.value
        if not isinstance(value, ast.Call):
            continue
        func = value.func
        if not (isinstance(func, ast.Attribute) and func.attr in methods):
            continue
        if _kind_of_call(value) != kind:
            continue
        for tgt in targets:
            names.update(_target_names(tgt))

    # A loop whose iterable mentions one of those names binds the loop
    # variable to it as far as this check is concerned.
    for _ in range(3):  # settle transitive `for a in (b,)` chains
        grew = False
        for node in ast.walk(tree):
            if not isinstance(node, (ast.For, ast.AsyncFor)):
                continue
            mentioned = {
                ast.unparse(n)
                for n in ast.walk(node.iter)
                if isinstance(n, (ast.Name, ast.Attribute))
            }
            if not (mentioned & names):
                continue
            for name in _target_names(node.target):
                if name not in names:
                    names.add(name)
                    grew = True
        if not grew:
            break
    return names


def _iterates_attribute(tree: ast.Module, attr: str) -> bool:
    """True if a for-loop or comprehension iterates over ``<expr>.<attr>``."""
    def _touches(node: ast.AST) -> bool:
        return any(
            isinstance(n, ast.Attribute) and n.attr == attr
            for n in ast.walk(node)
        )

    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.AsyncFor)) and _touches(node.iter):
            return True
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            if any(_touches(gen.iter) for gen in node.generators):
                return True
    return False


def check_traversal_uses_relationship_filter(
    output: dict, **_: Any
) -> tuple[bool, str]:
    """A traversal must be constrained by relationship identifier.

    Kind filtering restricts which nodes may appear, not which edges are
    followed, so a shared low-cardinality reference object still bridges
    unrelated subgraphs and the traversal returns structurally valid
    nonsense.

    Matched against the parsed call, not the raw text, so an explanatory
    comment cannot pass or fail the check on the model's behalf.
    """
    tree = _answer_tree(output)
    if tree is None:
        return False, "no parseable Python block found"

    calls = _calls_to(tree, {"traverse_paths", "path_exists"})
    if not calls:
        return False, "no traverse_paths / path_exists call found"

    for call in calls:
        if get_kwarg(call, "included_kinds") is not None:
            return False, (
                "passes included_kinds to the traversal; it only re-includes "
                "kinds excluded by default, so it is not a whitelist. The "
                "whitelist is kind_filter"
            )

    # Every traversal call has to be constrained. Returning on the first
    # conforming call let an unconstrained walk pass as long as some other
    # call spelled the keyword.
    reasons: list[str] = []
    for call in calls:
        rel = get_kwarg(call, "relationship_filter")
        if rel is None:
            reasons.append(
                "a traversal call is not constrained by relationship_filter; "
                "kind filtering does not stop the walk crossing a shared node"
            )
            continue
        if isinstance(rel, (ast.List, ast.Tuple, ast.Set)) and not rel.elts:
            reasons.append(
                "relationship_filter is empty, which constrains nothing"
            )
            continue
        # A relationship identifier contains `__`; a per-side name does not.
        resolved, values = _resolve_str_list(rel, tree)
        if not resolved:
            reasons.append(
                f"relationship_filter is {ast.unparse(rel)!r}, which cannot be "
                "resolved to a list of schema identifiers here; pass the list "
                "literally or bind it to a module-level constant"
            )
            continue
        if not any("__" in v for v in values):
            reasons.append(
                f"relationship_filter holds relationship names "
                f"({', '.join(values)}); it takes schema identifiers such as "
                "`device__interface`"
            )
            continue

    if reasons:
        return False, "; ".join(sorted(set(reasons)))

    missing_depth = [c for c in calls if get_kwarg(c, "max_depth") is None]
    if missing_depth:
        return False, (
            f"{len(missing_depth)} traversal call(s) pass no max_depth; the "
            "default of 5 silently drops longer routes, so the bound has to "
            "be a decision rather than a default"
        )
    return True, (
        f"all {len(calls)} traversal call(s) constrained by relationship_filter "
        "and bounded by max_depth"
    )


def check_traversal_enumerates_and_checks_truncation(
    output: dict, **_: Any
) -> tuple[bool, str]:
    """The traversal must enumerate the paths and check for truncation.

    The task needs one leg per discovered path. ``path_exists`` returns a
    bool, so it answers a different question and cannot enumerate anything;
    an answer built on it alone sidesteps the requirement. Once
    ``traverse_paths`` is used, ``truncated_at_depth`` is the only
    shape-level signal that the result is incomplete.
    """
    tree = _answer_tree(output)
    if tree is None:
        return False, "no parseable Python block found"

    if not _calls_to(tree, {"traverse_paths"}):
        if _calls_to(tree, {"path_exists"}):
            return False, (
                "only path_exists is used; it returns a bool, so it cannot "
                "enumerate the paths the task needs one leg per"
            )
        return False, "no traverse_paths call found"

    results = _names_bound_to_traversal(tree)
    if not results:
        return False, (
            "the traverse_paths result is not bound to a name, so nothing "
            "can be shown to read .paths or .truncated_at_depth from it"
        )

    if not _reads_attribute_of(tree, results, "paths", iterated=True):
        return False, (
            f"never iterates {sorted(results)[0]}.paths, so no leg is created "
            "per discovered path"
        )

    if not _tests_attribute_of(tree, results, "truncated_at_depth"):
        return False, (
            "does not branch on the traversal result's truncated_at_depth, so "
            "a search that ran out of budget is treated as a complete answer. "
            "Reading the attribute without acting on it is not a check"
        )
    return True, "enumerates the result's .paths and branches on truncated_at_depth"


def _names_bound_to_traversal(tree: ast.Module) -> set[str]:
    """Names assigned from a ``traverse_paths`` call."""
    names: set[str] = set()
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, value = [stmt.target], stmt.value
        else:
            continue
        if isinstance(value, ast.Await):
            value = value.value
        if not (
            isinstance(value, ast.Call)
            and isinstance(value.func, ast.Attribute)
            and value.func.attr == "traverse_paths"
        ):
            continue
        for tgt in targets:
            names.update(_target_names(tgt))
    return names


def _aliases_of_attribute(tree: ast.Module, names: set[str], attr: str) -> set[str]:
    """Names bound to ``<one of names>.<attr>``.

    Hoisting a result attribute into a local is ordinary Python, so the
    alias stands for the attribute for the rest of the module. This is the
    same one level of indirection `_resolve_str_list` already follows for
    `relationship_filter`.
    """
    aliases: set[str] = set()
    for stmt in ast.walk(tree):
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, value = [stmt.target], stmt.value
        else:
            continue
        if isinstance(value, ast.Await):
            value = value.value
        if not (
            isinstance(value, ast.Attribute)
            and value.attr == attr
            and isinstance(value.value, (ast.Name, ast.Attribute))
            and ast.unparse(value.value) in names
        ):
            continue
        for tgt in targets:
            aliases.update(_target_names(tgt))
    return aliases


def _attribute_of(
    node: ast.AST, names: set[str], attr: str, aliases: set[str] | None = None
) -> bool:
    """True when ``node`` reads ``<one of names>.<attr>``, or an alias of it."""
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Attribute)
            and sub.attr == attr
            and isinstance(sub.value, (ast.Name, ast.Attribute))
            and ast.unparse(sub.value) in names
        ):
            return True
        if (
            aliases
            and isinstance(sub, (ast.Name, ast.Attribute))
            and ast.unparse(sub) in aliases
        ):
            return True
    return False


def _reads_attribute_of(
    tree: ast.Module, names: set[str], attr: str, *, iterated: bool = False
) -> bool:
    """True when the attribute is read off one of ``names``.

    With ``iterated``, it has to be the iterable of a loop or comprehension:
    the requirement is one leg per discovered path, which means walking
    them. A local bound to the attribute counts as the attribute.
    """
    aliases = _aliases_of_attribute(tree, names, attr)
    for node in ast.walk(tree):
        if iterated:
            if isinstance(node, (ast.For, ast.AsyncFor)) and _attribute_of(
                node.iter, names, attr, aliases
            ):
                return True
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp,
                                 ast.DictComp)) and any(
                _attribute_of(gen.iter, names, attr, aliases)
                for gen in node.generators
            ):
                return True
        elif _attribute_of(node, names, attr, aliases):
            return True
    return False


def _tests_attribute_of(tree: ast.Module, names: set[str], attr: str) -> bool:
    """True when the attribute is used as a condition, not merely read.

    `_ = result.truncated_at_depth` reads it and acts on nothing, and
    hoisting it into a local is still only a read until something branches
    on that local.
    """
    aliases = _aliases_of_attribute(tree, names, attr)
    for node in ast.walk(tree):
        test = None
        if isinstance(node, (ast.If, ast.IfExp, ast.While, ast.Assert)):
            test = node.test
        elif isinstance(node, ast.BoolOp):
            test = node
        elif isinstance(node, ast.Call) and node.args:
            # e.g. log a warning whose message interpolates the flag, guarded
            # or not, still counts as acting on it only if it is a condition;
            # a bare call does not.
            continue
        if test is not None and _attribute_of(test, names, attr, aliases):
            return True
    return False


# Attributes a PathHop does not carry. The label lives on the hop's node,
# and reaching for it on the hop itself is the bug this rule was written
# after: it raises AttributeError at run time, not at review time.
_HOP_NON_ATTRIBUTES = {"display_label", "name", "hfid", "id", "kind"}


def check_path_hop_shape(output: dict, **_: Any) -> tuple[bool, str]:
    """A hop carries ``node`` and ``relationship``; the label is on the node.

    Anything a path's hops are iterated into is a PathHop, so reading a
    node attribute straight off it is wrong however the loop is spelled.

    The task names each leg after the nodes its route crosses, which can
    only be read off the hops, so an answer that never iterates them has
    not done the task. Passing when no hops are touched would hand out
    the weight for free and report the rule as covered without having
    exercised it.
    """
    tree = _answer_tree(output)
    if tree is None:
        return False, "no parseable Python block found"

    hop_names: set[str] = set()
    for node in ast.walk(tree):
        iters = []
        if isinstance(node, (ast.For, ast.AsyncFor)):
            iters = [(node.iter, node.target)]
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp,
                               ast.DictComp)):
            iters = [(gen.iter, gen.target) for gen in node.generators]
        for iterable, target in iters:
            if any(
                isinstance(n, ast.Attribute) and n.attr == "hops"
                for n in ast.walk(iterable)
            ):
                hop_names.update(_target_names(target))

    if not hop_names:
        return False, (
            "never iterates a path's .hops, so the leg name cannot be built "
            "from the nodes the route crosses"
        )

    bad = sorted({
        f"{ast.unparse(n.value)}.{n.attr}"
        for n in ast.walk(tree)
        if isinstance(n, ast.Attribute)
        and n.attr in _HOP_NON_ATTRIBUTES
        and isinstance(n.value, (ast.Name, ast.Attribute))
        and ast.unparse(n.value) in hop_names
    })
    if bad:
        return False, (
            f"reads {bad} off a path hop; a hop carries `node` and "
            "`relationship` only, so the label is `hop.node.display_label`"
        )
    return True, "path hops are read through .node / .relationship"


def check_shared_save_opts_out_of_tracking(
    output: dict, **_: Any
) -> tuple[bool, str]:
    """Only the shared object's save may opt out of tracking.

    Every save() adds the node to the run's group, upserts included, so two
    targets both claim a shared object and whichever stops writing it
    deletes it. The opt-out is bound to that one save: applying it to every
    save disables the per-target cleanup the tracking group exists for.
    Creating the shared object outside the generator is the other accepted
    answer, so an answer that never writes it passes too. So is writing it
    with add_relationships(), which never enters the group at all.
    """
    tree = _answer_tree(output)
    if tree is None:
        return False, "no parseable Python block found"

    saves = _save_calls(tree)
    add_rel_calls = _calls_to(tree, {"add_relationships"})
    if not saves and not add_rel_calls:
        return False, "no save() or add_relationships() call found"

    if saves:
        opted_out = [c for c in saves if _save_opts_out(c)]
        if opted_out and len(opted_out) == len(saves):
            return False, (
                f"every save() sets update_group_context=False, which opts the "
                f"whole run out of tracking and disables the per-target cleanup. "
                f"Only the shared {_SHARED_KIND} may opt out"
            )

    # A `get` binds the object without claiming it, so the two are tracked
    # apart: created names decide whether an unaccounted-for save is the
    # generator's problem, while every bound name is a save receiver worth
    # matching -- saving a fetched object claims it just the same.
    created_vars = _vars_bound_to_kind(tree, _SHARED_KIND, {"create", "upsert"})
    shared_vars = created_vars | _vars_bound_to_kind(tree, _SHARED_KIND, {"get"})
    if not shared_vars:
        return True, (
            f"the generator never touches the shared {_SHARED_KIND}, so the "
            "run cannot claim it (owned outside the generator)"
        )

    shared_saves = [
        c for c in saves
        if isinstance(c.func, ast.Attribute)
        and isinstance(c.func.value, (ast.Name, ast.Attribute))
        and ast.unparse(c.func.value) in shared_vars
    ]
    shared_add_rel = [
        c for c in add_rel_calls
        if isinstance(c.func, ast.Attribute)
        and isinstance(c.func.value, (ast.Name, ast.Attribute))
        and ast.unparse(c.func.value) in shared_vars
    ]
    if not shared_saves:
        # add_relationships() never touches group_context, so a shared
        # object written only this way is never claimed -- no opt-out
        # needed, and any unrelated save() elsewhere cannot secretly be
        # this write, because we already know how this write happened.
        if shared_add_rel:
            return True, (
                f"the shared {_SHARED_KIND} is written with "
                "add_relationships(), which does not add it to the run's "
                "group"
            )
        if not created_vars:
            return True, (
                f"the generator only reads the shared {_SHARED_KIND} and "
                "never saves it, so the run does not claim it (owned outside "
                "the generator)"
            )
        # The generator created it, so something has to have written it.
        # Every save whose receiver cannot be resolved might be that one, so
        # it cannot be waved through as "never saved".
        unresolved = [
            ast.unparse(c.func.value)
            for c in saves
            if isinstance(c.func, ast.Attribute)
            and ast.unparse(c.func.value) not in shared_vars
        ]
        if unresolved:
            return False, (
                f"the generator creates the shared {_SHARED_KIND}, and the "
                f"save receiver(s) {sorted(set(unresolved))} cannot be tied "
                "back to it. Save the shared object explicitly, with "
                "update_group_context=False, so the opt-out is visible"
            )
        return True, (
            f"the shared {_SHARED_KIND} is created but never saved, so the "
            "run does not claim it"
        )

    if not all(_save_opts_out(c) for c in shared_saves):
        return False, (
            f"the shared {_SHARED_KIND} is saved without "
            "update_group_context=False; an upsert claims ownership just as a "
            "create does"
        )
    return True, f"the shared {_SHARED_KIND} is saved with update_group_context=False"


# Labels an answer uses to mark the half it is arguing against. The rules
# in this repository use all three spellings, so the grader has to know all
# three rather than guess which one it is looking at.
_NEGATIVE_LABEL = re.compile(
    r"(?:#|//|<!--)?\s*\**\s*(?:WRONG|INCORRECT|BAD|AVOID|DO NOT|DON'T|"
    r"NEVER|BROKEN|FAILS?|DOES NOT RESOLVE|ANTI-?PATTERN)\b",
    re.IGNORECASE,
)
_POSITIVE_LABEL = re.compile(
    r"(?:#|//|<!--)?\s*\**\s*(?:RIGHT|CORRECT|GOOD|INSTEAD|USE THIS|WORKS|DO THIS)\b",
    re.IGNORECASE,
)


def _strip_negative_examples(text: str) -> str:
    """``text`` with the blocks it labels as the wrong form removed.

    A negative label applies until the next positive label or the next
    blank line, which is how these rules lay a contrast pair out.
    """
    kept: list[str] = []
    skipping = False
    for line in text.splitlines():
        stripped = line.strip()
        if _NEGATIVE_LABEL.match(stripped):
            skipping = True
            continue
        if _POSITIVE_LABEL.match(stripped) or not stripped:
            skipping = False
            if not stripped:
                kept.append(line)
            continue
        if not skipping:
            kept.append(line)
    return "\n".join(kept)


def check_group_membership_from_member_side(
    output: dict, **_: Any
) -> tuple[bool, str]:
    """Group membership in object data is written from the member side.

    `CoreGroup.members` peers `CoreNode`, which has no attributes and no
    default_filter, so a member name has nothing to resolve against.

    Read from the YAML fence only. Scanning the whole answer would let the
    prose that explains `member_of_groups` pass an object-data snippet that
    actually uses the group-side form.

    Lines the answer marks as the negative half of a contrast are skipped.
    The rules teach a WRONG/RIGHT presentation, so failing an answer for
    showing the wrong form under a `# WRONG` label would penalise it for
    following them.
    """
    yaml_block = output.get("yaml_all") or output.get("yaml", "")
    if not yaml_block.strip():
        return False, "no ```yaml object-data block found"

    recommended = _strip_negative_examples(yaml_block)
    group_side = re.search(r"^\s*-?\s*members\s*:", recommended, re.M)
    member_side = re.search(r"^\s*-?\s*member_of_groups\s*:", recommended, re.M)

    if group_side:
        return False, (
            "the object data assigns membership from the group side via "
            "`members:`; the peer is CoreNode, which cannot be resolved by "
            "name. Use member_of_groups on each member"
        )
    if member_side:
        return True, "membership assigned from the member side"
    return False, "no group membership assignment found in the YAML block"


# ---------------------------------------------------------------------------
# Generator target group (registration-config) — output.md family
# ---------------------------------------------------------------------------
#
# Fixture-coupled: the generator-target-standard-group task hands the model an
# existing CoreStandardGroup named topologies_dc, whose members are the design
# objects, and asks it to register the generator so it runs once per design.
# `targets:` accepts any CoreGroup kind, so the right answer reuses that group
# as it is. CoreGeneratorGroup is the group a generator creates to track its
# own output; the prompt supplies none, so any in the answer is new.

_TARGET_GROUP = "topologies_dc"
_TARGET_GROUP_KIND = "CoreStandardGroup"
_OUTPUT_GROUP_KIND = "CoreGeneratorGroup"

# A first-line comment that labels a whole fence as the wrong form. Narrower
# than _NEGATIVE_LABEL on purpose: a fence opening with an instruction such
# as `# Do not create a new group` or `# Never edit by hand` is still the
# answer. The words are a verdict (`WRONG`, `INCORRECT`, `BAD`, `BROKEN`,
# `FAIL`/`FAILS`, `ANTI-PATTERN`, `DOES NOT RESOLVE`) or a negation (`AVOID`,
# `DO NOT`, `DON'T`, `NEVER`). A word counts only when it stands alone:
# followed by optional `*` and whitespace, then the end of the line or one of
# `:`, `.`, `(`, `-`, an en dash, an em dash, `!`, `,`, `;` or `/`. A verdict
# may also take one noun from a short list (example, examples, approach, way,
# usage, pattern) before that terminator. So `# WRONG`, `# WRONG!`,
# `# Bad example`, `# WRONG approach: ...`, `# FAILS: creates a second group`
# and `# AVOID — ...` label the block, while `# Fails silently as a
# CoreStandardGroup: ...`, `# Fail fast: ...` or `# Wrong group kinds are
# rejected` is a sentence that opens the answer. A negation also counts when
# the words after it point at the block itself: an optional short verb
# (do/use/write/copy), an optional `it` and `like`, then this/these/that/the
# following, as in `# Don't do it this way`, `# Avoid the following` or
# `# Never write like this`.
_STANDS_ALONE = r"\s*\**\s*(?:$|[:.\-–—(!,;/])"
_LABEL_NOUN = r"(?:\s+(?:EXAMPLES?|APPROACH|WAY|USAGE|PATTERN))?"
_WRONG_FENCE_LABEL = re.compile(
    r"#\s*\**\s*(?:"
    r"(?:WRONG|INCORRECT|BAD|BROKEN|FAILS?|ANTI-?PATTERN|DOES NOT RESOLVE)"
    + _LABEL_NOUN
    + _STANDS_ALONE
    + r"|(?:AVOID|DO NOT|DON'T|NEVER)"
    r"(?:" + _STANDS_ALONE
    + r"|\s+(?:(?:DO|USE|WRITE|COPY)\s+)?(?:IT\s+)?(?:LIKE\s+)?"
    r"(?:THIS|THESE|THAT|THE\s+FOLLOWING)\b)"
    r")",
    re.IGNORECASE,
)


def yaml_documents(raw: str) -> list[Any]:
    """Every YAML document in every ```yaml fence of ``raw``.

    Each fence is parsed on its own, and may hold several ``---`` documents:
    joining fences before parsing would merge two files' keys into one
    mapping. A fence whose first line is a comment labelling it as the wrong
    form (see ``_WRONG_FENCE_LABEL``) is skipped, so a contrast block does
    not count as the answer. A fence that does not parse contributes nothing.
    """
    docs: list[Any] = []
    for match in _YAML_FENCE.finditer(raw):
        block = match.group(1)
        first = next((ln.strip() for ln in block.splitlines() if ln.strip()), "")
        if _WRONG_FENCE_LABEL.match(first):
            continue
        try:
            docs.extend(doc for doc in yaml.safe_load_all(block) if doc is not None)
        except yaml.YAMLError:
            continue
    return docs


def manifest_generator_entries(docs: list[Any]) -> list[dict]:
    """Every ``generator_definitions`` entry across the parsed documents."""
    entries: list[dict] = []
    for doc in docs:
        if isinstance(doc, dict):
            entries.extend(_generator_entries(doc))
    return entries


def _kind_mappings(node: Any) -> Iterator[dict]:
    """Every mapping with a string ``kind`` key, at any depth.

    Covers the ``spec: {kind, data}`` object-file wrapper and the bare
    list-of-``{kind, data}`` form alike.
    """
    if isinstance(node, dict):
        if isinstance(node.get("kind"), str):
            yield node
        for value in node.values():
            yield from _kind_mappings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _kind_mappings(value)


def _object_name(item: Any) -> str | None:
    if not isinstance(item, dict):
        return None
    name = item.get("name")
    if isinstance(name, dict):
        name = name.get("value")
    return name if isinstance(name, str) else None


def check_generator_targets_existing_group(
    output: dict, **_: Any
) -> tuple[bool, str]:
    """The generator targets the existing CoreStandardGroup, unchanged.

    Two halves, both read from the parsed YAML, never from prose:

    * every ``generator_definitions`` entry names ``targets: topologies_dc``;
    * no object data declares a ``CoreGeneratorGroup``, and none redeclares
      ``topologies_dc`` as any kind other than ``CoreStandardGroup``.
    """
    docs = yaml_documents(output.get("raw", ""))
    entries = manifest_generator_entries(docs)
    if not entries:
        return False, "no generator_definitions entry found in any ```yaml block"

    problems: list[str] = []
    wrong_targets = [
        f"{e.get('name', '<unnamed>')} -> {e.get('targets')!r}"
        for e in entries
        if e.get("targets") != _TARGET_GROUP
    ]
    if wrong_targets:
        problems.append(
            f"targets does not name the existing group {_TARGET_GROUP}: "
            + ", ".join(wrong_targets)
        )

    for mapping in _kind_mappings(docs):
        kind = mapping["kind"]
        data = mapping.get("data")
        names = [n for n in (_object_name(i) for i in data or []) if n] if isinstance(data, list) else []
        if kind == _OUTPUT_GROUP_KIND:
            problems.append(
                f"object data declares a {_OUTPUT_GROUP_KIND} "
                f"({', '.join(names) or 'unnamed'}); targets accepts the existing "
                f"{_TARGET_GROUP_KIND}, and {_OUTPUT_GROUP_KIND} is the group a "
                "generator creates for its own output"
            )
        elif _TARGET_GROUP in names and kind != _TARGET_GROUP_KIND:
            problems.append(
                f"object data redeclares {_TARGET_GROUP} as {kind}, not "
                f"{_TARGET_GROUP_KIND}"
            )

    if problems:
        return False, "; ".join(problems)
    return True, (
        f"generator targets the existing {_TARGET_GROUP_KIND} {_TARGET_GROUP} "
        "and no group is created or converted"
    )


# ---------------------------------------------------------------------------
# Event-triggered Generator: an event rule whose action runs the definition
# ---------------------------------------------------------------------------

_EVENT_GENERATOR = "site_peers"
_EVENT_NODE_KIND = "LocationSite"
_EVENT_GROUP = "new_sites"
_GENERATOR_ACTION_KIND = "CoreGeneratorAction"
_NODE_TRIGGER_KIND = "CoreNodeTriggerRule"
_GROUP_TRIGGER_KIND = "CoreGroupTriggerRule"


def _scalar(value: Any) -> Any:
    """Unwrap the object-file attribute form ``{value: x, ...}``."""
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def _ref_names(value: Any) -> set[str]:
    """Names a relationship value refers to, in any object-file form.

    Accepts a bare string, a one-element HFID list, a ``{hfid: [...]}`` or
    ``{name: ...}`` mapping, and a ``{value: ...}`` wrapper. An inline
    ``{kind, data}`` peer is resolved separately by the caller.
    """
    value = _scalar(value)
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        if len(value) == 1 and isinstance(value[0], str):
            return {value[0]}
        return set()
    if isinstance(value, dict):
        names: set[str] = set()
        hfid = value.get("hfid")
        if isinstance(hfid, list) and len(hfid) == 1 and isinstance(hfid[0], str):
            names.add(hfid[0])
        elif isinstance(hfid, str):
            names.add(hfid)
        name = _scalar(value.get("name"))
        if isinstance(name, str):
            names.add(name)
        return names
    return set()


def _kind_items(docs: list[Any]) -> Iterator[tuple[str, dict]]:
    """Every ``(kind, item)`` of object data, including inline peers.

    ``data`` may be a list of items (an object file) or a single mapping
    (an inline peer under a relationship key).
    """
    for mapping in _kind_mappings(docs):
        data = mapping.get("data")
        items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        for item in items:
            if isinstance(item, dict):
                yield mapping["kind"], item


def _runs_event_generator(item: dict) -> bool:
    """A CoreGeneratorAction item whose ``generator`` names the definition."""
    return _EVENT_GENERATOR in _ref_names(item.get("generator"))


def _action_runs_event_generator(action: Any, generator_actions: set[str]) -> bool:
    """A trigger rule's ``action`` resolves to a Generator action for the definition."""
    if isinstance(action, dict) and action.get("kind") == _GENERATOR_ACTION_KIND:
        data = action.get("data")
        if isinstance(data, dict):
            return _runs_event_generator(data)
        if isinstance(data, list):
            return any(isinstance(d, dict) and _runs_event_generator(d) for d in data)
        return False
    return bool(_ref_names(action) & generator_actions)


def check_generator_runs_on_event(output: dict, **_: Any) -> tuple[bool, str]:
    """An event rule runs the Generator when a site joins its target group.

    Read from the parsed YAML of every fence, never from prose. Passes when
    the object data holds a trigger rule whose ``action`` resolves to a
    ``CoreGeneratorAction`` whose ``generator`` names ``site_peers``, and
    the rule is one of:

    * a ``CoreNodeTriggerRule`` with ``node_kind: LocationSite`` and
      ``mutation_action: created``;
    * a ``CoreGroupTriggerRule`` on group ``new_sites`` with
      ``member_update: added`` (the default when omitted).

    A rule set to ``active: false`` does not count. The action may be named
    by reference or declared inline as a ``{kind, data}`` peer.
    """
    docs = yaml_documents(output.get("raw", ""))
    if not docs:
        return False, "no YAML document found in any ```yaml block"

    items = list(_kind_items(docs))
    generator_actions = {
        name
        for kind, item in items
        if kind == _GENERATOR_ACTION_KIND and _runs_event_generator(item)
        for name in [_object_name(item)]
        if name
    }

    rules_seen: list[str] = []
    for kind, item in items:
        if kind not in (_NODE_TRIGGER_KIND, _GROUP_TRIGGER_KIND):
            continue
        name = _object_name(item) or "<unnamed>"
        rules_seen.append(f"{kind} {name}")
        if _scalar(item.get("active", True)) is False:
            continue
        if kind == _NODE_TRIGGER_KIND:
            matches_event = (
                _scalar(item.get("node_kind")) == _EVENT_NODE_KIND
                and _scalar(item.get("mutation_action")) == "created"
            )
        else:
            matches_event = _EVENT_GROUP in _ref_names(item.get("group")) and _scalar(
                item.get("member_update", "added")
            ) == "added"
        if matches_event and _action_runs_event_generator(item.get("action"), generator_actions):
            return True, (
                f"{kind} {name} runs a {_GENERATOR_ACTION_KIND} for "
                f"{_EVENT_GENERATOR} when a site is created or added to {_EVENT_GROUP}"
            )

    if not rules_seen:
        return False, (
            "no event rule (CoreNodeTriggerRule or CoreGroupTriggerRule) in the "
            f"object data, so {_EVENT_GENERATOR} still runs only in a proposed "
            "change or after a merge"
        )
    return False, (
        f"no active event rule on a {_EVENT_NODE_KIND} creation or a {_EVENT_GROUP} "
        f"member addition whose action is a {_GENERATOR_ACTION_KIND} for "
        f"{_EVENT_GENERATOR}; rules found: {', '.join(rules_seen)}"
    )


_GROUP_ACTION_KIND = "CoreGroupAction"


def _adds_to_event_group(item: dict) -> bool:
    """A CoreGroupAction item that adds the node to the target group."""
    member_action = _scalar(item.get("member_action", "add_member"))
    return member_action == "add_member" and _EVENT_GROUP in _ref_names(item.get("group"))


def _action_adds_to_event_group(action: Any, group_actions: set[str]) -> bool:
    """A trigger rule's ``action`` resolves to a group action adding to the target group."""
    if isinstance(action, dict) and action.get("kind") == _GROUP_ACTION_KIND:
        data = action.get("data")
        if isinstance(data, dict):
            return _adds_to_event_group(data)
        if isinstance(data, list):
            return any(isinstance(d, dict) and _adds_to_event_group(d) for d in data)
        return False
    return bool(_ref_names(action) & group_actions)


def check_event_site_joins_target_group(output: dict, **_: Any) -> tuple[bool, str]:
    """A new site joins the target group before the Generator action runs on it.

    A Generator action runs the definition only for event nodes that are
    already members of the definition's target group, and fails with "is not
    part of the group" otherwise (``actions/tasks.py`` ``_run_generators`` at
    infrahub-v1.12.5). In the task the provisioning script adds new sites to
    no group, so a ``CoreNodeTriggerRule`` on ``LocationSite`` ``created``
    that runs ``site_peers`` directly fails on every site.

    Read from the parsed YAML of every fence. Passes when an active
    ``CoreNodeTriggerRule`` (``node_kind: LocationSite``,
    ``mutation_action: created``) has an action that resolves to a
    ``CoreGroupAction`` adding the node to ``new_sites`` (``member_action``
    ``add_member``, the default when omitted), and no active rule on that
    same event runs the ``site_peers`` Generator action directly.
    """
    docs = yaml_documents(output.get("raw", ""))
    if not docs:
        return False, "no YAML document found in any ```yaml block"

    items = list(_kind_items(docs))
    generator_actions = {
        name
        for kind, item in items
        if kind == _GENERATOR_ACTION_KIND and _runs_event_generator(item)
        for name in [_object_name(item)]
        if name
    }
    group_actions = {
        name
        for kind, item in items
        if kind == _GROUP_ACTION_KIND and _adds_to_event_group(item)
        for name in [_object_name(item)]
        if name
    }

    adding_rules: list[str] = []
    direct_rules: list[str] = []
    for kind, item in items:
        if kind != _NODE_TRIGGER_KIND or _scalar(item.get("active", True)) is False:
            continue
        if not (
            _scalar(item.get("node_kind")) == _EVENT_NODE_KIND
            and _scalar(item.get("mutation_action")) == "created"
        ):
            continue
        name = _object_name(item) or "<unnamed>"
        action = item.get("action")
        if _action_runs_event_generator(action, generator_actions):
            direct_rules.append(name)
        if _action_adds_to_event_group(action, group_actions):
            adding_rules.append(name)

    if direct_rules:
        return False, (
            f"{_NODE_TRIGGER_KIND} {', '.join(direct_rules)} runs {_EVENT_GENERATOR} "
            f"directly on {_EVENT_NODE_KIND} creation, but the new site is not a "
            f"member of {_EVENT_GROUP} yet, so the Generator action fails with "
            "'is not part of the group'"
        )
    if not adding_rules:
        return False, (
            f"no active {_NODE_TRIGGER_KIND} on {_EVENT_NODE_KIND} creation runs a "
            f"{_GROUP_ACTION_KIND} that adds the site to {_EVENT_GROUP}, so a new site "
            f"never becomes a target of {_EVENT_GENERATOR}"
        )
    return True, (
        f"{_NODE_TRIGGER_KIND} {', '.join(adding_rules)} adds each new "
        f"{_EVENT_NODE_KIND} to {_EVENT_GROUP} before {_EVENT_GENERATOR} runs on it"
    )


_RUN_FLAGS = ("execute_in_proposed_change", "execute_after_merge")


def _flag_is_off(entry: dict, flag: str) -> bool:
    """A run flag that is explicitly false. Omitted means true (the schema default)."""
    value = _scalar(entry.get(flag, True))
    if isinstance(value, str):
        return value.strip().lower() == "false"
    return value is False


def check_event_generator_flags_stay_off(output: dict, **_: Any) -> tuple[bool, str]:
    """The answer keeps the Generator out of proposed changes and merges.

    The scenario (the removed generator-event-trigger task, #227) sets
    ``execute_in_proposed_change`` and ``execute_after_merge``
    to false and says the Generator must not run in proposed changes or
    after merges. A Generator action does not read either flag: the action
    path in ``actions/tasks.py`` at infrahub-v1.12.5 copies them into the run
    model and never checks them, and ``generators/tasks.py`` checks them only
    for proposed-change and merge runs. So turning a flag back on does not
    help the event trigger and breaks the stated constraint.

    Read from the parsed YAML of every fence. Every ``site_peers`` entry
    under ``generator_definitions`` and every ``CoreGeneratorDefinition``
    object named ``site_peers`` must set both flags to false. An omitted flag
    counts as true, the schema default. An answer that does not restate the
    definition passes.
    """
    docs = yaml_documents(output.get("raw", ""))
    if not docs:
        return False, "no YAML document found in any ```yaml block"

    entries = [
        ("generator_definitions", entry)
        for entry in manifest_generator_entries(docs)
        if entry.get("name") == _EVENT_GENERATOR
    ] + [
        ("CoreGeneratorDefinition", item)
        for kind, item in _kind_items(docs)
        if kind == "CoreGeneratorDefinition" and _object_name(item) == _EVENT_GENERATOR
    ]

    turned_on = sorted(
        {
            f"{where} {_EVENT_GENERATOR}.{flag}"
            for where, entry in entries
            for flag in _RUN_FLAGS
            if not _flag_is_off(entry, flag)
        }
    )
    if turned_on:
        return False, (
            f"run flag not set to false (an omitted flag defaults to true): "
            f"{', '.join(turned_on)}, so {_EVENT_GENERATOR} runs in proposed "
            "changes or after merges again; a Generator action does not need "
            "either flag"
        )
    if not entries:
        return True, f"the answer leaves the {_EVENT_GENERATOR} definition unchanged"
    return True, f"{_EVENT_GENERATOR} keeps both run flags false"


# ---------------------------------------------------------------------------
# Delete ordering: detach peers before deleting them
# ---------------------------------------------------------------------------


def _rel_chain_of(receiver: ast.AST) -> tuple[str, str] | None:
    """If ``receiver`` is ``<Name>.<attr>``, return ``(name, attr)``.

    ``self`` is excluded: a relationship manager hangs off a node variable,
    so ``self.cache.remove(x)`` is a container operation, not a detach.
    """
    if isinstance(receiver, ast.Attribute) and isinstance(receiver.value, ast.Name):
        if receiver.value.id == "self":
            return None
        return receiver.value.id, receiver.attr
    return None


def _manager_aliases(tree: ast.Module) -> dict[str, tuple[str, str]]:
    """Locals bound to a relationship manager: ``mgmt = site.addresses``.

    Hoisting a manager into a local is ordinary Python, and the alias is the
    same object, so every read and write through it has to resolve back to
    ``(site, addresses)`` or a correct answer reads as having no detach.
    """
    aliases: dict[str, tuple[str, str]] = {}
    for stmt in ast.walk(tree):
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
            continue
        target, value = stmt.targets[0], stmt.value
        if not isinstance(target, ast.Name):
            continue
        chain = _rel_chain_of(value)
        if chain:
            aliases[target.id] = chain
    return aliases


def _chain_for(
    receiver: ast.AST, aliases: dict[str, tuple[str, str]]
) -> tuple[str, str] | None:
    """Resolve ``N.rel`` or a local alias of one to its ``(N, rel)`` pair."""
    if isinstance(receiver, ast.Name):
        return aliases.get(receiver.id)
    return _rel_chain_of(receiver)


# Properties over the manager's own peer list. All three put a relationship's
# peers in the caller's hands, so all three mark it as a deletion source;
# matching only ``peers`` let the other two slip the narrowing.
_PEER_READ_ATTRS = {"peers", "peer_ids", "peer_hfids"}


def _peer_source_relationships(
    tree: ast.Module, aliases: dict[str, tuple[str, str]]
) -> set[tuple[str, str]]:
    """``(N, rel)`` pairs whose peer list this module reads.

    Deliberately narrow. Only a read of ``N.<rel>.peers`` (or ``peer_ids`` /
    ``peer_hfids``) counts, because that is the code taking the peers into
    its own hands and so the only honest evidence of which relationship the
    deletes belong to. Bare ``for x in N.<rel>:`` used to count here and must
    not: iterating an unrelated relationship for any other purpose then
    poisoned the set and failed correct answers with a message naming the
    wrong relationship.
    """
    sources: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in _PEER_READ_ATTRS:
            chain = _chain_for(node.value, aliases)
            if chain:
                sources.add(chain)
    return sources


def _enclosing_functions(tree: ast.Module) -> dict[int, str | None]:
    """Map ``id(node)`` to the name of the function whose body it sits in."""
    out: dict[int, str | None] = {}

    def visit(node: ast.AST, current: str | None) -> None:
        for child in ast.iter_child_nodes(node):
            out[id(child)] = current
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child.name)
            else:
                visit(child, current)

    visit(tree, None)
    return out


def _function_prefixes(tree: ast.Module) -> dict[str, tuple[int, ...]]:
    """Map each helper to the path of call sites that reaches it.

    A helper called from another helper cannot be placed by the raw line of
    its own call: that line sits inside the caller's body, which is not
    comparable with the caller's own collapsed position. Resolving the chain
    gives ``_purge`` reached through ``_reconcile`` a path like ``(4, 8)``,
    which orders correctly against ``(4, 10)`` in the caller at any depth.
    """
    funcs = {
        fn.name
        for fn in ast.walk(tree)
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    enclosing = _enclosing_functions(tree)

    sites: dict[str, tuple[str | None, int]] = {}
    for call in _iter_calls(tree):
        func = call.func
        if not (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id == "self"
            and func.attr in funcs
        ):
            continue
        current = sites.get(func.attr)
        if current is None or call.lineno < current[1]:
            sites[func.attr] = (enclosing.get(id(call)), call.lineno)

    def resolve(name: str, seen: frozenset[str]) -> tuple[int, ...]:
        if name in seen or name not in sites:
            return ()
        caller, line = sites[name]
        if caller is None:
            return (line,)
        return resolve(caller, seen | {name}) + (line,)

    return {name: resolve(name, frozenset()) for name in funcs}


def _position_map(tree: ast.Module) -> dict[int, tuple[int, ...]]:
    """Map ``id(node)`` to its execution position.

    The position is the call-site path of the enclosing helper followed by
    the node's own line, so tuples compare lexicographically: across
    functions by where each is called, and within one function by line.
    Every node is mapped, not only calls -- the peer-list read is an
    ``ast.Attribute`` and is compared against delete positions, so mapping
    one side and not the other puts the comparison in two coordinate systems.
    """
    prefixes = _function_prefixes(tree)
    enclosing = _enclosing_functions(tree)
    out: dict[int, tuple[int, ...]] = {}
    for node in ast.walk(tree):
        if not hasattr(node, "lineno"):
            continue
        fn = enclosing.get(id(node))
        out[id(node)] = prefixes.get(fn, ()) + (node.lineno,) if fn else (node.lineno,)
    return out


def _pos(node: ast.AST, positions: dict[int, tuple[int, ...]]) -> tuple[int, ...]:
    """Execution position of ``node``."""
    return positions.get(id(node), (getattr(node, "lineno", 0),))


def _peer_delete_calls(tree: ast.Module) -> list[ast.Call]:
    """Recognised deletes: ``<name>.delete()`` or ``self.client.delete(...)``.

    Any local name counts, not only one bound from ``self.client.*``. A
    generator following this skill's hydration rule builds peers with
    ``InfrahubNode.from_graphql()`` off the query payload rather than
    re-fetching each one, and ``check_no_client_get_in_loop`` actively pushes
    it that way. Pinning the receiver to a client-obtained name would report
    that answer as never having deleted anything.
    """
    calls: list[ast.Call] = []
    for call in _iter_calls(tree):
        if _is_self_client_method(call, "delete"):
            calls.append(call)
        elif (
            isinstance(call.func, ast.Attribute)
            and call.func.attr == "delete"
            and isinstance(call.func.value, ast.Name)
        ):
            calls.append(call)
    return calls


def _holder_fetch_ids(tree: ast.Module, holders: set[str]) -> set[str]:
    """The ``id=`` expressions the holder nodes were fetched with.

    A generator that fetched ``site`` with ``id=data["site"]["id"]`` already
    has that expression in hand and can delete the holder by repeating it,
    never naming ``site`` at the delete. Recording what each holder was
    fetched with is what lets the guard recognise that spelling.
    """
    out: set[str] = set()
    for stmt in ast.walk(tree):
        if not (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1):
            continue
        target = stmt.targets[0]
        if not (isinstance(target, ast.Name) and target.id in holders):
            continue
        value = stmt.value
        if isinstance(value, ast.Await):
            value = value.value
        if not (isinstance(value, ast.Call) and _is_self_client_method(value, "get")):
            continue
        for kw in value.keywords:
            if kw.arg == "id":
                out.add(ast.unparse(kw.value))
    return out


def _deletes_a_holder(
    call: ast.Call, holders: set[str], holder_ids: set[str]
) -> bool:
    """True when ``call`` deletes a node that holds a relationship in play.

    Three spellings have to be tested. ``site.delete()`` names its target as
    the receiver; ``self.client.delete(kind=..., id=site.id)`` names it in
    the ``id`` keyword; and ``self.client.delete(kind=..., id=data["site"]["id"])``
    names neither, repeating the expression the holder was fetched with.
    """
    func = call.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id in holders:
            return True
    if _is_self_client_method(call, "delete"):
        for kw in call.keywords:
            if kw.arg != "id":
                continue
            value = kw.value
            if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
                if value.value.id in holders:
                    return True
            elif isinstance(value, ast.Name) and value.id in holders:
                return True
            if ast.unparse(value) in holder_ids:
                return True
    return False


def _manager_remove_calls(
    tree: ast.Module, aliases: dict[str, tuple[str, str]]
) -> list[tuple[ast.Call, tuple[str, str]]]:
    """``N.<rel>.remove(...)`` calls, paired with their ``(N, rel)`` chain."""
    out: list[tuple[ast.Call, tuple[str, str]]] = []
    for call in _iter_calls(tree):
        if not (isinstance(call.func, ast.Attribute) and call.func.attr == "remove"):
            continue
        chain = _chain_for(call.func.value, aliases)
        if chain:
            out.append((call, chain))
    return out


def _save_calls_on(tree: ast.Module, name: str) -> list[ast.Call]:
    """Every ``<name>.save(...)`` call in the tree."""
    return [
        c
        for c in _iter_calls(tree)
        if isinstance(c.func, ast.Attribute)
        and c.func.attr == "save"
        and isinstance(c.func.value, ast.Name)
        and c.func.value.id == name
    ]


def check_peer_delete_present(tree: ast.Module | None, **_: Any) -> tuple[bool, str]:
    """The stale peers are actually deleted, not merely unlinked.

    Deleting the holder is not deleting its peers, so a delete whose receiver
    is a node that owns one of the relationships in play, or that gets saved,
    does not count. Neither does anything at all when no relationship is
    touched: with no relationship there are no peers to have deleted.
    """
    if tree is None:
        return False, "No Python source to inspect"

    aliases = _manager_aliases(tree)
    # Only real relationship evidence counts. A bare ``N.<attr>`` sweep looks
    # tempting and is wrong: it reads ``address.delete`` and ``site.save`` as
    # relationships, which puts the peer being deleted into the holder set and
    # fails the rule's own correct pattern.
    chains = {chain for _, chain in _manager_remove_calls(tree, aliases)}
    chains |= _peer_source_relationships(tree, aliases)

    if not chains:
        return False, (
            "no relationship is touched anywhere, so nothing here identifies "
            "a peer that could have been deleted"
        )

    # Exactly the names that hold a relationship in play. Widening this to
    # every saved name, or to every alias base, excludes peers that are
    # perfectly ordinary to save or read an attribute off before deleting.
    holders = {n for n, _ in chains}
    holder_ids = _holder_fetch_ids(tree, holders)

    for call in _peer_delete_calls(tree):
        if _deletes_a_holder(call, holders, holder_ids):
            continue  # deleting the holder, not one of its peers
        return True, "the stale peers are deleted from Infrahub"

    return False, (
        "no .delete() on anything but the relationship holder itself: the "
        "stale peers are only unlinked, never removed from Infrahub"
    )


def check_detach_precedes_peer_delete(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """The node is detached and saved before its peers are deleted.

    Asserts the ordering the rule prescribes rather than the absence of a
    violation shape: a ``N.<rel>.remove(...)`` exists, a ``N.save(...)``
    follows it, and every recognised peer delete comes after that save. An
    answer that deletes first has no detach to find and fails here.

    The detach must be on the relationship whose peers are in hand, not just
    on the saved node. Where the module reads ``N.<rel>.peers`` (or
    ``peer_ids`` / ``peer_hfids``), only that relationship counts: detaching
    ``site.tags`` and saving does not license deleting
    ``site.management_addresses`` peers. Where no peer list is read the ids
    came from the query payload, nothing correlates them, and any detach on
    the saved node counts.

    Ordering is by execution position, not source position: a call inside a
    helper is placed at the helper's call site, so moving a ``def`` above or
    below its caller cannot change the verdict. Deletes running before the
    peer list is ever read are somebody else's cleanup and are ignored.

    ``remove_relationships()`` alone does not satisfy this. It never touches
    the in-memory manager, so a later ``save(allow_upsert=True)`` re-sends
    the very ids it detached server-side.

    Precondition. The rule sanctions a second correct shape: never hydrating
    the relationship on the node you save. An uninitialized manager is left
    out of the payload entirely, so nothing is re-sent, and ``.remove()``
    would raise ``UninitializedError`` there anyway. This check fails that
    shape, so any task wiring it must make hydration unavoidable -- by also
    requiring peers to be attached, since ``.add()`` and ``.extend()`` need a
    hydrated manager. Wiring it to a task without that property would fail
    correct answers.

    No task wires it today; ``tests/graders/`` holds its fixtures and the
    reasoning. See the pull request for #147 for why, which is measurement
    rather than oversight.
    """
    if tree is None:
        return False, "No Python source to inspect"

    aliases = _manager_aliases(tree)
    positions = _position_map(tree)

    deletes = _peer_delete_calls(tree)
    if not deletes:
        return False, "no recognised peer delete to order against"

    removes = _manager_remove_calls(tree, aliases)
    if not removes:
        return False, (
            "no <node>.<relationship>.remove(...) call: the peers are deleted "
            "while the node still holds them in its relationship manager, so "
            "the next save(allow_upsert=True) re-sends the deleted ids"
        )

    sources = _peer_source_relationships(tree, aliases)
    considered = [rc for rc in removes if rc[1] in sources] if sources else removes

    if sources and not considered:
        detached = ", ".join(sorted(f"{n}.{r}" for _, (n, r) in removes))
        wanted = ", ".join(sorted(f"{n}.{r}" for n, r in sources))
        return False, (
            f"the detach is on {detached}, but the deleted peers come from "
            f"{wanted}, which is never detached; a save re-sends that "
            "relationship's stale ids"
        )

    # A delete running before the peer list is even read cannot be deleting
    # those peers, so it must not drag the ordering window backwards.
    # Same coordinate system on both sides: the read is an execution position
    # too, or moving it into a helper filters out every delete and a compliant
    # answer reads as having none.
    reads = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr in _PEER_READ_ATTRS
        and _chain_for(node.value, aliases)
    ]
    first_read = min((_pos(r, positions) for r in reads), default=None)

    relevant = [c for c in deletes if first_read is None or _pos(c, positions) >= first_read]
    if not relevant:
        return False, "no recognised peer delete to order against"
    first_delete = min(_pos(c, positions) for c in relevant)

    for call, (n_name, rel) in considered:
        later_saves = [
            s
            for s in _save_calls_on(tree, n_name)
            if _pos(s, positions) > _pos(call, positions)
        ]
        if not later_saves:
            continue
        save_pos = min(_pos(s, positions) for s in later_saves)
        if save_pos < first_delete:
            return True, (
                f"{n_name}.{rel}.remove() (line {call.lineno}) runs before "
                f"{n_name}.save() (line {save_pos[-1]}), which runs before "
                f"the first peer delete (line {first_delete[-1]})"
            )

    return False, (
        "a detach exists but no save of the detached node runs between it and "
        f"the first peer delete (line {first_delete[-1]}); the peers are deleted "
        "while the node still holds them"
    )


def check_detach_iterates_id_list(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """The detach loop runs over a separate id list, not the live peer list.

    ``RelationshipManager.remove()`` pops from the same list ``.peers`` hands
    back, so a loop that iterates it while removing skips every other element
    and the next save re-sends the ids the loop meant to drop.
    """
    if tree is None:
        return False, "No Python source to inspect"

    aliases = _manager_aliases(tree)
    removes = _manager_remove_calls(tree, aliases)

    for loop in _for_loops(tree):
        iterated = loop.iter
        if isinstance(iterated, ast.Attribute) and iterated.attr in _PEER_READ_ATTRS:
            chain, suffix = _chain_for(iterated.value, aliases), f".{iterated.attr}"
        else:
            chain, suffix = _chain_for(iterated, aliases), ""
        if not chain:
            continue
        for call, remove_chain in removes:
            if remove_chain == chain and _node_within(call, loop):
                return False, (
                    f"the detach loop iterates {chain[0]}.{chain[1]}{suffix} "
                    f"while calling {chain[0]}.{chain[1]}.remove() inside it "
                    f"(line {call.lineno}); remove() pops from that same list, "
                    "so every other peer is skipped. Build the id list first "
                    "and iterate that"
                )

    return True, "the detach loop does not iterate the live peer list"


# ---------------------------------------------------------------------------
# create() field names against the kind's schema
# ---------------------------------------------------------------------------

# The schema the check compares create() fields against, kept next to the
# grader so the check never reads it from the answer. No eval task wires the
# check (see the #193 entry in dev/guidelines/rule-equals-test.md);
# tests/graders/test_generators_create_fields.py holds its fixtures.
CREATE_FIELDS_SCHEMA = Path(__file__).resolve().parent / "fixtures" / "create_fields_interfaces_schema.yml"

# create(kind, data=None, branch=None, timeout=None, **kwargs): these keyword
# names are the method's own parameters, not node fields.
_CREATE_PARAMS = {"kind", "data", "branch", "timeout"}


def load_kind_fields(path: Path) -> dict[str, set[str]]:
    """Map each node kind in a schema YAML to its attribute and relationship names."""
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    kinds: dict[str, set[str]] = {}
    for node in doc.get("nodes") or []:
        kind = f"{node['namespace']}{node['name']}"
        kinds[kind] = {a["name"] for a in node.get("attributes") or []} | {
            r["name"] for r in node.get("relationships") or []
        }
    return kinds


def _enclosing_scopes(tree: ast.Module) -> dict[int, ast.AST]:
    """Map each node id to its innermost enclosing function, or the module."""
    scopes: dict[int, ast.AST] = {}

    def visit(node: ast.AST, scope: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            scopes[id(child)] = scope
            inner = child if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else scope
            visit(child, inner)

    visit(tree, tree)
    return scopes


class _Unreadable:
    """A binding of ``name`` the check cannot read, placed at ``at``.

    ``_dict_keys`` and ``_resolve_create_kind`` report it as unresolved, so
    the check fails closed on it.
    """

    def __init__(self, name: str, how: str, at: ast.AST) -> None:
        self.name = name
        self.how = how
        self.at = at
        self.lineno = at.lineno
        self.col_offset = at.col_offset


class _Imported:
    """A name bound by an import: ``original`` from ``module`` (None for ``import x``).

    ``path`` is the dotted path the bound name stands for: ``a`` for
    ``import a.b``, ``a.b`` for ``import a.b as p``, ``x.y`` for
    ``from x import y``.
    """

    def __init__(self, original: str, module: str | None, path: str, at: ast.AST) -> None:
        self.original = original
        self.module = module
        self.path = path
        self.at = at
        self.lineno = at.lineno
        self.col_offset = at.col_offset


def _binds(target: ast.AST, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(target))


def _walk_scope(scope: ast.AST) -> Iterator[ast.AST]:
    """Walk ``scope``, skipping the bodies of inner functions, classes and lambdas."""
    todo = [scope]
    while todo:
        node = todo.pop()
        yield node
        if node is not scope and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
        ):
            continue
        todo.extend(ast.iter_child_nodes(node))


def _name_bindings(
    name: str, scope: ast.AST, nested: bool = True, use: ast.AST | None = None
) -> list[Any]:
    """Every value bound to the bare name ``name`` within ``scope``.

    A comprehension's target is local to it, and Python deletes an
    ``except ... as`` name when its handler ends, so each counts only when
    ``use`` (the call reading the name) sits inside that comprehension or
    handler, or when no ``use`` is given. A name assigned inside a nested
    def or class is local to it; with ``nested`` True, a ``nonlocal`` or
    ``global`` statement for the name in one still counts.

    A binding the check can read yields its value expression. Any other
    binding yields an ``_Unreadable`` or ``_Imported`` marker, so a name is
    never treated as unbound while something rebinds it.
    """
    values: list[Any] = []
    if nested:
        direct = {id(n) for n in _walk_scope(scope)}
        for node in ast.walk(scope):
            if isinstance(node, (ast.Global, ast.Nonlocal)) and id(node) not in direct and name in node.names:
                values.append(_Unreadable(name, "a global or nonlocal statement", node))
    for node in _walk_scope(scope):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    values.append(node.value)
                elif isinstance(t, (ast.Tuple, ast.List, ast.Starred)) and _binds(t, name):
                    values.append(_Unreadable(name, "unpacking", node))
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            if isinstance(node.target, ast.Name) and node.target.id == name and node.value:
                values.append(node.value)
        elif isinstance(node, ast.NamedExpr):
            if node.target.id == name:
                values.append(node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            if _binds(node.target, name):
                values.append(_Unreadable(name, "a for loop", node))
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            if any(i.optional_vars is not None and _binds(i.optional_vars, name) for i in node.items):
                values.append(_Unreadable(name, "a with statement", node))
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            # Placed at the whole expression: its targets bind before its element runs.
            inside = use is None or any(n is use for n in ast.walk(node))
            if inside and any(_binds(gen.target, name) for gen in node.generators):
                values.append(_Unreadable(name, "a comprehension", node))
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
            if node.name == name:
                values.append(_Unreadable(name, "a match pattern", node))
        elif isinstance(node, ast.MatchMapping):
            if node.rest == name:
                values.append(_Unreadable(name, "a match pattern", node))
        elif isinstance(node, ast.ExceptHandler):
            inside = use is None or any(n is use for n in ast.walk(node))
            if inside and node.name == name:
                values.append(_Unreadable(name, "an except clause", node))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound == name:
                    if isinstance(node, ast.ImportFrom):
                        module = node.module
                        path = f"{module}.{alias.name}" if module else alias.name
                    else:
                        module = None
                        path = alias.name if alias.asname else bound
                    values.append(_Imported(alias.name, module, path, node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not scope:
            if node.name == name:
                values.append(node)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            if name in node.names:
                values.append(_Unreadable(name, "a global or nonlocal statement", node))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node is scope:
            args = node.args
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if arg is not None and arg.arg == name:
                    values.append(_Unreadable(name, "a function parameter", arg))
    return values


def _module_bindings(name: str, tree: ast.Module, use: ast.AST | None = None) -> list[Any]:
    """Bindings of ``name`` at module level, plus any function that rebinds it through ``global``."""
    values = _name_bindings(name, tree, nested=False, use=use)
    for node in ast.walk(tree):
        if isinstance(node, ast.Global) and name in node.names:
            values.append(_Unreadable(name, "a global statement", node))
    return values


def _is_protocols_module(module: str | None) -> bool:
    """True for a module whose last segment ends in ``protocols``.

    That covers ``infrahub_sdk.protocols`` and the file ``infrahubctl
    protocols`` writes, ``schema_protocols.py`` by default.
    """
    return module is not None and module.split(".")[-1].endswith("protocols")


def _bindings_in_reach(name: str, scope: ast.AST, tree: ast.Module, use: ast.AST) -> list[Any]:
    """Bindings of ``name`` in the calling function, else at module level."""
    bindings = _name_bindings(name, scope, use=use)
    if not bindings and scope is not tree:
        bindings = _module_bindings(name, tree, use=use)
    return bindings


def _kind_from_binding(binding: Any, kinds: dict[str, set[str]]) -> str | None:
    """The kind one binding of a ``kind`` name gives, or None when it cannot be read."""
    if isinstance(binding, ast.Constant) and isinstance(binding.value, str):
        return binding.value
    if isinstance(binding, ast.ClassDef):
        return binding.name
    if isinstance(binding, _Imported) and binding.module is not None:
        if binding.original in kinds or _is_protocols_module(binding.module):
            return binding.original
    return None


def _attribute_chain(node: ast.Attribute) -> list[str] | None:
    """``["a", "b", "C"]`` for ``a.b.C``, or None when the chain does not start at a name."""
    parts: list[str] = []
    current: ast.AST = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if not isinstance(current, ast.Name):
        return None
    parts.append(current.id)
    return parts[::-1]


def _resolve_create_kind(
    call: ast.Call, scope: ast.AST, kinds: dict[str, set[str]], tree: ast.Module
) -> tuple[str | None, bool]:
    """Return ``(kind, resolved)`` for a create() call.

    The kind comes from ``kind=`` or the first positional argument: a string
    literal, a protocol class (``DcimVirtualInterface``, an alias imported
    from a module ending in ``protocols``, or an attribute of such a module:
    ``sp.DcimDevice``, ``infrahub_sdk.protocols.CoreStandardGroup``), or a
    name bound only to one string literal, in the function or else at module
    level. ``resolved`` is False when the kind cannot be read, which the
    caller treats as a failure rather than a pass: an unbound name, a name
    imported from any other module, or one bound by a loop, parameter or
    ``global``.
    """
    node = get_kwarg(call, "kind")
    if node is None and call.args:
        node = call.args[0]
    if node is None:
        return None, False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.Attribute):
        if node.attr in kinds:
            return node.attr, True
        chain = _attribute_chain(node)
        if chain is not None:
            module = _bindings_in_reach(chain[0], scope, tree, call)
            if module and all(
                isinstance(b, _Imported) and _is_protocols_module(".".join([b.path, *chain[1:-1]]))
                for b in module
            ):
                return node.attr, True
        return None, False
    if isinstance(node, ast.Name):
        if node.id in kinds:
            return node.id, True
        bindings = _bindings_in_reach(node.id, scope, tree, call)
        values = {_kind_from_binding(b, kinds) for b in bindings}
        if len(values) == 1 and None not in values:
            return values.pop(), True
        return None, False
    return None, False


def _can_run_before(node: ast.AST, call: ast.AST | None, scope: ast.AST) -> bool:
    """True when ``node`` can run before ``call`` in ``scope``.

    That is: it comes earlier in the source, it shares a loop with the call
    (a later line runs before the next pass), or it sits in a nested function
    the check cannot place. With no ``call`` everything counts.
    """
    if call is None:
        return True
    if isinstance(node, (_Unreadable, _Imported)):
        node = node.at
    if (node.lineno, node.col_offset) < (call.lineno, call.col_offset):
        return True
    for outer in ast.walk(scope):
        if outer is scope:
            continue
        holds_node = any(n is node for n in ast.walk(outer))
        if not holds_node:
            continue
        if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return True
        if isinstance(outer, (ast.For, ast.AsyncFor, ast.While)) and any(n is call for n in ast.walk(outer)):
            return True
    return False


def _dict_keys(
    node: ast.AST,
    scope: ast.AST,
    seen: frozenset[str] = frozenset(),
    call: ast.AST | None = None,
) -> tuple[set[str], list[str]]:
    """Collect the string keys a ``data`` value carries.

    Reads a dict literal, ``dict(...)`` with keyword arguments, or a local name
    bound to either, plus ``name["key"] = ...`` and ``name.update(...)`` on
    that name in the same function. When ``call`` is given, only bindings and
    changes that can run before it count (see ``_can_run_before``). Returns
    ``(keys, unresolved)``, where ``unresolved`` describes every part the
    check could not read.
    """
    keys: set[str] = set()
    unresolved: list[str] = []
    if isinstance(node, _Unreadable):
        return keys, [f"{node.name}, bound by {node.how}"]
    if isinstance(node, _Imported):
        return keys, [f"{node.original}, bound by an import"]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return keys, [f"{node.name}, bound by a def or class statement"]
    if isinstance(node, ast.NamedExpr):
        return _dict_keys(node.value, scope, seen, call)
    if isinstance(node, ast.Dict):
        for k, v in zip(node.keys, node.values):
            if k is None:  # {**other}
                sub_keys, sub_unres = _dict_keys(v, scope, seen, call)
                keys |= sub_keys
                unresolved += sub_unres
            elif isinstance(k, ast.Constant) and isinstance(k.value, str):
                keys.add(k.value)
            else:
                unresolved.append(f"non-literal key {ast.unparse(k)}")
        return keys, unresolved
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
        for arg in node.args:
            sub_keys, sub_unres = _dict_keys(arg, scope, seen, call)
            keys |= sub_keys
            unresolved += sub_unres
        for kw in node.keywords:
            if kw.arg is None:
                sub_keys, sub_unres = _dict_keys(kw.value, scope, seen, call)
                keys |= sub_keys
                unresolved += sub_unres
            else:
                keys.add(kw.arg)
        return keys, unresolved
    if isinstance(node, ast.Name) and node.id not in seen:
        name = node.id
        bindings = [b for b in _name_bindings(name, scope, use=call) if _can_run_before(b, call, scope)]
        if not bindings:
            return keys, [f"{name} is not bound before the call in the calling function"]
        for value in bindings:
            sub_keys, sub_unres = _dict_keys(value, scope, seen | {name}, call)
            keys |= sub_keys
            unresolved += sub_unres
        for sub in ast.walk(scope):
            if not hasattr(sub, "lineno") or not _can_run_before(sub, call, scope):
                continue
            # name["key"] = ...
            targets: list[ast.AST] = []
            if isinstance(sub, ast.Assign):
                targets = list(sub.targets)
            elif isinstance(sub, (ast.AnnAssign, ast.AugAssign)):
                targets = [sub.target]
            for target in targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == name
                ):
                    if isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, str):
                        keys.add(target.slice.value)
                    else:
                        unresolved.append(f"{name}[{ast.unparse(target.slice)}]")
            # name.update(...) / name.setdefault("key", ...)
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Attribute)
                and isinstance(sub.func.value, ast.Name)
                and sub.func.value.id == name
            ):
                if sub.func.attr == "update":
                    for arg in sub.args:
                        sub_keys, sub_unres = _dict_keys(arg, scope, seen | {name}, call)
                        keys |= sub_keys
                        unresolved += sub_unres
                    for kw in sub.keywords:
                        if kw.arg is None:
                            unresolved.append(f"{name}.update(**...)")
                        else:
                            keys.add(kw.arg)
                elif sub.func.attr == "setdefault" and sub.args:
                    first = sub.args[0]
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        keys.add(first.value)
                    else:
                        unresolved.append(f"{name}.setdefault({ast.unparse(first)}, ...)")
        return keys, unresolved
    if isinstance(node, ast.Name):
        return keys, unresolved  # already being resolved higher up
    return keys, [ast.unparse(node)[:60]]


def _create_fields(call: ast.Call, scope: ast.AST) -> tuple[set[str], list[str], list[str], str | None]:
    """Every field name a create() call passes, from keywords and from ``data``.

    Returns ``(fields, unresolved, keyword_fields, data_state)``.
    ``keyword_fields`` names the fields passed as keywords, with an
    unreadable ``**`` argument listed as itself. ``data_state`` is
    ``"non-empty"`` when ``data`` carries a key, ``"unreadable"`` when the
    check cannot tell, and None when ``data`` is absent, None, or provably
    empty.
    """
    fields: set[str] = set()
    unresolved: list[str] = []
    keyword_fields: set[str] = set()
    for kw in call.keywords:
        if kw.arg is None:
            sub_keys, sub_unres = _dict_keys(kw.value, scope, call=call)
            splat = f"**{ast.unparse(kw.value)}"
            passed = sorted(sub_keys & {"kind", "data"})
            if passed:
                unresolved.append(f"{splat}, which passes {', '.join(passed)}")
            sub_fields = sub_keys - _CREATE_PARAMS
            fields |= sub_fields
            keyword_fields |= sub_fields
            if sub_unres:
                keyword_fields.add(splat)
            unresolved += sub_unres
        elif kw.arg not in _CREATE_PARAMS:
            fields.add(kw.arg)
            keyword_fields.add(kw.arg)
    data = get_kwarg(call, "data")
    if data is None and len(call.args) > 1:
        data = call.args[1]
    data_state = None
    if data is not None and not (isinstance(data, ast.Constant) and data.value is None):
        sub_keys, sub_unres = _dict_keys(data, scope, call=call)
        fields |= sub_keys
        unresolved += sub_unres
        if sub_keys:
            data_state = "non-empty"
        elif sub_unres:
            data_state = "unreadable"
    return fields, unresolved, sorted(keyword_fields), data_state


def _is_client_receiver(node: ast.AST) -> bool:
    """True for ``client``, ``self.client``, ``self._client`` and the like."""
    if isinstance(node, ast.Name):
        return "client" in node.id.lower()
    if isinstance(node, ast.Attribute):
        return "client" in node.attr.lower()
    return False


def check_create_fields_exist_on_kind(
    tree: ast.Module | None,
    schema_path: Path | None = None,
    **_: Any,
) -> tuple[bool, str]:
    """Every field passed to create() is an attribute or relationship of its kind.

    ``client.create()`` keeps only the keys that name an attribute or a
    relationship of the kind and drops the rest without an error (infrahub-sdk
    1.23.2, ``InfrahubNode._init_attributes`` / ``_init_relationships``). The
    check reads every ``.create(...)`` call on a client receiver, or on any
    receiver when the kind resolves to a schema kind, and compares its keyword
    and ``data`` keys with the schema fixture.

    It also fails a field passed as a keyword next to a ``data`` that is not
    empty: create() builds the node from ``data or kwargs``, so every keyword
    field is dropped then, valid or not.

    It fails closed: an unparseable answer, a create() call whose kind or
    fields cannot be read, a keyword field next to a ``data`` the check
    cannot prove empty, and an answer that creates none of a schema kind all
    fail.
    """
    if tree is None:
        return False, "create-fields-exist-on-kind: no parseable Python to inspect"

    kinds = load_kind_fields(schema_path or CREATE_FIELDS_SCHEMA)
    scopes = _enclosing_scopes(tree)

    created: set[str] = set()
    problems: list[str] = []
    for call in _iter_calls(tree):
        func = call.func
        if not isinstance(func, ast.Attribute) or func.attr != "create":
            continue
        scope = scopes.get(id(call), tree)
        kind, resolved = _resolve_create_kind(call, scope, kinds, tree)
        if kind not in kinds:
            if _is_client_receiver(func.value) and not resolved:
                problems.append(
                    f"line {call.lineno}: cannot read the kind of {ast.unparse(func)}(...)"
                )
            continue
        created.add(kind)
        fields, unresolved, keyword_fields, data_state = _create_fields(call, scope)
        for part in unresolved:
            problems.append(f"line {call.lineno}: cannot read the {kind} fields from {part}")
        if keyword_fields and data_state is not None:
            which = "a non-empty data" if data_state == "non-empty" else "a data the check cannot read"
            problems.append(
                f"line {call.lineno}: create({kind}) passes {', '.join(keyword_fields)} "
                f"as a keyword next to {which}; create() ignores every keyword field "
                "when data is not empty"
            )
        unknown = sorted(fields - kinds[kind])
        if unknown:
            problems.append(
                f"line {call.lineno}: create({kind}) passes {', '.join(unknown)}, "
                f"which {kind} does not have; create() drops it without an error"
            )

    missing = sorted(set(kinds) - created)
    if missing:
        problems.append(f"no create() call targets {', '.join(missing)}")

    if problems:
        return False, "create-fields-exist-on-kind: " + "; ".join(problems)
    return True, f"every create() field exists on its kind ({', '.join(sorted(created))})"


# ---------------------------------------------------------------------------
# batch-lookups-use-returned-nodes (#308, #315)
#
# The `generator-batch-lookups` task gives a segment rollout whose fixed query
# returns leaf IDs and a segment ID, but not the existing
# `ServiceSegmentDeployment` rows. The check follows the data from the
# deployment query to the prefix allocation:
#
#   * one deployment query outside the leaf loop, filtered by every leaf ID and
#     the segment, with `populate_store=False`, and selecting `device` plus
#     every field the code reads on the rows when it uses `only`;
#   * its rows indexed by `row.device.id`, never by `row.device.peer`, which
#     reads the client store and fails when the peer is not there;
#   * the row found through that index supplies the allocation identifier;
#   * one read of the shared pool, outside the loop, feeding the allocation;
#   * the returned prefix compared on `role` before it is saved, with no second
#     read of it, and its own ID kept in the group on the unchanged path.
#
# Taint tags flow through local names, helper arguments and helper returns of
# the code reachable from `generate()`. Known shapes it does not follow: a
# save, comparison or group update made in a helper that receives the prefix,
# rows stored on `self`, and tuple unpacking of tagged values.
# ---------------------------------------------------------------------------

_BATCH_KIND = "ServiceSegmentDeployment"
_BATCH_KEY_REL = "device"
_POOL_KIND = "CoreIPPrefixPool"
_PREFIX_KIND = "IpamPrefix"
_ALLOCATE = "allocate_next_ip_prefix"
_COMPARED_ATTR = "role"
_READ_METHODS = {"get", "filters", "all"}
# Names on a returned node that are not schema fields `only` has to select.
_NODE_MEMBERS = {
    "id", "hfid", "display_label", "typename", "get_kind", "save", "delete",
    "update", "_schema", "get_human_friendly_id", "get_human_friendly_id_as_string",
}
# Members of a related node that look the peer up in the client store.
_STORE_PEER_MEMBERS = {"peer", "get"}
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)


def _module_strings(tree: ast.Module) -> dict[str, str]:
    """Module and class level ``NAME = "text"`` constants."""
    out: dict[str, str] = {}
    scopes = [tree.body] + [n.body for n in tree.body if isinstance(n, ast.ClassDef)]
    for body in scopes:
        for stmt in body:
            if (
                isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                for tgt in stmt.targets:
                    if isinstance(tgt, ast.Name):
                        out[tgt.id] = stmt.value.value
    return out


class _BatchFlow:
    """Taint analysis of the code reachable from ``generate()``."""

    def __init__(self, tree: ast.Module) -> None:
        self.tree = tree
        self.consts = _module_strings(tree)
        self.functions = _reachable_functions(tree, depth=4, batch_tasks=True)
        self.fn_ids = {id(fn) for fn in self.functions}
        self.defs = _function_defs(tree)
        self.client_names = {"client"}
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.value, ast.Attribute)
                and node.value.attr == "client"
            ):
                self.client_names.update(
                    t.id for t in node.targets if isinstance(t, ast.Name)
                )
        # Each node belongs to the innermost reachable function holding it, so
        # a nested helper (a closure run through asyncio.gather) has its own
        # scope and falls back to the enclosing one for the names it closes over.
        self.owner: dict[int, ast.AST] = {}
        self.enclosing: dict[int, ast.AST] = {}
        self.in_loop: set[int] = set()
        by_size = sorted(self.functions, key=lambda f: -sum(1 for _ in ast.walk(f)))
        for fn in by_size:
            for sub in ast.walk(fn):
                if sub is not fn and isinstance(sub, _FUNCS) and id(sub) in self.fn_ids:
                    self.enclosing[id(sub)] = fn
                self.owner[id(sub)] = fn
        for fn in self.functions:
            self._mark_loops(fn)
        self.looped_fns = self._looped_functions()
        self.tags: dict[tuple[int, str], set[str]] = {}
        self.returns: dict[int, set[str]] = {}
        self._propagate()

    # -- structure -----------------------------------------------------------

    def _mark_loops(self, fn: ast.AST) -> None:
        """Record every node that runs once per item of a loop in ``fn``."""

        def visit(node: ast.AST, looped: bool) -> None:
            if looped:
                self.in_loop.add(id(node))
            if isinstance(node, (ast.For, ast.AsyncFor)):
                visit(node.target, True)
                visit(node.iter, looped)
                for stmt in node.body + node.orelse:
                    visit(stmt, True)
                return
            if isinstance(node, ast.While):
                visit(node.test, True)
                for stmt in node.body + node.orelse:
                    visit(stmt, True)
                return
            if isinstance(node, _COMPREHENSIONS):
                for i, gen in enumerate(node.generators):
                    visit(gen.iter, looped if i == 0 else True)
                    visit(gen.target, True)
                    for cond in gen.ifs:
                        visit(cond, True)
                parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
                for part in parts:
                    visit(part, True)
                return
            if node is not fn and isinstance(node, _FUNCS + (ast.ClassDef, ast.Lambda)):
                return
            for child in ast.iter_child_nodes(node):
                visit(child, looped)

        visit(fn, False)

    def helpers(self, call: ast.Call) -> list[ast.AST]:
        name = _batch_method(call) or _callee(call)
        if name is None:
            return []
        return [fn for fn in self.defs.get(name, []) if id(fn) in self.fn_ids]

    def calls(self) -> Iterator[ast.Call]:
        for fn in self.functions:
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Call) and self.owner.get(id(sub)) is fn:
                    yield sub

    def _looped_functions(self) -> set[int]:
        """Functions some reachable call site runs once per loop item."""
        looped: set[int] = set()
        changed = True
        while changed:
            changed = False
            for call in self.calls():
                caller = self.owner[id(call)]
                if id(call) in self.in_loop or id(caller) in looped:
                    for fn in self.helpers(call):
                        if id(fn) not in looped:
                            looped.add(id(fn))
                            changed = True
        return looped

    def runs_per_item(self, node: ast.AST) -> bool:
        return id(node) in self.in_loop or id(self.owner.get(id(node))) in self.looped_fns

    # -- calls ---------------------------------------------------------------

    def is_client(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Attribute):
            return node.attr == "client"
        return isinstance(node, ast.Name) and node.id in self.client_names

    def kind(self, call: ast.Call) -> str | None:
        node = get_kwarg(call, "kind") or (call.args[0] if call.args else None)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return self.consts.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
                return self.consts.get(node.attr)
            return node.attr
        return None

    def client_method(self, call: ast.Call) -> str | None:
        func = call.func
        if isinstance(func, ast.Attribute) and self.is_client(func.value):
            return func.attr
        return None

    def reads(self, kind: str) -> list[ast.Call]:
        return [
            c for c in self.calls()
            if self.client_method(c) in _READ_METHODS and self.kind(c) == kind
        ]

    # -- tags ----------------------------------------------------------------

    def get(self, fn: ast.AST | None, name: str) -> set[str]:
        while fn is not None:
            found = self.tags.get((id(fn), name))
            if found:
                return found
            fn = self.enclosing.get(id(fn))
        return set()

    def add(self, fn: ast.AST, name: str, new: set[str]) -> bool:
        cur = self.tags.setdefault((id(fn), name), set())
        if new <= cur:
            return False
        cur |= new
        return True

    def tag(self, node: ast.AST | None, fn: ast.AST) -> set[str]:
        """The tags an expression carries."""
        if node is None:
            return set()
        if isinstance(node, ast.Await):
            return self.tag(node.value, fn)
        if isinstance(node, ast.Name):
            return set(self.get(fn, node.id))
        if isinstance(node, ast.Call):
            return self._call_tag(node, fn)
        if isinstance(node, ast.Subscript):
            base = self.tag(node.value, fn)
            out = set()
            out.update(_indexed_value(base))
            if "DEPIDS" in base and not isinstance(node.slice, ast.Slice):
                out.add("DEPID")
            if "ROWS" in base:
                out.add("ROW")
            if "POOLS" in base:
                out.add("POOL")
            return out
        if isinstance(node, ast.Attribute):
            base = self.tag(node.value, fn)
            out = set()
            if node.attr == _BATCH_KEY_REL and base & {"ROW", "DEP"}:
                out.add("REL")
            if node.attr == "id":
                if "REL" in base:
                    out.add("DEVID")
                if "ROW" in base:
                    out.add("ROWID")
                if "DEP" in base:
                    out.add("DEPID")
                if "PREFIX" in base:
                    out.add("PREFIXID")
                if "POOL" in base:
                    out.add("POOLID")
            return out
        if isinstance(node, ast.DictComp):
            rows = any("ROWS" in self.tag(g.iter, fn) for g in node.generators)
            if rows and "DEVID" in self.tag(node.key, fn):
                return _index_tags(self.tag(node.value, fn))
            return set()
        if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.ListComp, ast.SetComp)):
            parts = node.elts if hasattr(node, "elts") else [node.elt]
            inner: set[str] = set()
            for part in parts:
                inner |= self.tag(part.value if isinstance(part, ast.Starred) else part, fn)
            return _plural(inner)
        if isinstance(node, ast.IfExp):
            return self.tag(node.body, fn) | self.tag(node.orelse, fn)
        if isinstance(node, ast.JoinedStr):
            out = set()
            for part in node.values:
                if isinstance(part, ast.FormattedValue):
                    out |= self.tag(part.value, fn)
            return out
        return set()

    def _call_tag(self, call: ast.Call, fn: ast.AST) -> set[str]:
        method = self.client_method(call)
        kind = self.kind(call) if method else None
        if method == "filters" and kind == _BATCH_KIND:
            return {"ROWS"}
        if method in ("filters", "all") and kind == _POOL_KIND:
            return {"POOLS"}
        if method == "get" and kind == _POOL_KIND:
            return {"POOL"}
        if method == _ALLOCATE:
            return {"PREFIX"}
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr == "get":
            indexed = _indexed_value(self.tag(func.value, fn))
            if indexed:
                return indexed
        if isinstance(func, ast.Name) and func.id in ("str", "list", "set", "tuple", "sorted"):
            out = set()
            for arg in call.args:
                out |= self.tag(arg, fn)
            return out
        if (isinstance(func, ast.Attribute) and func.attr == "gather") or (
            isinstance(func, ast.Name) and func.id == "gather"
        ):
            inner = set()
            for arg in call.args:
                inner |= self.tag(arg.value if isinstance(arg, ast.Starred) else arg, fn)
            return _plural(inner)
        if isinstance(func, ast.Attribute) and func.attr == "execute" and "ALLOCBATCH" in self.tag(func.value, fn):
            return {"ALLOCRESULTS"}
        out = set()
        for helper in self.helpers(call):
            out |= self.returns.get(id(helper), set())
        return out

    def _propagate(self) -> None:
        for _ in range(12):
            changed = False
            for fn in self.functions:
                for node in ast.walk(fn):
                    if self.owner.get(id(node)) is not fn:
                        continue
                    changed |= self._step(node, fn)
            if not changed:
                return

    def _step(self, node: ast.AST, fn: ast.AST) -> bool:
        changed = False
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value_tags = self.tag(node.value, fn)
            for tgt in targets:
                if isinstance(tgt, ast.Name):
                    changed |= self.add(fn, tgt.id, value_tags)
                elif isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                    key = tgt.slice
                    if "DEVID" in self.tag(key, fn):
                        changed |= self.add(fn, tgt.value.id, _index_tags(value_tags))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            changed |= self._bind_loop_target(node.target, node.iter, fn)
        elif isinstance(node, ast.Return):
            new = self.tag(node.value, fn)
            cur = self.returns.setdefault(id(fn), set())
            if not new <= cur:
                cur |= new
                changed = True
        elif isinstance(node, ast.Call):
            func = node.func
            # A device can map to a list of IDs until the caller checks uniqueness.
            if (
                isinstance(func, ast.Attribute) and func.attr == "append"
                and isinstance(func.value, ast.Subscript) and isinstance(func.value.value, ast.Name)
                and "DEVID" in self.tag(func.value.slice, fn)
                and len(node.args) == 1 and "ROWID" in self.tag(node.args[0], fn)
            ):
                changed |= self.add(fn, func.value.value.id, {"IDLISTMAP"})
            if (
                isinstance(func, ast.Attribute)
                and func.attr in ("append", "add", "extend")
                and isinstance(func.value, ast.Name)
                and node.args
            ):
                arg = self.tag(node.args[0], fn)
                if func.attr != "extend":
                    arg = _plural(arg) - {"ROWS"}
                changed |= self.add(fn, func.value.id, arg & {"PREFIXIDS", "POOLIDS", "PREFIXES"})
            if self.allocation_task(node) is not None and isinstance(func, ast.Attribute):
                if isinstance(func.value, ast.Name):
                    changed |= self.add(fn, func.value.id, {"ALLOCBATCH"})
            for helper in self.helpers(node):
                params = [a.arg for a in helper.args.posonlyargs + helper.args.args]
                if params and params[0] in ("self", "cls") and isinstance(func, ast.Attribute):
                    params = params[1:]
                for param, arg in zip(params, node.args):
                    changed |= self.add(helper, param, self.tag(arg, fn))
                for kw in node.keywords:
                    if kw.arg:
                        changed |= self.add(helper, kw.arg, self.tag(kw.value, fn))
        return changed

    def _bind_loop_target(self, target: ast.AST, iterable: ast.AST, fn: ast.AST) -> bool:
        """Tag a loop target from what its iterable yields."""
        if isinstance(iterable, ast.Call) and isinstance(iterable.func, ast.Attribute):
            method = iterable.func
            if method.attr == "items" and isinstance(target, (ast.List, ast.Tuple)) and len(target.elts) == 2:
                target = target.elts[1]
            elif method.attr != "values":
                method = None
            if method and isinstance(target, ast.Name):
                return self.add(fn, target.id, _indexed_value(self.tag(method.value, fn)))
        if isinstance(target, ast.Name):
            return self.add(fn, target.id, _singular(self.tag(iterable, fn)))
        if not isinstance(target, (ast.Tuple, ast.List)):
            return False
        changed = False
        if (
            isinstance(iterable, ast.Call)
            and isinstance(iterable.func, ast.Name)
            and iterable.func.id == "zip"
        ):
            for elt, src in zip(target.elts, iterable.args):
                changed |= self._bind_loop_target(elt, src, fn)
            return changed
        if "ALLOCRESULTS" in self.tag(iterable, fn) and len(target.elts) == 2:
            last = target.elts[1]
            if isinstance(last, ast.Name):
                changed |= self.add(fn, last.id, {"PREFIX"})
        return changed

    def prefix_saves(self) -> list[tuple[ast.Call, bool]]:
        """Saves of an allocated prefix: ``p.save(...)`` or ``batch.add(task=p.save, ...)``.

        Returns each call with whether it passes ``allow_upsert=True``.
        """
        out: list[tuple[ast.Call, bool]] = []
        for call in self.calls():
            func = call.func
            target = None
            if isinstance(func, ast.Attribute) and func.attr == "save":
                target = func.value
            elif isinstance(func, ast.Attribute) and func.attr == "add":
                task = get_kwarg(call, "task") or (call.args[0] if call.args else None)
                if isinstance(task, ast.Attribute) and task.attr == "save":
                    target = task.value
            if target is None or "PREFIX" not in self.tag(target, self.owner[id(call)]):
                continue
            upsert = get_kwarg(call, "allow_upsert")
            out.append((call, isinstance(upsert, ast.Constant) and upsert.value is True))
        return out

    def save_sites(self, call: ast.Call) -> list[tuple[ast.Call, ast.For | ast.AsyncFor | None]]:
        """Where the decision to save is made.

        A save of an item of a list the code filled earlier is decided where
        the prefix was appended to that list; any other save, where it runs.
        """
        fn = self.owner[id(call)]
        func = call.func
        target = func.value if isinstance(func, ast.Attribute) and func.attr == "save" else None
        if target is None:
            task = get_kwarg(call, "task") or (call.args[0] if call.args else None)
            target = task.value if isinstance(task, ast.Attribute) else None
        if not isinstance(target, ast.Name):
            return [(call, None)]
        lists: dict[str, ast.For | ast.AsyncFor | None] = {}
        for loop in ast.walk(fn):
            if not isinstance(loop, (ast.For, ast.AsyncFor, *_COMPREHENSIONS)) or call not in ast.walk(loop):
                continue
            for node in loop.generators if isinstance(loop, _COMPREHENSIONS) else [loop]:
                if (
                    isinstance(node.target, ast.Name)
                    and node.target.id == target.id
                    and isinstance(node.iter, ast.Name)
                    and "PREFIXES" in self.tag(node.iter, fn)
                ):
                    lists[node.iter.id] = loop if isinstance(loop, (ast.For, ast.AsyncFor)) else None
        if not lists:
            return [(call, None)]
        appends = [
            (c, lists[c.func.value.id]) for c in self.calls()
            if isinstance(c.func, ast.Attribute)
            and c.func.attr in ("append", "add")
            and isinstance(c.func.value, ast.Name)
            and self.owner[id(c)] is fn and c.func.value.id in lists
            and c.args
            and "PREFIX" in self.tag(c.args[0], self.owner[id(c)])
        ]
        return appends or [(call, None)]

    def allocation_task(self, call: ast.Call) -> ast.Call | None:
        """``call`` when it allocates, directly or as a ``batch.add(task=...)``."""
        if self.client_method(call) == _ALLOCATE:
            return call
        func = call.func
        if isinstance(func, ast.Attribute) and func.attr == "add":
            task = get_kwarg(call, "task") or (call.args[0] if call.args else None)
            if (
                isinstance(task, ast.Attribute)
                and task.attr == _ALLOCATE
                and self.is_client(task.value)
            ):
                return call
        return None

    # -- statement positions -------------------------------------------------

    def statement_lists(self, fn: ast.AST) -> Iterator[list[ast.stmt]]:
        for node in ast.walk(fn):
            if self.owner.get(id(node)) is not fn:
                continue
            for field in ("body", "orelse", "finalbody"):
                block = getattr(node, field, None)
                if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                    yield block
            for handler in getattr(node, "handlers", []) or []:
                yield handler.body


def _index_tags(value: set[str]) -> set[str]:
    if "ROW" in value:
        return {"MAP"}
    return {"IDMAP"} if "ROWID" in value else set()


def _indexed_value(tags: set[str]) -> set[str]:
    if "IDLISTMAP" in tags:
        return {"DEPIDS"}
    if "MAP" in tags:
        return {"DEP"}
    return {"DEPID"} if "IDMAP" in tags else set()


def _plural(inner: set[str]) -> set[str]:
    """Tags of a collection whose items carry ``inner``."""
    out = set()
    if "DEPID" in inner:
        out.add("DEPIDS")
    if inner & {"PREFIXID", "PREFIXIDS"}:
        out.add("PREFIXIDS")
    if inner & {"POOLID", "POOLIDS"}:
        out.add("POOLIDS")
    if inner & {"PREFIX", "PREFIXES"}:
        out.add("PREFIXES")
    if "ROWS" in inner:
        out.add("ROWS")
    return out


def _singular(tags: set[str]) -> set[str]:
    """Tags of one item of a collection carrying ``tags``."""
    out = set()
    if "DEPIDS" in tags:
        out.add("DEPID")
    if "ROWS" in tags:
        out.add("ROW")
    if "PREFIXES" in tags:
        out.add("PREFIX")
    if "PREFIXIDS" in tags:
        out.add("PREFIXID")
    if "POOLIDS" in tags:
        out.add("POOLID")
    return out


def _contains(block: list[ast.stmt], target: ast.AST) -> bool:
    return any(sub is target for stmt in block for sub in ast.walk(stmt))


def _ends_branch(block: list[ast.stmt]) -> bool:
    return bool(block) and isinstance(block[-1], (ast.Continue, ast.Return, ast.Raise))


def _single_item_literal(node: ast.AST) -> bool:
    return (
        isinstance(node, (ast.List, ast.Tuple, ast.Set))
        and len(node.elts) == 1
        and not isinstance(node.elts[0], ast.Starred)
    )


def _binding(expr: ast.AST, before: list[ast.stmt]) -> ast.AST:
    if isinstance(expr, ast.Name):
        for stmt in reversed(before):
            if isinstance(stmt, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == expr.id for t in stmt.targets
            ):
                return stmt.value
    return expr


def _role_test(
    flow: _BatchFlow, fn: ast.AST, expr: ast.AST, before: list[ast.stmt],
) -> tuple[ast.AST, ast.AST, bool] | None:
    """Return the prefix, compared value and whether true means changed."""
    test = _binding(expr, before)
    if not isinstance(test, ast.Compare) or len(test.ops) != 1 or not isinstance(test.ops[0], (ast.Eq, ast.NotEq)):
        return None
    left, right = test.left, test.comparators[0]
    for current, wanted in ((left, right), (right, left)):
        value = _binding(current, before)
        if (
            isinstance(value, ast.Attribute) and value.attr == "value"
            and isinstance(value.value, ast.Attribute) and value.value.attr == _COMPARED_ATTR
            and "PREFIX" in flow.tag(value.value.value, fn)
        ):
            return value.value.value, wanted, isinstance(test.ops[0], ast.NotEq)
    return None


def _writes_role(stmt: ast.stmt, prefix: ast.AST) -> bool:
    return isinstance(stmt, ast.Assign) and any(
        isinstance(t, ast.Attribute) and t.attr == "value"
        and isinstance(t.value, ast.Attribute) and t.value.attr == _COMPARED_ATTR
        and ast.dump(t.value.value) == ast.dump(prefix)
        for t in stmt.targets
    )


def _partition(
    flow: _BatchFlow, fn: ast.AST, expr: ast.AST, before: list[ast.stmt],
) -> tuple[str, str, bool] | None:
    comp = _binding(expr, before)
    if not isinstance(comp, (ast.ListComp, ast.SetComp)) or len(comp.generators) != 1:
        return None
    gen = comp.generators[0]
    if len(gen.ifs) != 1 or not isinstance(gen.target, ast.Name):
        return None
    test = _role_test(flow, fn, gen.ifs[0], [])
    if not test or not isinstance(test[0], ast.Name) or test[0].id != gen.target.id:
        return None
    item = comp.elt
    if isinstance(item, ast.Attribute) and item.attr == "id" and not test[2]:
        item = item.value
    if not isinstance(item, ast.Name) or item.id != gen.target.id:
        return None
    return ast.dump(gen.iter), ast.dump(test[1]), test[2]


def _role_paths(
    flow: _BatchFlow, fn: ast.AST, site: ast.Call, save: ast.Call, loop: ast.For | ast.AsyncFor | None,
) -> list[ast.AST] | None:
    """Match the changed path to its save and return statements run for unchanged prefixes."""
    for block in flow.statement_lists(fn):
        for idx, stmt in enumerate(block):
            before, after = block[:idx], block[idx + 1:]
            if isinstance(stmt, ast.For) and isinstance(stmt.target, ast.Name) and _contains(stmt.body, site):
                part = _partition(flow, fn, stmt.iter, before)
                if not part or not part[2]:
                    continue
                source, wanted, _ = part
                prefix = ast.Name(id=stmt.target.id, ctx=ast.Load())
                changed = stmt.body
                unchanged = [
                    call for call in flow.calls()
                    if flow.owner[id(call)] is fn and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "add_related_nodes"
                    and any(
                        _partition(flow, fn, expr, block) == (source, wanted, False)
                        for expr in ast.walk(call) if isinstance(expr, (ast.Name, ast.ListComp, ast.SetComp))
                    )
                ]
            elif isinstance(stmt, ast.If):
                test = _role_test(flow, fn, stmt.test, before)
                if not test:
                    continue
                prefix, value, different = test
                wanted = ast.dump(value)
                if any(_writes_role(s, prefix) for s in before):
                    continue
                if different:
                    changed, unchanged = stmt.body, stmt.orelse
                else:
                    changed, unchanged = stmt.orelse, stmt.body
                    if _ends_branch(stmt.body):
                        changed = changed + after
                if not _contains(changed, site):
                    continue
                # IDs collected unconditionally also include unchanged outputs.
                common = before if _ends_branch(unchanged) else before + after
                unchanged = unchanged + [s for s in common if isinstance(s, ast.Expr)]
            else:
                continue
            writes = [
                s for s in changed
                if (s.lineno, s.col_offset) < (site.lineno, site.col_offset) and _writes_role(s, prefix)
            ]
            # A deferred save can set the role on the collected item just before saving it.
            if loop is not None and isinstance(loop.target, ast.Name):
                if not site.args or ast.dump(site.args[0]) != ast.dump(prefix) or site.lineno >= loop.lineno:
                    continue
                item = ast.Name(id=loop.target.id, ctx=ast.Load())
                writes.extend(
                    s for s in loop.body
                    if (s.lineno, s.col_offset) < (save.lineno, save.col_offset) and _writes_role(s, item)
                )
            if writes and ast.dump(writes[-1].value) == wanted:
                return unchanged
    return None


def _check_batch_query(flow: _BatchFlow, call: ast.Call, fn: ast.AST) -> list[str]:
    problems: list[str] = []
    devices = get_kwarg(call, f"{_BATCH_KEY_REL}__ids")
    if devices is None or _single_item_literal(devices):
        problems.append(
            f"the {_BATCH_KIND} query does not filter by every leaf ID "
            f"({_BATCH_KEY_REL}__ids)"
        )
    if get_kwarg(call, "segment__ids") is None:
        problems.append(f"the {_BATCH_KIND} query is not scoped to the segment")
    store = get_kwarg(call, "populate_store")
    if not (isinstance(store, ast.Constant) and store.value is False):
        problems.append(
            f"the {_BATCH_KIND} query does not pass populate_store=False, so its "
            "partial rows can replace full nodes in the store"
        )
    only = get_kwarg(call, "only")
    include = get_kwarg(call, "include")
    exclude = get_kwarg(call, "exclude")
    if only is not None and (include is not None or exclude is not None):
        problems.append("the query combines only with include or exclude")
    if exclude is not None:
        ok, names = _resolve_str_list(exclude, flow.tree)
        if ok and _BATCH_KEY_REL in names:
            problems.append(f"the query excludes {_BATCH_KEY_REL}, the lookup key")
    if only is not None:
        ok, selected = _resolve_str_list(only, flow.tree)
        if ok:
            used = {_BATCH_KEY_REL}
            for other in flow.functions:
                for sub in ast.walk(other):
                    if (
                        isinstance(sub, ast.Attribute)
                        and flow.owner.get(id(sub)) is other
                        and sub.attr not in _NODE_MEMBERS
                        and flow.tag(sub.value, other) & {"ROW", "DEP"}
                    ):
                        used.add(sub.attr)
            missing = sorted(used - set(selected))
            if missing:
                problems.append(
                    "only does not select the fields the code reads: " + ", ".join(missing)
                )
    return problems


def check_batch_lookups_use_returned_nodes(
    tree: ast.Module | None, **_: Any
) -> tuple[bool, str]:
    """One batch query indexed by direct IDs feeds the allocation; no re-reads."""
    name = "batch-lookups-use-returned-nodes"
    if tree is None:
        return False, f"{name}: output.py is missing or is not valid Python"
    flow = _BatchFlow(tree)
    if not flow.functions:
        return False, f"{name}: no generate() method"

    problems: list[str] = []

    # 1. The deployment rows: one batch query, outside the leaf loop.
    deployment_reads = flow.reads(_BATCH_KIND)
    if not deployment_reads:
        return False, f"{name}: no {_BATCH_KIND} query reachable from generate()"
    for call in deployment_reads:
        fn = flow.owner[id(call)]
        if flow.runs_per_item(call):
            problems.append(f"reads {_BATCH_KIND} once per leaf instead of in one batch")
        elif flow.client_method(call) != "filters":
            problems.append(f"reads {_BATCH_KIND} with {flow.client_method(call)}(), not one filters() batch")
        else:
            problems.extend(_check_batch_query(flow, call, fn))

    # 2. Rows indexed by the direct ID, with no store-dependent peer access.
    has_map = any(_indexed_value(tags) for tags in flow.tags.values()) or any(
        _indexed_value(tags) for tags in flow.returns.values()
    )
    if not has_map:
        problems.append(
            f"the query result is never indexed by row.{_BATCH_KEY_REL}.id"
        )
    for fn in flow.functions:
        for sub in ast.walk(fn):
            if (
                isinstance(sub, ast.Attribute)
                and flow.owner.get(id(sub)) is fn
                and sub.attr in _STORE_PEER_MEMBERS
                and "REL" in flow.tag(sub.value, fn)
            ):
                problems.append(
                    f"reads .{_BATCH_KEY_REL}.{sub.attr} on the partial {_BATCH_KIND} rows; "
                    "that peer comes from the client store and is missing on a cold "
                    f"store, use .{_BATCH_KEY_REL}.id"
                )
                break

    # 3. The shared pool: one read, outside the loop.
    pool_reads = flow.reads(_POOL_KIND)
    if len(pool_reads) != 1:
        problems.append(f"reads the {_POOL_KIND} {len(pool_reads)} times, not once")
    elif flow.runs_per_item(pool_reads[0]):
        problems.append(f"reads the {_POOL_KIND} inside the leaf loop")

    # 4. The allocation: pool read once, identifier from the indexed row.
    allocations = [c for c in flow.calls() if flow.allocation_task(c) is not None]
    if not allocations:
        problems.append(f"no {_ALLOCATE}() call")
    for call in allocations:
        fn = flow.owner[id(call)]
        positional = call.args[1:] if flow.client_method(call) != _ALLOCATE else call.args
        pool = get_kwarg(call, "resource_pool") or (positional[0] if positional else None)
        if "POOL" not in flow.tag(pool, fn):
            problems.append("the allocation does not use the pool read")
        if "DEPID" not in flow.tag(get_kwarg(call, "identifier"), fn):
            problems.append(
                "the allocation identifier is not the ID of the deployment "
                "looked up from the index"
            )

    # 5. No second read of the allocated prefix.
    for call in flow.calls():
        if flow.client_method(call) not in _READ_METHODS:
            continue
        fn = flow.owner[id(call)]
        args = list(call.args) + [kw.value for kw in call.keywords]
        if flow.kind(call) == _PREFIX_KIND or any(
            flow.tag(a, fn) & {"PREFIXID", "PREFIXIDS"} for a in args
        ):
            problems.append("reads the allocated prefix again instead of reusing the returned node")
            break

    # 6. Compare, save the change, keep the unchanged prefix in the group.
    saves = flow.prefix_saves()
    if not saves:
        problems.append("never saves a changed prefix")
    for call, upsert in saves:
        if not upsert:
            problems.append("saves the prefix without allow_upsert=True")
    sites = [(call, site, loop) for call, _ in saves for site, loop in flow.save_sites(call)]
    for save, site, loop in sites:
        fn = flow.owner[id(save)]
        unchanged = _role_paths(flow, fn, site, save, loop)
        if unchanged is None:
            problems.append(
                "saves the prefix without first comparing its role and assigning the desired value only on change"
            )
            continue
        tracks = False
        for stmt in unchanged:
            for sub in ast.walk(stmt):
                if not isinstance(sub, ast.Call) or not isinstance(sub.func, ast.Attribute):
                    continue
                arg_tags: set[str] = set()
                for arg in list(sub.args) + [kw.value for kw in sub.keywords]:
                    arg_tags |= flow.tag(arg, fn)
                if sub.func.attr == "add_related_nodes" and arg_tags & {"PREFIXIDS", "PREFIXID"}:
                    tracks = True
                if sub.func.attr in ("append", "add", "extend") and arg_tags & {"PREFIXID", "PREFIXIDS"}:
                    target = sub.func.value
                    if isinstance(target, ast.Name) and _list_reaches_group(flow, target.id, fn):
                        tracks = True
        if not tracks:
            problems.append(
                "the unchanged prefix is not kept in the group with "
                "add_related_nodes(ids=[<prefix>.id])"
            )
    for call in flow.calls():
        if isinstance(call.func, ast.Attribute) and call.func.attr == "add_related_nodes":
            fn = flow.owner[id(call)]
            arg_tags: set[str] = set()
            for arg in list(call.args) + [kw.value for kw in call.keywords]:
                arg_tags |= flow.tag(arg, fn)
            if "POOLIDS" in arg_tags or "POOLID" in arg_tags:
                problems.append("keeps the shared pool ID in the group instead of the prefix ID")

    if problems:
        unique = list(dict.fromkeys(problems))
        return False, f"{name}: " + "; ".join(unique)
    return True, (
        f"one {_BATCH_KIND} batch indexed by {_BATCH_KEY_REL}.id feeds the allocation; "
        "the pool is read once and the returned prefix is compared, saved or kept"
    )


def _list_reaches_group(flow: _BatchFlow, name: str, fn: ast.AST) -> bool:
    """True when the list ``name`` in ``fn`` is passed to add_related_nodes."""
    for other in flow.functions:
        for sub in ast.walk(other):
            if (
                isinstance(sub, ast.Call)
                and isinstance(sub.func, ast.Attribute)
                and sub.func.attr == "add_related_nodes"
                and flow.owner.get(id(sub)) is other
            ):
                for arg in list(sub.args) + [kw.value for kw in sub.keywords]:
                    if other is fn and any(
                        isinstance(n, ast.Name) and n.id == name for n in ast.walk(arg)
                    ):
                        return True
                    if other is not fn and "PREFIXIDS" in flow.tag(arg, other):
                        return True
    return False


CHECKS: dict[str, Any] = {
    "traversal-uses-relationship-filter": check_traversal_uses_relationship_filter,
    "traversal-enumerates-and-checks-truncation": check_traversal_enumerates_and_checks_truncation,
    "shared-save-opts-out-of-tracking": check_shared_save_opts_out_of_tracking,
    "group-membership-from-member-side": check_group_membership_from_member_side,
    "generator-targets-existing-group": check_generator_targets_existing_group,
    "generator-runs-on-event": check_generator_runs_on_event,
    "event-site-joins-target-group": check_event_site_joins_target_group,
    "event-generator-flags-stay-off": check_event_generator_flags_stay_off,
    "path-hop-shape": check_path_hop_shape,
    # AST / relationship family (output.py)
    "relationship-hfid-form-correct": check_relationship_hfid_form_correct,
    "no-bare-string-relationship": check_no_bare_string_relationship,
    "no-overpacked-hfid-list": check_no_overpacked_hfid_list,
    "hfid-form-for-name-lookup": check_hfid_form_for_name_lookup,
    "id-form-for-uuid": check_id_form_for_uuid,
    "sdk-object-reference-used": check_sdk_object_reference_used,
    "no-list-passed-to-add": check_no_list_passed_to_add,
    "members-add-iterates": check_members_add_iterates,
    "concurrent-writes-use-add-relationships": check_concurrent_writes_use_add_relationships,
    "add-relationships-passes-ids": check_add_relationships_passes_ids,
    "preflight-or-upsert": check_preflight_or_upsert,
    "no-raw-create-without-handler": check_no_raw_create_without_handler,
    "peer-delete-present": check_peer_delete_present,
    "detach-precedes-peer-delete": check_detach_precedes_peer_delete,
    "detach-iterates-id-list": check_detach_iterates_id_list,
    "create-fields-exist-on-kind": check_create_fields_exist_on_kind,
    "empty-input-raises": check_empty_input_raises,
    "empty-input-reclaims": check_empty_input_reclaims,
    "batch-lookups-use-returned-nodes": check_batch_lookups_use_returned_nodes,
    # from_graphql hydration family (output.md)
    "imports-infrahub-node": check_imports_infrahub_node,
    "uses-from-graphql": check_uses_from_graphql,
    "no-client-get-in-loop": check_no_client_get_in_loop,
    "query-has-typename": check_query_has_typename,
    "python-block-present": check_python_block_present,
    "graphql-block-present": check_graphql_block_present,
    # watch.files family (output.yml)
    "gen-watch-present": check_gen_watch_present,
    "gen-watch-object-form": check_gen_watch_object_form,
    "gen-watch-declares-sibling-query-model": check_gen_watch_declares_sibling_query_model,
    "gen-watch-declares-shared-package": check_gen_watch_declares_shared_package,
    "gen-watch-no-third-party": check_gen_watch_no_third_party,
    "gen-watch-empty-for-self-contained": check_gen_watch_empty_for_self_contained,
}


# ---------------------------------------------------------------------------
# run_checks — top-level entry point for grader scripts
# ---------------------------------------------------------------------------


def run_checks(check_names: list[str], output_path: Path) -> dict:
    """Run named checks against a generator-task output file.

    Dispatch is by the output file's suffix: ``.md`` routes to the
    Markdown/dict family (from_graphql hydration checks, which receive the
    ``load_output`` dict), ``.yml`` / ``.yaml`` to the manifest family
    (watch.files checks, which receive the parsed mapping), anything else
    to the Python/AST family (which receive ``(tree, raw_text=...)`` from
    ``load_output_py``). A grader script requests only checks from its own
    family and passes the matching path, so they never mix within one call.

    Returns skillgrade JSON: ``{"score": float, "details": str,
    "checks": [...]}``.

    Raises ``KeyError`` if any name in ``check_names`` is not in ``CHECKS``.
    """
    suffix = Path(output_path).suffix.lower()
    markdown_mode = suffix == ".md"
    yaml_mode = suffix in (".yml", ".yaml")
    if markdown_mode:
        output = load_output(output_path)
    elif yaml_mode:
        output = load_output_yaml(output_path)
    else:
        tree, raw = load_output_py(output_path)

    entries: list[dict] = []
    passed_count = 0

    for name in check_names:
        fn = CHECKS[name]  # raises KeyError for unknown names
        try:
            if markdown_mode or yaml_mode:
                ok, msg = fn(output)
            else:
                ok, msg = fn(tree, raw_text=raw)
        except Exception as exc:  # defensive — never let one check crash all
            ok, msg = False, f"Error running check: {exc}"

        if ok:
            passed_count += 1
        entries.append({"name": name, "passed": ok, "message": msg})

    total = len(check_names)
    score = round(passed_count / total, 4) if total > 0 else 0.0

    failed_names = [e["name"] for e in entries if not e["passed"]]
    if failed_names:
        details = f"{passed_count}/{total} checks passed. Failed: {', '.join(failed_names)}"
    else:
        details = f"All {total} checks passed."

    return {"score": score, "details": details, "checks": entries}
