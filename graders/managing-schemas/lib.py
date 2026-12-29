"""Shared grader library for infrahub-managing-schemas skill evaluations.

Provides YAML parsing helpers, individual assertion check functions, a CHECKS
registry, and the top-level ``run_checks`` function that returns skillgrade
JSON format.

Usage (in a per-task grader script)::

    from pathlib import Path
    from lib import run_checks

    result = run_checks(
        ["schema-version", "attr-min-length", "dropdown-for-status"],
        Path("outputs/task-1/schema.yml"),
    )
    print(result)  # {"score": 0.67, "details": "...", "checks": [...]}
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
import ast
import io
import tokenize

try:
    import yaml
except ImportError as exc:  # pragma: no cover
    raise ImportError("PyYAML is required: pip install pyyaml") from exc


# ---------------------------------------------------------------------------
# Low-level schema traversal helpers
# ---------------------------------------------------------------------------


def _all_nodes(schema: dict) -> list[dict]:
    """Return the list of node definitions from a schema dict."""
    return schema.get("nodes", []) or []


def _all_generics(schema: dict) -> list[dict]:
    """Return the list of generic definitions from a schema dict."""
    return schema.get("generics", []) or []


def _all_attrs(node: dict) -> list[dict]:
    """Return the attribute list for a single node or generic."""
    return node.get("attributes", []) or []


def _all_rels(node: dict) -> list[dict]:
    """Return the relationship list for a single node or generic."""
    return node.get("relationships", []) or []


def _full_kind(node: dict) -> str:
    """Return the full kind string (namespace + name) for a node or generic."""
    ns = node.get("namespace", "")
    name = node.get("name", "")
    return f"{ns}{name}"


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------


def load_output(path: Path) -> tuple[dict, str]:
    """Load a YAML schema file and return ``(parsed_dict, raw_text)``.

    If the file does not exist or cannot be parsed, returns ``({}, "")``.
    """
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
#
# Each check has the signature:
#     check_*(schema: dict, **kwargs) -> tuple[bool, str]
#
# where the bool is True on pass, and str is a human-readable message.
# ---------------------------------------------------------------------------


def check_attr_min_length(schema: dict, **_: Any) -> tuple[bool, str]:
    """All attribute names must be >= 3 characters."""
    if not _all_nodes(schema) and not _all_generics(schema):
        return False, "No nodes or generics found"
    short: list[str] = []
    for node in _all_nodes(schema) + _all_generics(schema):
        for attr in _all_attrs(node):
            if len(attr.get("name", "")) < 3:
                short.append(f"{_full_kind(node)}.{attr['name']}")
    if short:
        return False, f"Short attribute names found: {', '.join(short)}"
    return True, "All attribute names >= 3 characters"


def check_dropdown_for_status(schema: dict, **_: Any) -> tuple[bool, str]:
    """Status attribute uses kind: Dropdown with choices."""
    for node in _all_nodes(schema):
        for attr in _all_attrs(node):
            if attr.get("name") == "status":
                if attr.get("kind") != "Dropdown":
                    return (
                        False,
                        f"{_full_kind(node)}.status uses kind: {attr.get('kind')}, expected Dropdown",
                    )
                if not attr.get("choices"):
                    return False, f"{_full_kind(node)}.status has no choices defined"
                return (
                    True,
                    f"{_full_kind(node)}.status uses Dropdown with {len(attr['choices'])} choices",
                )
    return False, "No status attribute found"


def check_no_deprecated_string(schema: dict, **_: Any) -> tuple[bool, str]:
    """No attribute should use the deprecated 'String' kind."""
    if not _all_nodes(schema) and not _all_generics(schema):
        return False, "No nodes or generics found"
    found: list[str] = []
    for node in _all_nodes(schema) + _all_generics(schema):
        for attr in _all_attrs(node):
            if attr.get("kind") == "String":
                found.append(f"{_full_kind(node)}.{attr['name']}")
    if found:
        return False, f"Deprecated 'String' kind used: {', '.join(found)}"
    return True, "All attributes use 'Text' (not deprecated 'String')"


def check_full_kind_references(schema: dict, **_: Any) -> tuple[bool, str]:
    """All peer references use full Namespace+Name kind."""
    all_items = _all_nodes(schema) + _all_generics(schema)
    all_rels = [rel for node in all_items for rel in _all_rels(node)]
    if not all_rels:
        return False, "No relationships found"
    defined_kinds = {_full_kind(n) for n in all_items}
    names_only = {n.get("name", "") for n in all_items}

    short: list[str] = []
    for node in all_items:
        for rel in _all_rels(node):
            peer = rel.get("peer", "")
            if not peer:
                continue
            # Skip well-known external kinds
            if peer.startswith("Builtin") or peer.startswith("Infra"):
                continue
            # A peer is "short" if it matches a node name but not the full kind
            if peer in names_only and peer not in defined_kinds:
                short.append(f"{_full_kind(node)}.{rel['name']} -> {peer}")
    if short:
        return False, f"Short peer references: {', '.join(short)}"
    return True, "All peer references use full Namespace+Name kind"


def check_human_friendly_id(schema: dict, **_: Any) -> tuple[bool, str]:
    """human_friendly_id is defined on all nodes (or inherited from a generic)."""
    if not _all_nodes(schema):
        return False, "No nodes found"
    missing: list[str] = []
    for node in _all_nodes(schema):
        if not node.get("human_friendly_id"):
            # Check if inherited from a generic that has human_friendly_id
            inherits = node.get("inherit_from", []) or []
            if inherits:
                for generic in _all_generics(schema):
                    if _full_kind(generic) in inherits and generic.get("human_friendly_id"):
                        break  # found it in the generic
                else:
                    missing.append(_full_kind(node))
            else:
                missing.append(_full_kind(node))
    if missing:
        return False, f"Missing human_friendly_id: {', '.join(missing)}"
    return True, "human_friendly_id defined on all nodes"


def check_display_label_singular(schema: dict, **_: Any) -> tuple[bool, str]:
    """Uses display_label (singular), not deprecated display_labels (plural)."""
    bad: list[str] = []
    for node in _all_nodes(schema) + _all_generics(schema):
        if "display_labels" in node:
            bad.append(_full_kind(node))
    if bad:
        return False, f"Deprecated display_labels (plural) found on: {', '.join(bad)}"
    # Check at least one node or generic has display_label
    has_label = any(
        "display_label" in n
        for n in _all_nodes(schema) + _all_generics(schema)
    )
    if not has_label:
        return False, "No display_label found on any node or generic"
    return True, "Uses display_label (singular Jinja2 string)"


def check_schema_version(schema: dict, **_: Any) -> tuple[bool, str]:
    """Schema starts with version: '1.0'."""
    version = schema.get("version")
    if version == "1.0":
        return True, "version: '1.0'"
    return False, f"version is '{version}', expected '1.0'"


def check_matching_identifiers(schema: dict, **_: Any) -> tuple[bool, str]:
    """All relationship identifier pairs match between both sides."""
    all_items = _all_nodes(schema) + _all_generics(schema)
    all_rels = [rel for node in all_items for rel in _all_rels(node)]
    if not all_rels:
        return False, "No relationships found"

    # Build a map of identifier -> list of (node_kind, rel_name, peer)
    id_map: dict[str, list[tuple[str, str, str]]] = {}
    for node in all_items:
        for rel in _all_rels(node):
            ident = rel.get("identifier")
            if ident:
                id_map.setdefault(ident, []).append(
                    (_full_kind(node), rel.get("name", ""), rel.get("peer", ""))
                )

    defined_kinds = {_full_kind(n) for n in all_items}

    # Each identifier should appear at least twice (both sides) unless the
    # peer is an external kind not defined in this schema.
    orphans: list[str] = []
    for ident, usages in id_map.items():
        if len(usages) >= 2:
            continue
        # Single usage — check if the peer is external
        peer = usages[0][2]
        if peer not in defined_kinds:
            continue  # External peer; skip
        orphans.append(f"{ident} (only on {usages[0][0]}.{usages[0][1]})")

    if orphans:
        return False, f"Orphan identifiers (only one side defined): {', '.join(orphans)}"
    return True, "All relationship identifiers match between both sides"


def check_hierarchical_generic(schema: dict, **_: Any) -> tuple[bool, str]:
    """A generic is defined with hierarchical: true."""
    for generic in _all_generics(schema):
        if generic.get("hierarchical") is True:
            return True, f"{_full_kind(generic)} has hierarchical: true"
    return False, "No generic with hierarchical: true found"


def check_inherit_from_generic(schema: dict, **_: Any) -> tuple[bool, str]:
    """All nodes inherit_from the hierarchical generic using its full kind."""
    hier_kind: str | None = None
    for generic in _all_generics(schema):
        if generic.get("hierarchical") is True:
            hier_kind = _full_kind(generic)
            break
    if not hier_kind:
        return False, "No hierarchical generic found"

    missing: list[str] = []
    for node in _all_nodes(schema):
        inherits = node.get("inherit_from", []) or []
        if hier_kind not in inherits:
            missing.append(_full_kind(node))
    if missing:
        return False, f"Nodes not inheriting from {hier_kind}: {', '.join(missing)}"
    return True, f"All nodes inherit from {hier_kind}"


def _hierarchy_nodes(schema: dict) -> list[dict]:
    """Nodes that inherit from a generic declared with ``hierarchical: true``."""
    hier_kinds = {
        _full_kind(g) for g in _all_generics(schema) if g.get("hierarchical") is True
    }
    return [
        node
        for node in _all_nodes(schema)
        if hier_kinds & set(node.get("inherit_from", []) or [])
    ]


def _hierarchy_ends(schema: dict, side: str) -> tuple[list[dict], set[str]]:
    """Return the nodes at one end of the hierarchy, and every hierarchy kind.

    ``side`` is ``"parent"`` for the roots or ``"children"`` for the leaves.
    A root is a hierarchy node that no other hierarchy node names in its
    ``children`` and whose own ``parent`` names no hierarchy node; a leaf is
    the mirror image. Reading both directions keeps a middle level that omits
    one of its two fields from being taken for an end.
    """
    other = "children" if side == "parent" else "parent"
    nodes = _hierarchy_nodes(schema)
    kinds = {_full_kind(n) for n in nodes}
    referenced_from_other: set[str] = set()
    for node in nodes:
        value = node.get(other)
        if isinstance(value, str) and value:
            referenced_from_other.add(value)
    ends = []
    for node in nodes:
        own = node.get(side)
        if _full_kind(node) in referenced_from_other:
            continue
        if isinstance(own, str) and own in kinds:
            continue
        ends.append(node)
    return ends, kinds


def _check_hierarchy_end(schema: dict, side: str, label: str) -> tuple[bool, str]:
    """Every hierarchy end carries an explicit empty string on ``side``.

    On a new kind, null or omission defaults to the hierarchy generic.
    The empty string blocks direct assignment to this field on node writes.
    """
    ends, kinds = _hierarchy_ends(schema, side)
    if not kinds:
        return False, "No node inherits from a hierarchical generic"
    if not ends:
        return False, f"No {label} node found in the hierarchy"
    wrong = []
    for node in ends:
        if side not in node:
            wrong.append(f"{_full_kind(node)} omits {side}")
        elif node[side] != "":
            wrong.append(f"{_full_kind(node)} has {side}: {node[side]!r}")
    if wrong:
        return False, (
            f"{label.capitalize()} node must set {side}: \"\" "
            f"(null or omitted defaults to the hierarchy generic): {'; '.join(wrong)}"
        )
    names = ", ".join(_full_kind(n) for n in ends)
    return True, f"{label.capitalize()} node {names} sets {side}: \"\""


def check_root_no_parent(schema: dict, **_: Any) -> tuple[bool, str]:
    """Each hierarchy root sets parent to the empty string, not null or omitted."""
    return _check_hierarchy_end(schema, "parent", "root")


def check_leaf_no_children(schema: dict, **_: Any) -> tuple[bool, str]:
    """Leaves set children to "" and no node's parent can select a leaf."""
    ok, message = _check_hierarchy_end(schema, "children", "leaf")
    if not ok:
        return False, message

    nodes = _hierarchy_nodes(schema)
    hierarchies = {_full_kind(g) for g in _all_generics(schema) if g.get("hierarchical") is True}
    for leaf in nodes:
        if leaf.get("children") != "":
            continue
        # A child writes its own parent without consulting the parent's children.
        leaf_kinds = {_full_kind(leaf), *leaf["inherit_from"]}
        for node in nodes:
            parent = node.get("parent")
            if parent is not None and not isinstance(parent, str):
                return False, f"{_full_kind(node)}.parent must be a single kind or an empty string"
            peers = {parent} if parent is not None else hierarchies.intersection(node["inherit_from"])
            if peers & leaf_kinds:
                return False, f"{_full_kind(node)}.parent allows leaf {_full_kind(leaf)}"
    return True, message


def check_hierarchy_write_cases(schema: dict, *, raw_text: str = "", **_: Any) -> tuple[bool, str]:
    """Score the independent write cases in the location task's YAML comment."""
    notes = re.findall(r"^#[ \t]*accepted_writes:[ \t]*(.*)$", raw_text, re.MULTILINE)
    if len(notes) != 1:
        return False, "Expected one top-level accepted_writes comment"
    try:
        writes = yaml.safe_load(notes[0])
    except yaml.YAMLError:
        return False, "Invalid YAML in accepted_writes"
    # Bay defaults to the generic in both schemas. RelationshipAdd checks the
    # children peer, which changes from the generic to Shed on the retry.
    # Neither a null nor an omitted patch overrides that peer on Depot.
    if not isinstance(writes, list) or not all(isinstance(case, str) for case in writes):
        return False, "accepted_writes must be a list of case IDs"
    if sorted(writes) != ["add_link", "bay_retry", "bay_save"]:
        return False, f"Expected bay_save, add_link and bay_retry only in accepted_writes, got {writes!r}"
    for field, expected in (
        ("depot_saves", ["accepted", "refused"]),
        ("rack_parent", ["mandatory", "optional"]),
    ):
        notes = re.findall(rf"^#[ \t]*{field}:[ \t]*(.*)$", raw_text, re.MULTILINE)
        if len(notes) != 1:
            return False, f"Expected one top-level {field} comment"
        try:
            outcomes = yaml.safe_load(notes[0])
        except yaml.YAMLError:
            return False, f"Invalid YAML in {field}"
        if outcomes != expected:
            return False, f"Expected {field}: {expected}"
    return True, "Correct write predictions and parent requirements for both load orders"


def check_correct_hierarchy_chain(schema: dict, **_: Any) -> tuple[bool, str]:
    """Require each child to name its immediate parent in Region->Site->Room->Rack."""
    nodes_by_name: dict[str, dict] = {}
    for node in _all_nodes(schema):
        name_lower = node.get("name", "").lower()
        nodes_by_name[name_lower] = node

    expected = [("region", "site"), ("site", "room"), ("room", "rack")]
    issues: list[str] = []
    for parent_name, child_name in expected:
        parent_node = nodes_by_name.get(parent_name)
        child_node = nodes_by_name.get(child_name)
        if not parent_node:
            issues.append(f"Node '{parent_name}' not found")
            continue
        if not child_node:
            issues.append(f"Node '{child_name}' not found")
            continue

        children_val = parent_node.get("children", "")
        child_kind = _full_kind(child_node)
        if children_val:
            if isinstance(children_val, list):
                children_tokens = [str(v) for v in children_val]
            else:
                children_tokens = [str(children_val)]
            if child_kind not in children_tokens:
                issues.append(
                    f"{_full_kind(parent_node)}.children does not reference {child_kind}"
                )

        parent_kind = _full_kind(parent_node)
        if child_node.get("parent") != parent_kind:
            issues.append(f"{_full_kind(child_node)}.parent must be {parent_kind}")

    if issues:
        return False, "; ".join(issues)
    return True, "Region->Site->Room->Rack hierarchy is correct"


def check_two_endpoint_relationships(schema: dict, **_: Any) -> tuple[bool, str]:
    """Circuit has two endpoint relationships (side_a/side_z)."""
    for node in _all_nodes(schema):
        if node.get("name", "").lower() == "circuit":
            endpoint_rels = [
                rel.get("name")
                for rel in _all_rels(node)
                if "endpoint" in rel.get("name", "").lower() or "side" in rel.get("name", "").lower()
            ]
            if len(endpoint_rels) >= 2:
                return (
                    True,
                    f"Circuit has {len(endpoint_rels)} endpoint relationships: {', '.join(endpoint_rels)}",
                )
            elif len(endpoint_rels) == 1:
                return (
                    False,
                    f"Circuit has only 1 endpoint relationship: {endpoint_rels[0]} (expected 2 for side_a/side_z)",
                )
            else:
                return False, "Circuit has no endpoint relationships"
    return False, "No Circuit node found"


def check_attribute_kind_relationships(schema: dict, **_: Any) -> tuple[bool, str]:
    """Circuit-to-Provider uses kind: Attribute with matching identifiers."""
    for node in _all_nodes(schema):
        if node.get("name", "").lower() == "circuit":
            for rel in _all_rels(node):
                peer = rel.get("peer", "").lower()
                if "provider" in peer:
                    kind = rel.get("kind")
                    if kind == "Attribute":
                        return True, f"Circuit.{rel['name']} -> {rel['peer']} uses kind: Attribute"
                    return (
                        False,
                        f"Circuit.{rel['name']} -> {rel['peer']} uses kind: {kind}, expected Attribute",
                    )
    return False, "No Circuit-to-Provider relationship found"


def check_endpoint_device_relationship(schema: dict, **_: Any) -> tuple[bool, str]:
    """CircuitEndpoint-to-Device uses kind: Attribute with matching identifiers."""
    for node in _all_nodes(schema):
        name = node.get("name", "").lower()
        if "endpoint" in name:
            for rel in _all_rels(node):
                rel_name = rel.get("name", "").lower()
                rel_peer = rel.get("peer", "").lower()
                if "device" in rel_name or "device" in rel_peer:
                    kind = rel.get("kind")
                    if kind == "Attribute":
                        return True, f"{_full_kind(node)}.{rel['name']} uses kind: Attribute"
                    return (
                        False,
                        f"{_full_kind(node)}.{rel['name']} uses kind: {kind}, expected Attribute",
                    )
    return False, "No Endpoint-to-Device relationship found"


def check_parent_rel_optional_false(schema: dict, **_: Any) -> tuple[bool, str]:
    """Every relationship with kind: Parent must have optional: false and cardinality: one.

    Server-validated by `_validate_parents_one_schema` — the schema fails to
    load if a Parent relationship is optional or has cardinality != one.
    """
    all_items = _all_nodes(schema) + _all_generics(schema)
    bad: list[str] = []
    found_any = False
    for node in all_items:
        for rel in _all_rels(node):
            if rel.get("kind") != "Parent":
                continue
            found_any = True
            ref = f"{_full_kind(node)}.{rel.get('name', '')}"
            if rel.get("optional", True) is not False:
                bad.append(f"{ref} missing optional: false")
            if rel.get("cardinality") != "one":
                bad.append(f"{ref} cardinality is {rel.get('cardinality')!r}, expected 'one'")
    if not found_any:
        return False, "No kind: Parent relationship found"
    if bad:
        return False, "; ".join(bad)
    return True, "All kind: Parent relationships have optional: false and cardinality: one"


def check_parent_rel_single(schema: dict, **_: Any) -> tuple[bool, str]:
    """Each node has at most one relationship with kind: Parent."""
    all_items = _all_nodes(schema) + _all_generics(schema)
    bad: list[str] = []
    for node in all_items:
        parents = [rel for rel in _all_rels(node) if rel.get("kind") == "Parent"]
        if len(parents) > 1:
            names = ", ".join(p.get("name", "?") for p in parents)
            bad.append(f"{_full_kind(node)} has {len(parents)} Parent rels: {names}")
    if bad:
        return False, "; ".join(bad)
    return True, "Every node has at most one kind: Parent relationship"


def check_computed_jinja2_readonly(schema: dict, **_: Any) -> tuple[bool, str]:
    """Every attribute with computed_attribute must have read_only: true.

    Required pairing — the system populates the value on every save, so
    user writes must be blocked. Infrahub validates this at schema load.
    """
    all_items = _all_nodes(schema) + _all_generics(schema)
    bad: list[str] = []
    found_any = False
    for node in all_items:
        for attr in _all_attrs(node):
            if "computed_attribute" not in attr:
                continue
            found_any = True
            ref = f"{_full_kind(node)}.{attr.get('name', '')}"
            if attr.get("read_only") is not True:
                bad.append(f"{ref} missing read_only: true")
    if not found_any:
        return False, "No computed_attribute found"
    if bad:
        return False, "; ".join(bad)
    return True, "All computed_attribute fields have read_only: true"


def check_computed_jinja2_kind(schema: dict, **_: Any) -> tuple[bool, str]:
    """Every computed_attribute uses kind: Jinja2 with a non-empty template."""
    all_items = _all_nodes(schema) + _all_generics(schema)
    bad: list[str] = []
    found_any = False
    for node in all_items:
        for attr in _all_attrs(node):
            comp = attr.get("computed_attribute")
            if not comp:
                continue
            found_any = True
            ref = f"{_full_kind(node)}.{attr.get('name', '')}"
            if comp.get("kind") != "Jinja2":
                bad.append(f"{ref} computed_attribute.kind is {comp.get('kind')!r}, expected 'Jinja2'")
            if not comp.get("jinja2_template"):
                bad.append(f"{ref} missing jinja2_template")
    if not found_any:
        return False, "No computed_attribute found"
    if bad:
        return False, "; ".join(bad)
    return True, "All computed_attribute entries use kind: Jinja2 with a template"


def _resolved_on_delete(rel: dict) -> str:
    """The on_delete Infrahub applies to a relationship.

    An explicit value wins. An omitted one resolves from the kind: cascade on
    Component, no-action on every other kind. A relationship with no kind is
    Generic.
    """
    explicit = rel.get("on_delete")
    if explicit is not None:
        return str(explicit)
    return "cascade" if rel.get("kind", "Generic") == "Component" else "no-action"


def _on_delete_source(rel: dict) -> str:
    """Say where the resolved on_delete came from, for check messages."""
    if rel.get("on_delete") is not None:
        return "explicit"
    return f"omitted on kind {rel.get('kind', 'Generic')}"


def _relationship_containers(schema: dict) -> list[dict]:
    """Nodes, generics and node extensions: everything that declares relationships."""
    extensions = schema.get("extensions") or {}
    return _all_nodes(schema) + _all_generics(schema) + (extensions.get("nodes", []) or [])


# A valid namespace is one capital then lowercase letters or digits, so the
# name of a kind the answer does not define starts at the next capital.
_KIND_SPLIT = re.compile(r"^[A-Z][a-z0-9]+(?P<name>[A-Z]\w*)$")


def _peer_name(peer: str, defined: dict[str, str]) -> str:
    """The name part of a peer kind: from its definition when the answer has
    one, otherwise split off the namespace. A kind that does not split is
    returned whole, so a short kind such as ``IPAddress`` still counts."""
    if peer in defined:
        return defined[peer]
    m = _KIND_SPLIT.match(peer)
    return m["name"] if m else peer


def check_on_delete_cascade_present(schema: dict, **_: Any) -> tuple[bool, str]:
    """A relationship to the HealthCheck node resolves to on_delete: cascade.

    Used in the service-cascade eval, where the prompt says health checks
    have no meaning without their VIPService and must be deleted with it.
    The resolved value is what Infrahub acts on, so an explicit cascade and
    a kind: Component relationship that omits on_delete both pass.

    The task asks the answer to create the HealthCheck node, so its kind is
    read from the node or generic whose name is exactly HealthCheck, and only
    relationships whose peer is that kind count. A cascade elsewhere does
    not: on a differently named kind such as ServiceLBMonitorHealthCheck, or
    on the HealthCheck's Parent relationship back to the VIPService. With no
    such definition, or more than one, the check cannot tell which kind the
    task means and fails.
    """
    targets = sorted(
        {_full_kind(d) for d in _all_nodes(schema) + _all_generics(schema) if d.get("name") == "HealthCheck"}
    )
    if not targets:
        return False, "No node or generic named HealthCheck is defined"
    if len(targets) > 1:
        return False, "Several nodes or generics are named HealthCheck: " + ", ".join(targets)
    target = targets[0]
    refs: list[str] = []
    cascading: list[str] = []
    for node in _relationship_containers(schema):
        owner = node.get("kind") or _full_kind(node)
        for rel in _all_rels(node):
            if str(rel.get("peer", "")) != target:
                continue
            ref = f"{owner}.{rel.get('name', '')}"
            resolved = _resolved_on_delete(rel)
            source = _on_delete_source(rel)
            refs.append(f"{ref} resolves to on_delete {resolved!r} ({source})")
            if resolved == "cascade":
                cascading.append(f"{ref} ({source})")
    if not refs:
        return False, f"No relationship references {target}"
    if not cascading:
        return False, "No HealthCheck relationship resolves to cascade: " + "; ".join(refs)
    return True, f"HealthCheck relationships resolving to cascade: {', '.join(cascading)}"


def check_ip_reference_not_cascade(schema: dict, **_: Any) -> tuple[bool, str]:
    """Every relationship to an IP address node resolves to on_delete: no-action.

    Used in evals where the prompt says the IP is shared and must survive the
    owner's deletion. The resolved value is what Infrahub acts on, so a
    kind: Component relationship that omits on_delete fails: it cascades.
    Any value other than no-action fails, so an unknown value is not a pass.

    The IP kind usually comes from another schema (IpamIPAddress), so it
    cannot be read from a definition in the answer. A peer counts when the
    name part of its kind is exactly IPAddress: taken from the answer's own
    definition when it has one, otherwise from the kind with its namespace
    split off. A kind that only contains the word, such as IpamIPAddressPool
    or ServiceLBVirtualIPAddress, does not count.
    """
    defined = {_full_kind(d): str(d.get("name", "")) for d in _all_nodes(schema) + _all_generics(schema)}
    refs: list[str] = []
    bad: list[str] = []
    for node in _relationship_containers(schema):
        owner = node.get("kind") or _full_kind(node)
        for rel in _all_rels(node):
            if _peer_name(str(rel.get("peer", "")), defined) != "IPAddress":
                continue
            ref = f"{owner}.{rel.get('name', '')}"
            refs.append(ref)
            resolved = _resolved_on_delete(rel)
            if resolved != "no-action":
                bad.append(f"{ref} resolves to on_delete {resolved!r} ({_on_delete_source(rel)})")
    if not refs:
        return False, "No relationship references an IP address node"
    if bad:
        return False, "IP reference deletes the shared IP: " + "; ".join(bad)
    return True, f"IP references resolve to no-action: {', '.join(refs)}"


def check_generate_template_concrete_only(schema: dict, **_: Any) -> tuple[bool, str]:
    """generate_template: true must only appear on concrete nodes, never generics.

    Generics are not instantiable, so the Object Template clone UX is
    meaningless on them.
    """
    bad_generics: list[str] = []
    for generic in _all_generics(schema):
        if generic.get("generate_template") is True:
            bad_generics.append(_full_kind(generic))
    if bad_generics:
        return False, f"generate_template: true on generics: {', '.join(bad_generics)}"

    flagged_nodes = [
        _full_kind(node) for node in _all_nodes(schema) if node.get("generate_template") is True
    ]
    if not flagged_nodes:
        return False, "No node sets generate_template: true"
    return True, f"generate_template: true on concrete nodes only: {', '.join(flagged_nodes)}"


def check_generate_profile_concrete_only(schema: dict, **_: Any) -> tuple[bool, str]:
    """generate_profile: true must appear on concrete nodes, never generics.

    Profiles generate a companion Profile<Kind> for an instantiable node;
    generics are not instantiable, so the flag is meaningless on them.
    """
    bad_generics = [
        _full_kind(g) for g in _all_generics(schema) if g.get("generate_profile") is True
    ]
    if bad_generics:
        return False, f"generate_profile: true on generics: {', '.join(bad_generics)}"

    flagged = [
        _full_kind(n) for n in _all_nodes(schema) if n.get("generate_profile") is True
    ]
    if not flagged:
        return False, "No node sets generate_profile: true"
    return True, f"generate_profile: true on concrete nodes only: {', '.join(flagged)}"


def _skill_dir(name: str) -> Path:
    """The copy of skill `name` this grader can read.

    The repository keeps skills under skills/. A skillgrade trial has no
    skills/ at its root: it copies them into .claude/skills/ and
    .agents/skills/, so a path built from skills/ alone finds nothing.
    """
    root = Path(__file__).resolve().parents[2]
    for base in ("skills", ".claude/skills", ".agents/skills"):
        if (root / base / name).is_dir():
            return root / base / name
    return root / "skills" / name


_FETCH_SCRIPT = _skill_dir("infrahub-managing-schemas") / "scripts" / "fetch_schema_limits.py"
_SCHEMA_LIMITS_CACHE: dict[str, dict[str, int]] | None = None
_SCHEMA_LIMITS_ERROR: str | None = None
_SCHEMA_NAMES = ("NodeSchema", "GenericSchema",
                 "AttributeSchema", "RelationshipSchema")


def _load_schema_limits() -> tuple[dict[str, dict[str, int]] | None, str | None]:
    """Run the shared fetch script and return per-schema maxLength tables.

    Caches the result for the lifetime of the process. On any failure
    (script missing, non-zero exit, malformed JSON) limits are ``None``
    and an error string is returned for the caller to surface.
    """
    global _SCHEMA_LIMITS_CACHE, _SCHEMA_LIMITS_ERROR
    if _SCHEMA_LIMITS_CACHE is not None:
        return _SCHEMA_LIMITS_CACHE, None
    if _SCHEMA_LIMITS_ERROR is not None:
        return None, _SCHEMA_LIMITS_ERROR

    import json
    import subprocess
    import sys

    if not _FETCH_SCRIPT.is_file():
        _SCHEMA_LIMITS_ERROR = f"fetch script not found at {_FETCH_SCRIPT}"
        return None, _SCHEMA_LIMITS_ERROR

    try:
        proc = subprocess.run(
            [sys.executable, str(_FETCH_SCRIPT)],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _SCHEMA_LIMITS_ERROR = f"{type(exc).__name__}: {exc}"
        return None, _SCHEMA_LIMITS_ERROR

    if proc.returncode != 0:
        stderr = (proc.stderr or "").strip().splitlines()[-1:] or ["non-zero exit"]
        _SCHEMA_LIMITS_ERROR = f"exit {proc.returncode}: {stderr[0]}"
        return None, _SCHEMA_LIMITS_ERROR

    try:
        full = json.loads(proc.stdout)
    except ValueError as exc:
        _SCHEMA_LIMITS_ERROR = f"invalid JSON from fetch script: {exc}"
        return None, _SCHEMA_LIMITS_ERROR

    # Project {SchemaName: {field: {minLength, maxLength, pattern}}}
    # down to {SchemaName: {field: maxLength}} for the cap-only check.
    limits: dict[str, dict[str, int]] = {}
    for name in _SCHEMA_NAMES:
        limits[name] = {
            field: info["maxLength"]
            for field, info in full.get(name, {}).items()
            if "maxLength" in info
        }
    # An empty table means the script read the wrong definition name, not
    # that Infrahub has no caps: report the check as not verified.
    empty = sorted(name for name, table in limits.items() if not table)
    if empty:
        _SCHEMA_LIMITS_ERROR = f"fetch script returned no maxLength caps for {', '.join(empty)}"
        return None, _SCHEMA_LIMITS_ERROR
    _SCHEMA_LIMITS_CACHE = limits
    return limits, None


def check_string_limits(schema: dict, **_: Any) -> tuple[bool, str]:
    """All schema string fields fit Infrahub's load-time max_length caps.

    Delegates to ``skills/infrahub-managing-schemas/scripts/fetch_schema_limits.py``
    so the source-of-truth URL and extraction logic live in exactly one
    place across the repo. If the script cannot read the caps (no network,
    a script error, an empty table), the check fails: a schema it could not
    measure is not a schema within limits.
    """
    limits, error = _load_schema_limits()
    if limits is None:
        return False, (
            f"String-length caps not verified — fetch_schema_limits.py failed "
            f"({error}), so the schema could not be measured against them."
        )

    def _check(ref: str, obj: dict, table: dict[str, int], issues: list[str]) -> None:
        for field, cap in table.items():
            value = obj.get(field)
            if isinstance(value, str) and len(value) > cap:
                issues.append(f"{ref}.{field}={len(value)} (max {cap})")

    issues: list[str] = []
    for node in _all_nodes(schema):
        ref = _full_kind(node) or "<unnamed>"
        _check(ref, node, limits["NodeSchema"], issues)
        for attr in _all_attrs(node):
            _check(f"{ref}.{attr.get('name', '?')}", attr, limits["AttributeSchema"], issues)
        for rel in _all_rels(node):
            _check(f"{ref}.{rel.get('name', '?')}", rel, limits["RelationshipSchema"], issues)
    for generic in _all_generics(schema):
        ref = _full_kind(generic) or "<unnamed>"
        _check(ref, generic, limits["GenericSchema"], issues)
        for attr in _all_attrs(generic):
            _check(f"{ref}.{attr.get('name', '?')}", attr, limits["AttributeSchema"], issues)
        for rel in _all_rels(generic):
            _check(f"{ref}.{rel.get('name', '?')}", rel, limits["RelationshipSchema"], issues)

    if issues:
        return False, "Over-limit string fields: " + "; ".join(issues)
    return True, "All string fields within max_length caps (per fetch_schema_limits.py)"


def check_core_artifact_target_concrete(schema: dict, **_: Any) -> tuple[bool, str]:
    """CoreArtifactTarget is inherited only by concrete nodes, not by generics.

    Generics cannot be artifact targets — artifacts attach to instances.
    """
    bad_generics: list[str] = []
    for generic in _all_generics(schema):
        inherits = generic.get("inherit_from", []) or []
        if "CoreArtifactTarget" in inherits:
            bad_generics.append(_full_kind(generic))
    if bad_generics:
        return False, f"CoreArtifactTarget on generics: {', '.join(bad_generics)}"

    inheriting_nodes = [
        _full_kind(node)
        for node in _all_nodes(schema)
        if "CoreArtifactTarget" in (node.get("inherit_from", []) or [])
    ]
    if not inheriting_nodes:
        return False, "No node inherits from CoreArtifactTarget"
    return True, f"CoreArtifactTarget inherited by concrete nodes only: {', '.join(inheriting_nodes)}"


_CORE_FILE_OBJECT_RESERVED_ATTRS = {
    "file_name",
    "file_size",
    "file_type",
    "checksum",
    "storage_id",
}

_FILE_BYPASS_TEXT_ATTR_NAMES = {
    "file_url",
    "file_path",
    "file_name",
    "filename",
    "url",
    "path",
    "location",
}


def _nodes_inheriting_core_file_object(schema: dict) -> list[dict]:
    return [
        node
        for node in _all_nodes(schema)
        if "CoreFileObject" in (node.get("inherit_from", []) or [])
    ]


def check_core_file_object_inherited(schema: dict, **_: Any) -> tuple[bool, str]:
    """At least one concrete node inherits from CoreFileObject."""
    inheriting = [_full_kind(node) for node in _nodes_inheriting_core_file_object(schema)]
    if not inheriting:
        return False, "No node inherits from CoreFileObject"
    return True, f"CoreFileObject inherited by: {', '.join(inheriting)}"


def check_file_object_on_node_not_generic(schema: dict, **_: Any) -> tuple[bool, str]:
    """CoreFileObject is inherited only by concrete nodes, not by generics.

    Generics aren't instantiable — files have nothing to upload to.
    """
    bad_generics = [
        _full_kind(generic)
        for generic in _all_generics(schema)
        if "CoreFileObject" in (generic.get("inherit_from", []) or [])
    ]
    if bad_generics:
        return False, f"CoreFileObject on generics: {', '.join(bad_generics)}"
    return True, "CoreFileObject not declared on any generic"


def check_no_reserved_file_attrs(schema: dict, **_: Any) -> tuple[bool, str]:
    """Nodes inheriting CoreFileObject must not redeclare reserved attributes.

    file_name, file_size, file_type, checksum, storage_id are system-managed
    and read-only; redeclaring collides with inherited definitions.
    """
    violations: list[str] = []
    for node in _nodes_inheriting_core_file_object(schema):
        kind = _full_kind(node)
        for attr in _all_attrs(node):
            name = attr.get("name")
            if name in _CORE_FILE_OBJECT_RESERVED_ATTRS:
                violations.append(f"{kind}.{name}")
    if violations:
        return False, (
            "Reserved CoreFileObject attributes redeclared: "
            + ", ".join(violations)
        )
    return True, "No reserved CoreFileObject attributes redeclared"


def check_no_filename_text_bypass(schema: dict, **_: Any) -> tuple[bool, str]:
    """Nodes inheriting CoreFileObject must not also store a path/URL Text attr.

    A Text attribute named url/path/file_url/file_path/filename/location on a
    CoreFileObject heir is the bypass antipattern — the file should live in
    object storage, not be a string pointer alongside it.
    """
    violations: list[str] = []
    for node in _nodes_inheriting_core_file_object(schema):
        kind = _full_kind(node)
        for attr in _all_attrs(node):
            name = attr.get("name")
            if (
                name in _FILE_BYPASS_TEXT_ATTR_NAMES
                and attr.get("kind") == "Text"
                and name not in _CORE_FILE_OBJECT_RESERVED_ATTRS
            ):
                violations.append(f"{kind}.{name}")
    if violations:
        return False, (
            "Text attributes that bypass CoreFileObject storage: "
            + ", ".join(violations)
        )
    return True, "No bypass Text attributes alongside CoreFileObject inheritance"


# ---------------------------------------------------------------------------
# Branch-first workflow checks (text-based)
#
# The branch-first task produces a rollout *plan* (Markdown / commands), not a
# schema YAML, so these inspect ``raw_text`` rather than the parsed ``schema``.
# Patterns are intentionally duplicated from graders/managing-objects/lib.py —
# the skills' graders are independently owned, so we copy rather than hoist.
# ---------------------------------------------------------------------------


# The change should be scoped to a dedicated branch. Any of these is a strong
# signal the plan keeps the write off the default branch: an explicit
# `--branch` flag, an `infrahubctl branch create` step, or prose that puts the
# work on a branch.
_BRANCH_PATTERNS = [
    re.compile(r"--branch\b", re.IGNORECASE),
    re.compile(r"\bbranch\s+create\b", re.IGNORECASE),
    re.compile(r"\bcreate\s+(?:a\s+)?(?:new\s+)?branch\b", re.IGNORECASE),
    re.compile(r"\b(?:on|onto|to|use|using|in|via|a)\s+(?:a\s+)?(?:new\s+|named\s+|feature\s+|separate\s+)?branch\b", re.IGNORECASE),
    re.compile(r"\bbranch[-_]?(?:name|first)\b", re.IGNORECASE),
]


def check_recommends_branch(schema: dict, *, raw_text: str = "", **_: Any) -> tuple[bool, str]:
    """Fail if the plan does not scope the schema change to a branch."""
    for pat in _BRANCH_PATTERNS:
        if pat.search(raw_text):
            return True, f"Recommends a branch (matched {pat.pattern!r})"
    return False, "Does not recommend applying the schema change on a branch"


# The plan should make clear the dedicated branch is the safe alternative to
# the default branch: cautioning against loading straight to the default
# branch (named generically, or by its conventional name `main`), routing
# through the proposed-change / merge review path, or noting the branch is
# discardable.
_DEFAULT_BRANCH_RISK_PATTERNS = [
    re.compile(r"\b(?:not|instead of|rather than|avoid|without|never|off)\b[^.\n]{0,40}\bdefault\s+branch\b", re.IGNORECASE),
    re.compile(r"\b(?:directly|straight)\s+(?:in)?to\s+(?:the\s+)?default\s+branch\b", re.IGNORECASE),
    re.compile(r"\b(?:not|instead of|rather than|avoid|without|never|off)\b[^.\n]{0,40}\bmain\b", re.IGNORECASE),
    re.compile(r"\b(?:directly|straight)\s+(?:in)?to\s+(?:the\s+)?`?main`?\b", re.IGNORECASE),
    re.compile(r"\bproposed[-\s]?change\b", re.IGNORECASE),
    re.compile(r"\bmerge\b", re.IGNORECASE),
    re.compile(r"\bdiscard\b", re.IGNORECASE),
    re.compile(r"\bthrow\s+(?:it\s+)?away\b", re.IGNORECASE),
    re.compile(r"\b(?:delete|drop)\s+the\s+branch\b", re.IGNORECASE),
]


def check_explains_default_branch_risk_or_review(schema: dict, *, raw_text: str = "", **_: Any) -> tuple[bool, str]:
    """Fail if the plan neither warns about the default branch nor routes through review."""
    for pat in _DEFAULT_BRANCH_RISK_PATTERNS:
        if pat.search(raw_text):
            return True, f"Explains default-branch risk / review path (matched {pat.pattern!r})"
    return False, "Does not caution against the default branch or mention the review/merge/discard path"


# ---------------------------------------------------------------------------
# Check registry
# ---------------------------------------------------------------------------

def check_inverse_reuses_forward_identifier(schema: dict, **_: Any) -> tuple[bool, str]:
    """The added inverse reuses the pre-existing forward identifier verbatim.

    The task seeds an existing forward relationship whose identifier is the
    auto-generated-looking ``dcimdevice__dciminterface``. Adding the inverse
    must reuse that exact string on both sides. Inventing a fresh identifier
    (e.g. ``device__interfaces``) and renaming the forward side to match is
    the antipattern this check guards against — a rename fails on a live
    instance with ``not_supported`` because the identifier is immutable.
    ``check_matching_identifiers`` cannot catch it: it passes as long as both
    sides agree, even when both were renamed to an invented value.
    """
    expected = "dcimdevice__dciminterface"
    all_items = _all_nodes(schema) + _all_generics(schema)

    link_idents: set[str] = set()
    inverse_found = False
    for node in all_items:
        for rel in _all_rels(node):
            peer = rel.get("peer", "")
            name = rel.get("name", "")
            # Relationships that form the Device <-> Interface link.
            if peer.startswith("Dcim") and ("Device" in peer or "Interface" in peer):
                ident = rel.get("identifier")
                if ident:
                    link_idents.add(ident)
                if name == "device":
                    inverse_found = True

    if not inverse_found:
        return False, "No inverse 'device' relationship was added on the interface side"
    if link_idents != {expected}:
        return False, (
            f"Device/Interface identifiers must reuse '{expected}' verbatim; "
            f"found {sorted(link_idents)} — inventing a new identifier and renaming "
            "the forward side is the antipattern (immutable identifier)"
        )
    return True, f"Inverse reuses the forward identifier '{expected}' verbatim"


# ---------------------------------------------------------------------------
# Canonical key order (skills/infrahub-managing-schemas/rules/format-schema-files.md)
# ---------------------------------------------------------------------------
#
# PyYAML builds plain dicts, and dicts preserve insertion order, so the parsed
# document reflects the authored key order of the file. Every check below is
# therefore a pure structural assertion on the parsed schema — no CLI needed.

# Top-level keys, in canonical order. `version` leads; the entity sections
# follow in this order. Keys not listed are ignored.
_FILE_ORDER = ["version", "generics", "nodes", "extensions"]

# The keys an entity (node or generic) must lead with, and the two long list
# keys it must end with.
_ENTITY_LEADING = ["name", "namespace"]
_ENTITY_TRAILING = ["attributes", "relationships"]

# Canonical order of the keys inside a single dropdown choice.
_CHOICE_ORDER = ["name", "label", "description", "color"]

# An entry under `extensions.nodes` targets an existing kind, so `kind` leads
# where a node would lead with name/namespace. The trailing lists are the same.
_EXTENSION_LEADING = ["kind"]


def _relative_order_ok(keys: list[str], canonical: list[str]) -> bool:
    """True if the canonical keys present in ``keys`` appear in canonical order."""
    present = [key for key in keys if key in canonical]
    return present == sorted(present, key=canonical.index)


def _all_extension_nodes(schema: dict) -> list[dict]:
    """Return the node entries declared under the top-level `extensions` block."""
    extensions = schema.get("extensions") or {}
    if not isinstance(extensions, dict):
        return []
    return extensions.get("nodes", []) or []


def check_file_key_order(schema: dict, **_: Any) -> tuple[bool, str]:
    """Top-level keys follow version -> generics -> nodes -> extensions."""
    if not schema:
        return False, "No schema content to inspect"

    keys = list(schema.keys())
    if not _relative_order_ok(keys, _FILE_ORDER):
        present = [key for key in keys if key in _FILE_ORDER]
        return False, (
            f"Top-level keys are ordered {present}; canonical order is "
            "version -> generics -> nodes -> extensions"
        )
    return True, "Top-level keys are in canonical order"


def _entity_key_order_error(entity: dict, leading_order: list[str], label: str) -> str | None:
    """Return an error string if one entity's keys break the canonical order."""
    keys = list(entity.keys())

    if not _relative_order_ok(keys, leading_order):
        return (
            f"{label}: identity keys are ordered "
            f"{[key for key in keys if key in leading_order]}; canonical order is "
            f"{' then '.join(leading_order)}"
        )

    leading = [key for key in keys if key in leading_order]
    if keys[: len(leading)] != leading:
        return f"{label}: identity keys {leading} are not first; file leads with {keys[: len(leading) + 1]}"

    trailing = [key for key in keys if key in _ENTITY_TRAILING]
    if not _relative_order_ok(keys, _ENTITY_TRAILING):
        return f"{label}: 'relationships' precedes 'attributes'; attributes come first"
    if trailing and keys[-len(trailing) :] != trailing:
        return (
            f"{label}: {trailing} must be the last key(s); the entry instead ends with "
            f"{keys[-len(trailing) :]}"
        )
    return None


def check_entity_key_order(schema: dict, **_: Any) -> tuple[bool, str]:
    """Nodes/generics lead with name/namespace (extensions with kind) and end with the lists."""
    entities = _all_generics(schema) + _all_nodes(schema)
    extensions = _all_extension_nodes(schema)
    if not entities and not extensions:
        return False, "No nodes, generics, or extensions found"

    for entity in entities:
        if not isinstance(entity, dict):
            continue
        error = _entity_key_order_error(entity, _ENTITY_LEADING, _full_kind(entity) or "<unnamed>")
        if error:
            return False, error

    for extension in extensions:
        if not isinstance(extension, dict):
            continue
        label = f"extensions.nodes[{extension.get('kind', '<unnamed>')}]"
        error = _entity_key_order_error(extension, _EXTENSION_LEADING, label)
        if error:
            return False, error

    counted = [f"{len(entities)} node(s)/generic(s)"]
    if extensions:
        counted.append(f"{len(extensions)} extension(s)")
    return True, f"Canonical key order on {' and '.join(counted)}"


def _labelled_entities(schema: dict) -> list[tuple[str, dict]]:
    """Every node, generic, and extension entry paired with a label for messages."""
    labelled: list[tuple[str, dict]] = [
        (_full_kind(entity) or "<unnamed>", entity)
        for entity in _all_generics(schema) + _all_nodes(schema)
        if isinstance(entity, dict)
    ]
    labelled += [
        (f"extensions.nodes[{extension.get('kind', '<unnamed>')}]", extension)
        for extension in _all_extension_nodes(schema)
        if isinstance(extension, dict)
    ]
    return labelled


def check_order_weight_key_last(schema: dict, **_: Any) -> tuple[bool, str]:
    """order_weight is the final key of every attribute and relationship that has it."""
    entities = _labelled_entities(schema)
    if not entities:
        return False, "No nodes, generics, or extensions found"

    seen = 0
    for kind, entity in entities:
        for section, items in (("attribute", _all_attrs(entity)), ("relationship", _all_rels(entity))):
            for item in items:
                if not isinstance(item, dict) or "order_weight" not in item:
                    continue
                seen += 1
                keys = list(item.keys())
                if keys[-1] != "order_weight":
                    return False, (
                        f"{kind}.{item.get('name', '<unnamed>')} ({section}): 'order_weight' is "
                        f"followed by {keys[keys.index('order_weight') + 1 :]}; it must be the last key"
                    )

    if seen == 0:
        return False, "No attribute or relationship declares order_weight"
    return True, f"'order_weight' is the last key on all {seen} item(s) that declare it"


def check_choice_key_order(schema: dict, **_: Any) -> tuple[bool, str]:
    """Dropdown choice keys follow name -> label -> description -> color."""
    seen = 0
    for kind, entity in _labelled_entities(schema):
        for attr in _all_attrs(entity):
            if not isinstance(attr, dict):
                continue
            choices = attr.get("choices")
            if not isinstance(choices, list):
                continue
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                seen += 1
                keys = list(choice.keys())
                if keys[0] != "name":
                    return False, (
                        f"{kind}.{attr.get('name', '<unnamed>')}: choice "
                        f"'{choice.get('name', '?')}' does not lead with 'name' (found '{keys[0]}')"
                    )
                if not _relative_order_ok(keys, _CHOICE_ORDER):
                    present = [key for key in keys if key in _CHOICE_ORDER]
                    return False, (
                        f"{kind}.{attr.get('name', '<unnamed>')}: choice "
                        f"'{choice.get('name', '?')}' keys ordered {present}; canonical order is "
                        "name -> label -> description -> color"
                    )

    if seen == 0:
        return False, "No dropdown choices found to inspect"
    return True, f"All {seen} dropdown choice(s) are in canonical key order"



# ---------------------------------------------------------------------------
# Generic inheritance semantics
#
# All three verified against Infrahub's in-memory schema validator: order_by
# on a generic resolves only against that generic's own declarations; an
# inherited Dropdown override must restate kind + the full choice list, and a
# mismatched list loads silently; an inherited relationship's peer is fixed.
# ---------------------------------------------------------------------------


# A trailing `__asc` / `__desc` is a direction suffix, not part of the path.
# It is legal on every order_by form, node metadata included.
_ORDER_BY_DIRECTIONS = {"asc", "desc"}


def _strip_order_direction(entry: str) -> str:
    """Drop a trailing ``__asc`` / ``__desc`` direction suffix from an entry."""
    head, sep, tail = entry.rpartition("__")
    if sep and head and tail in _ORDER_BY_DIRECTIONS:
        return head
    return entry


def _entities(schema: dict) -> list[tuple[str, dict]]:
    """Yield ``(section, entity)`` for every node and generic in the schema."""
    out: list[tuple[str, dict]] = []
    for section in ("generics", "nodes"):
        for entity in schema.get(section) or []:
            if isinstance(entity, dict):
                out.append((section, entity))
    return out


def _generic_map(schema: dict) -> dict[str, dict]:
    """Return generics keyed by full kind."""
    return {
        f"{g.get('namespace', '')}{g.get('name', '')}": g
        for g in (schema.get("generics") or [])
        if isinstance(g, dict)
    }


def _generics_by_kind(schema: dict) -> dict[str, dict]:
    return {
        f"{g.get('namespace', '')}{g.get('name', '')}": g
        for g in (schema.get("generics") or [])
        if isinstance(g, dict)
    }


def _all_parents_in_file(schema: dict, entity: dict) -> bool:
    """True when every generic the entity inherits is declared in this file."""
    declared = _generics_by_kind(schema)
    return all(k in declared for k in (entity.get("inherit_from") or []))


def _inherited_member_names(schema: dict, entity: dict) -> set[str]:
    """Attribute and relationship names the entity gets from in-file generics."""
    generics = _generics_by_kind(schema)
    names: set[str] = set()
    for parent_kind in entity.get("inherit_from") or []:
        parent = generics.get(parent_kind)
        if not parent:
            continue
        for group in ("attributes", "relationships"):
            names |= {
                member["name"]
                for member in (parent.get(group) or [])
                if isinstance(member, dict) and member.get("name")
            }
    return names


def check_order_by_resolves_locally(schema: dict, **_: Any) -> tuple[bool, str]:
    """Every order_by entry must resolve against the schema that declares it.

    A generic is the source of inheritance, so it has no inherited fields to
    resolve against. Naming an attribute only the implementers declare is
    rejected at load with "attribute '<name>' not defined on this schema".
    """
    problems: list[str] = []
    seen = 0
    for section, entity in _entities(schema):
        entries = entity.get("order_by") or []
        if not entries:
            continue
        seen += 1
        own_attrs = {
            a["name"] for a in (entity.get("attributes") or [])
            if isinstance(a, dict) and a.get("name")
        }
        own_rels = {
            r["name"] for r in (entity.get("relationships") or [])
            if isinstance(r, dict) and r.get("name")
        }
        targets: dict[str, str] = {}
        for entry in entries:
            if not isinstance(entry, str):
                continue
            # "Each target at most once, even with opposite directions" is a
            # load-time rejection, so the duplicate has to fail here too.
            target = _strip_order_direction(entry)
            if target in targets:
                problems.append(
                    f"{entity.get('name')}.order_by names {target!r} twice "
                    f"({targets[target]!r} and {entry!r}); each target may "
                    "appear at most once, even with opposite directions"
                )
            targets[target] = entry
            if entry.startswith("node_metadata__"):
                field = _strip_order_direction(entry).split("__", 1)[1]
                if field not in {"created_at", "updated_at"}:
                    problems.append(
                        f"{entity.get('name')}.order_by {entry!r}: unknown metadata field"
                    )
                continue
            head = entry.split("__")[0]
            if head in own_attrs or head in own_rels:
                continue
            if section == "generics":
                # A generic is the source of inheritance, so it has nothing
                # to inherit the field from.
                problems.append(
                    f"{entity.get('name')}.order_by {entry!r}: "
                    f"{head!r} is not declared on this generic"
                )
                continue
            # On a node the field may be inherited, so resolve the parents
            # declared in this file before calling it undeclared. Only a
            # field that exists nowhere is a defect.
            if head in _inherited_member_names(schema, entity):
                continue
            if entity.get("inherit_from") and not _all_parents_in_file(schema, entity):
                continue  # inherited from a generic declared elsewhere
            problems.append(
                f"{entity.get('name')}.order_by {entry!r}: "
                f"{head!r} is declared neither here nor on any generic it inherits"
            )
    if problems:
        return False, "; ".join(problems)
    if seen == 0:
        return False, "no order_by declared anywhere"
    return True, "order_by entries resolve against their declaring schema"


def check_dropdown_override_complete(schema: dict, **_: Any) -> tuple[bool, str]:
    """A Dropdown override must restate `kind` and the generic's full choice list.

    Omitting choices is rejected at load; a shorter or longer list loads
    silently and fails later at object-write time, so an exact match is the
    only safe shape.
    """
    generic_dropdowns: dict[str, dict[str, list]] = {}
    for kind, generic in _generic_map(schema).items():
        for attr in generic.get("attributes") or []:
            if isinstance(attr, dict) and attr.get("kind") == "Dropdown":
                generic_dropdowns.setdefault(kind, {})[attr["name"]] = [
                    c.get("name") for c in (attr.get("choices") or [])
                    if isinstance(c, dict)
                ]

    if not generic_dropdowns:
        return False, "no Dropdown declared on any generic"

    problems: list[str] = []
    overrides = 0
    for node in schema.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        inherited: dict[str, list] = {}
        for parent_kind in node.get("inherit_from") or []:
            inherited.update(generic_dropdowns.get(parent_kind, {}))
        for attr in node.get("attributes") or []:
            if not isinstance(attr, dict) or attr.get("name") not in inherited:
                continue
            overrides += 1
            name = attr["name"]
            expected = inherited[name]
            if attr.get("kind") != "Dropdown":
                problems.append(
                    f"{node.get('name')}.{name} override kind="
                    f"{attr.get('kind')!r}, must restate Dropdown"
                )
                continue
            actual = [
                c.get("name") for c in (attr.get("choices") or [])
                if isinstance(c, dict)
            ]
            if not actual:
                problems.append(
                    f"{node.get('name')}.{name} override omits choices "
                    "(rejected at load)"
                )
            elif sorted(actual) != sorted(expected):
                problems.append(
                    f"{node.get('name')}.{name} choices {actual} != generic's "
                    f"{expected} (loads silently, fails at write time)"
                )
    if problems:
        return False, "; ".join(problems)
    if overrides == 0:
        return False, "no inherited Dropdown was overridden"
    return True, f"{overrides} Dropdown override(s) restate kind and the full choice list"


def check_inherited_peer_unchanged(schema: dict, **_: Any) -> tuple[bool, str]:
    """No kind may redeclare an inherited relationship with a different peer.

    Rejected at `infrahubctl schema check` from either side. Hierarchy
    relationships are exempt, so they are skipped here too.
    """
    generic_rels: dict[str, dict[str, dict]] = {
        kind: {
            r["name"]: r for r in (generic.get("relationships") or [])
            if isinstance(r, dict) and r.get("name")
        }
        for kind, generic in _generic_map(schema).items()
    }

    problems: list[str] = []
    inheritors = 0
    for node in schema.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        inherited: dict[str, dict] = {}
        for parent_kind in node.get("inherit_from") or []:
            inherited.update(generic_rels.get(parent_kind, {}))
        if inherited:
            inheritors += 1
        for rel in node.get("relationships") or []:
            if not isinstance(rel, dict):
                continue
            parent_rel = inherited.get(rel.get("name"))
            if parent_rel is None:
                continue
            if "Hierarchy" in (rel.get("kind", ""), parent_rel.get("kind", "")):
                continue  # exempt
            if rel.get("peer") != parent_rel.get("peer"):
                problems.append(
                    f"{node.get('name')}.{rel['name']} peer={rel.get('peer')!r} "
                    f"but inherited peer is {parent_rel.get('peer')!r}"
                )
    if problems:
        return False, "inherited peer narrowed: " + "; ".join(problems)
    # Floor guard: a schema with no inherited relationship at all satisfies
    # "nothing is narrowed" without exercising the rule. Declaring the
    # relationship on the concrete kinds instead of the generic sidesteps the
    # constraint the task is about, so that shape must not score.
    if inheritors == 0:
        return False, "no node inherits a relationship, so nothing exercises the rule"
    return True, "no inherited relationship peer is narrowed"


# The pairing requirement cannot be expressed in the schema, so the only place
# the answer can carry it is prose. Accept any wording that (a) says the
# schema cannot express it and (b) names the place it has to live instead.
_PAIRING_NOT_EXPRESSIBLE_PATTERNS = [
    re.compile(r"\b(?:not|cannot|can't|isn't|is not|un)\s*\w*\s*express\w*", re.IGNORECASE),
    re.compile(r"\bschema\s+cannot\b", re.IGNORECASE),
    re.compile(r"\b(?:same|identical|fixed|frozen)\s+peer\b", re.IGNORECASE),
    re.compile(r"\bpeer\b[^.\n]{0,60}\b(?:cannot|can't|may not)\b[^.\n]{0,30}\b(?:narrow|change|override)", re.IGNORECASE),
    # The substance is "the schema will not carry this rule", however it is
    # worded. Requiring the token "express" graded vocabulary: "Infrahub
    # rejects a narrowed peer on an inherited relationship, so the rule has
    # to live in a check" was scored as not stating the limit.
    re.compile(
        r"\b(?:reject|refus|forbid|disallow|prevent|block)\w*\b[^.\n]{0,80}"
        r"\b(?:narrow\w*|override|overriding|changing|different)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:narrow\w*|override|overrid\w+)\b[^.\n]{0,60}"
        r"\b(?:inherited|generic)\b[^.\n]{0,60}"
        r"\b(?:reject|refus|not allowed|not permitted|fails?|error)\w*",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bhas to live\b[^.\n]{0,60}\b(?:in|as)\s+a\s+(?:python\s+)?check",
        re.IGNORECASE,
    ),
]

# The enforcement home has to be a check or the proposed-change pipeline.
# A bare "check" matches an `infrahubctl schema check` comment, so the word
# needs a qualifier that makes it the artifact rather than the verb.
_PAIRING_ENFORCEMENT_HOME_PATTERNS = [
    re.compile(r"\bcheck[_-]?definitions?\b", re.IGNORECASE),
    re.compile(r"\b(?:python|custom|a|the)\s+check\b(?!\s*(?:that\s+)?the\s+schema)", re.IGNORECASE),
    re.compile(r"\bchecks?\b[^.\n]{0,40}\bproposed[-\s]?change\b", re.IGNORECASE),
    re.compile(r"\bproposed[-\s]?change\b", re.IGNORECASE),
    re.compile(r"\bInfrahubCheck\b"),
]


def check_pairing_note_present(schema: dict, *, raw_text: str = "", **_: Any) -> tuple[bool, str]:
    """The answer must say the kind-to-kind pairing is not expressible in schema.

    Naming a Python check (or the proposed-change pipeline) as the place the
    rule has to live instead is part of the requirement: "you cannot do it"
    without "here is where it goes" leaves the user stuck.
    """
    said_inexpressible = next(
        (p for p in _PAIRING_NOT_EXPRESSIBLE_PATTERNS if p.search(raw_text)), None
    )
    if said_inexpressible is None:
        return False, "does not state that the kind-to-kind pairing is inexpressible in the schema"
    named_home = next(
        (p for p in _PAIRING_ENFORCEMENT_HOME_PATTERNS if p.search(raw_text)), None
    )
    if named_home is None:
        return False, "states the limit but never names a check as where the pairing must live"
    return True, f"pairing note present (matched {said_inexpressible.pattern!r} and {named_home.pattern!r})"



# ---------------------------------------------------------------------------
# Uniqueness constraint format and scope
#
# Verified against Infrahub 1.10.8+19, the 1.11.0 development line, via the
# in-memory schema validator: a relationship is usable in a constraint only
# when it is cardinality one, mandatory, and referenced bare. Each violation
# has its own load-time message, so all of these are hard failures rather
# than style points.
# ---------------------------------------------------------------------------

def _constraint_fields(entity: dict) -> list[str]:
    """Flatten every field path named in an entity's uniqueness_constraints."""
    fields: list[str] = []
    for group in entity.get("uniqueness_constraints") or []:
        if isinstance(group, list):
            fields.extend(f for f in group if isinstance(f, str))
    return fields


def _resolved_attributes(schema: dict, entity: dict) -> dict[str, dict]:
    """Attribute definitions by name, including those inherited in-file.

    The walk is one level deep, which is complete only because Infrahub's
    schema model has no generic-inherits-generic: ``inherit_from`` names
    generics, and generics have no ``inherit_from`` of their own. If that
    ever changes upstream, this needs to recurse.
    """
    generics_by_kind = {
        f"{g.get('namespace', '')}{g.get('name', '')}": g
        for g in (schema.get("generics") or [])
        if isinstance(g, dict)
    }
    out: dict[str, dict] = {}
    for parent_kind in entity.get("inherit_from") or []:
        parent = generics_by_kind.get(parent_kind)
        if parent:
            for attr in parent.get("attributes") or []:
                if isinstance(attr, dict) and attr.get("name"):
                    out[attr["name"]] = attr
    for attr in entity.get("attributes") or []:
        if isinstance(attr, dict) and attr.get("name"):
            out[attr["name"]] = attr
    return out


def _resolved_members(schema: dict, entity: dict) -> tuple[set[str], dict[str, dict]]:
    """Return ``(attribute_names, relationships_by_name)`` including inherited.

    A constraint on a concrete kind routinely names a field the kind gets
    from its generic, so a per-entity view alone sees neither the attribute
    nor the relationship and silently checks nothing. Inherited members are
    merged in from every generic listed in ``inherit_from``, with the kind's
    own declarations winning.

    One level is enough only because generics do not nest in Infrahub's
    schema model — a generic carries no ``inherit_from`` — so there is no
    grandparent to reach. If that ever changes upstream, this needs to
    recurse.
    """
    generics_by_kind: dict[str, dict] = {}
    for generic in schema.get("generics") or []:
        if not isinstance(generic, dict):
            continue
        namespace = generic.get("namespace", "")
        name = generic.get("name", "")
        generics_by_kind[f"{namespace}{name}"] = generic

    attrs: set[str] = set()
    rels: dict[str, dict] = {}

    for parent_kind in entity.get("inherit_from") or []:
        parent = generics_by_kind.get(parent_kind)
        if not parent:
            continue
        attrs |= {
            a["name"] for a in (parent.get("attributes") or [])
            if isinstance(a, dict) and a.get("name")
        }
        for r in parent.get("relationships") or []:
            if isinstance(r, dict) and r.get("name"):
                rels[r["name"]] = r

    attrs |= {
        a["name"] for a in (entity.get("attributes") or [])
        if isinstance(a, dict) and a.get("name")
    }
    for r in entity.get("relationships") or []:
        if isinstance(r, dict) and r.get("name"):
            rels[r["name"]] = r

    return attrs, rels


def check_uniqueness_attr_value_suffix(schema: dict, **_: Any) -> tuple[bool, str]:
    """Attribute paths in a constraint must end in ``__value``.

    A bare attribute name is rejected at load with "invalid attribute, it
    must end with one of the following properties: value".

    Heads that resolve to neither an attribute nor a relationship are
    skipped, not failed: a schema file may legitimately constrain a field
    it inherits from a generic defined in another file, and this grader
    only ever sees one file.
    """
    problems: list[str] = []
    skipped: list[str] = []
    for _section, entity in _entities(schema):
        attr_names, rels = _resolved_members(schema, entity)
        for field in _constraint_fields(entity):
            head = field.split("__")[0]
            if head in attr_names and not field.endswith("__value"):
                problems.append(f"{entity.get('name')}.{field} (attribute needs __value)")
            elif head in rels and "__" in field:
                problems.append(
                    f"{entity.get('name')}.{field} (relationship must be bare)"
                )
            elif head not in attr_names and head not in rels:
                skipped.append(f"{entity.get('name')}.{field}")
    if problems:
        return False, "malformed constraint field(s): " + "; ".join(problems)
    if skipped:
        return True, (
            "constraint fields use __value for attributes and bare "
            f"relationships; unresolved in this file (skipped): {skipped}"
        )
    return True, "constraint fields use __value for attributes and bare relationships"


def _compiled_hfid_group(hfid: list, rels: dict[str, dict]) -> list[str]:
    """The uniqueness-constraint group a ``human_friendly_id`` compiles into.

    The declared form and the compiled form are not the same text. An HFID
    names a relationship by a peer-attribute path — ``rack__name__value``,
    the only shape ``validate_human_friendly_id`` accepts for a
    relationship — and that collapses to the bare relationship ``rack`` in
    the constraint it becomes. Matching the declared text against
    relationship names therefore finds nothing, and a constraint moved
    down as an HFID reads as no constraint at all.
    """
    group: list[str] = []
    for field in hfid:
        if not isinstance(field, str):
            continue
        head = field.split("__")[0]
        group.append(head if head in rels else field)
    return group


def _ancestor_kinds(schema: dict, entity: dict) -> set[str]:
    """Every kind ``entity`` inherits from, following chains within the file."""
    generics_by_kind = {
        f"{g.get('namespace', '')}{g.get('name', '')}": g
        for g in (schema.get("generics") or [])
        if isinstance(g, dict)
    }
    seen: set[str] = set()
    queue = list(entity.get("inherit_from") or [])
    while queue:
        kind = str(queue.pop())
        if kind in seen:
            continue
        seen.add(kind)
        parent = generics_by_kind.get(kind)
        if parent:
            queue.extend(parent.get("inherit_from") or [])
    return seen


def _is_ip_namespace_carveout(schema: dict, entity: dict, field: str) -> bool:
    """True for the one optional relationship Infrahub exempts.

    ``ip_namespace`` on a kind descended from ``BuiltinIPAddress`` or
    ``BuiltinIPPrefix`` may be optional and still appear in a constraint.
    Every other optional relationship is a load-time rejection.

    The ancestry is resolved through the file's own generics, because a
    node reaching ``BuiltinIPPrefix`` through a local generic is exempt at
    load exactly as a direct implementer is.
    """
    if field != "ip_namespace":
        return False
    inherits = " ".join(_ancestor_kinds(schema, entity))
    return "IPAddress" in inherits or "IPPrefix" in inherits


def check_uniqueness_rel_mandatory(schema: dict, **_: Any) -> tuple[bool, str]:
    """A relationship used in a constraint must be cardinality one and mandatory.

    Both are load-time rejections. The mandatory one is the expensive
    mistake, because a constraint designed against an optional relationship
    looks reasonable and only fails after the surrounding model is written.

    A ``human_friendly_id`` compiles into a uniqueness constraint, so the
    relationship its path traverses carries the same two requirements and
    is checked here too.
    """
    problems: list[str] = []
    found_any = False
    for _section, entity in _entities(schema):
        _attrs, rels = _resolved_members(schema, entity)

        # Relationship name -> the text that reached it. Both keys that
        # compile into a constraint are walked: reading only
        # uniqueness_constraints passes a schema whose constraint was
        # declared as a human_friendly_id over an optional or
        # cardinality-many relationship, which the load rejects
        # (`REL_ONE_MANDATORY_ATTR` is the only relationship path type an
        # HFID accepts).
        reached: dict[str, str] = {}
        for field in _constraint_fields(entity):
            reached.setdefault(field, field)
        hfid = entity.get("human_friendly_id")
        if isinstance(hfid, list):
            for path in hfid:
                if isinstance(path, str) and "__" in path:
                    reached.setdefault(path.split("__")[0], path)

        # An HFID must reach a relationship through a peer-attribute path;
        # the bare name is rejected with "Must use attributes of related
        # node." The inverse shape — a peer-attribute path inside
        # uniqueness_constraints — is owned by
        # `uniqueness-attr-value-suffix`.
        if isinstance(hfid, list):
            for path in hfid:
                if isinstance(path, str) and "__" not in path and path in rels:
                    problems.append(
                        f"{entity.get('name')}.human_friendly_id names the bare "
                        f"relationship {path!r}; an HFID needs a peer-attribute "
                        f"path such as {path}__<attr>__value"
                    )

        for field, label in reached.items():
            rel = rels.get(field)
            if rel is None:
                continue  # an attribute path, or inherited from another file
            found_any = True
            if rel.get("cardinality") != "one":
                problems.append(
                    f"{entity.get('name')}.{label} cardinality="
                    f"{rel.get('cardinality')!r}, must be one"
                )
            if rel.get("optional") is not False and not _is_ip_namespace_carveout(
                schema, entity, field
            ):
                problems.append(
                    f"{entity.get('name')}.{label} optional="
                    f"{rel.get('optional')!r}, must be false"
                )
    if problems:
        return False, "; ".join(problems)
    if not found_any:
        return False, (
            "no relationship is reached by uniqueness_constraints or "
            "human_friendly_id, so nothing scopes the uniqueness"
        )
    return True, "constrained relationships are cardinality one and mandatory"


def check_uniqueness_constraint_scopes_by_relationship(
    schema: dict, **_: Any
) -> tuple[bool, str]:
    """Every implementer scopes the *requested* attribute within its parent.

    ``uniqueness_constraints: [["serial__value"]]`` is a valid constraint
    and expresses estate-wide uniqueness of one attribute, which is a
    different rule from the one the author was asked for. Without this,
    every other check in the task passes on it: the relationship checks
    only inspect relationships that already appear in a constraint, so
    leaving the parent out and leaving it optional is unpunished.

    Asking only that *some* constraint pair *any* relationship with *any*
    attribute is not enough, because that is satisfied by a pair the task
    never asked for: ``[["rack", "serial__value"]]`` on both kinds scores
    while neither enforces name-within-rack. So the requirement is
    per-implementer and names the attribute: every concrete kind that
    inherits a generic declared in this file must carry a constraint
    pairing a relationship with the endpoint ``name``. Additional
    constraints alongside it are fine, and a node that implements nothing
    — the standalone rack, whose own ``[["name__value"]]`` is correct and
    has no relationship to pair — is not asked for one.

    ``name`` is accepted with or without the ``__value`` suffix:
    ``uniqueness-attr-value-suffix`` owns the suffix, and one mistake
    should cost one check.
    """
    scoped_attr_names = {"name", "name__value"}

    generics_by_kind = {
        _full_kind(entity)
        for section, entity in _entities(schema)
        if section == "generics"
    }
    implementers = [
        entity
        for section, entity in _entities(schema)
        if section == "nodes"
        and any(p in generics_by_kind for p in (entity.get("inherit_from") or []))
    ]
    if not implementers:
        return False, "no node in this file inherits from a generic declared here"

    problems: list[str] = []
    scoped: list[str] = []
    for entity in implementers:
        _attrs, rels = _resolved_members(schema, entity)
        constraints = [
            group
            for group in (entity.get("uniqueness_constraints") or [])
            if isinstance(group, list)
        ]
        # A human_friendly_id compiles into a uniqueness constraint, so it
        # expresses the same scoping and has to be read as one — in the
        # compiled form, not the declared text.
        hfid = entity.get("human_friendly_id")
        if isinstance(hfid, list):
            constraints.append(_compiled_hfid_group(hfid, rels))
        kind = _full_kind(entity)
        match = next(
            (
                group
                for group in constraints
                if any(f in rels for f in group)
                and any(f in scoped_attr_names for f in group)
            ),
            None,
        )
        if match is not None:
            scoped.append(f"{kind} {match}")
        elif not constraints:
            problems.append(f"{kind} declares no constraint at all")
        else:
            problems.append(
                f"{kind} {constraints} pairs no relationship with the "
                "endpoint name"
            )
    if problems:
        return False, (
            "implementer(s) do not scope the name within a parent: "
            + "; ".join(problems)
        )
    return True, f"every implementer scopes the name within a relationship: {scoped}"


def check_uniqueness_no_optional_attr(schema: dict, **_: Any) -> tuple[bool, str]:
    """An optional attribute inside a constraint collides on null.

    An unset attribute is compared as the literal sentinel ``"NULL"``
    rather than skipped, so a constraint spanning an optional attribute
    permits at most one row with that attribute unset. That is rarely the
    intent, and nothing rejects it at load, so the model has to get it
    right rather than be told.
    """
    problems: list[str] = []
    for _section, entity in _entities(schema):
        _attrs, rels = _resolved_members(schema, entity)
        attrs_by_name = _resolved_attributes(schema, entity)
        for field in _constraint_fields(entity):
            if field in rels:
                continue
            attr = attrs_by_name.get(field.removesuffix("__value"))
            if attr is None:
                continue  # inherited from another file
            if attr.get("optional") is True:
                problems.append(
                    f"{entity.get('name')}.{field} is optional; unset values "
                    'compare as the literal "NULL" and collide'
                )
    if problems:
        return False, "; ".join(problems)
    return True, "no constrained attribute is optional"


def _declared_uniqueness(entity: dict) -> list[str]:
    """Every key on an entity that produces a uniqueness constraint.

    ``uniqueness_constraints`` is the obvious one. ``human_friendly_id``
    and an attribute with ``unique: true`` are compiled into
    ``uniqueness_constraints`` on the declaring entity at schema load, so
    they carry exactly the same scope as the explicit key.

    This applies to a node and a generic alike. Reading only the explicit
    key on the node side would fail the schema
    rules/uniqueness-constraints.md tells the author to write, which is to
    move "the human_friendly_id and any unique: true" down with the
    constraint: two schemas that load to the same constraints would score
    0 and 1.
    """
    reasons: list[str] = []
    if entity.get("uniqueness_constraints"):
        reasons.append("uniqueness_constraints")
    if entity.get("human_friendly_id"):
        reasons.append("human_friendly_id")
    unique_attrs = [
        a.get("name")
        for a in (entity.get("attributes") or [])
        if isinstance(a, dict) and a.get("unique") is True
    ]
    if unique_attrs:
        reasons.append(f"unique: true on {unique_attrs}")
    return reasons


def check_uniqueness_not_on_generic(schema: dict, **_: Any) -> tuple[bool, str]:
    """Every implementer declares its own constraint; the generic declares none.

    For a split where the new kinds are allowed to reuse each other's
    values, the constraint has to sit on the concrete kinds. On the generic
    it spans every implementer, and a concrete kind cannot narrow it back.

    Only generics that are actually inherited within this file are
    inspected, because estate-wide uniqueness on a standalone generic is a
    legitimate choice. For each such generic, every kind that inherits it
    must declare its own ``uniqueness_constraints``. One implementer
    constrained and its sibling left open is the wrong answer, not a
    partial one.
    """
    generics_by_kind = {
        _full_kind(entity): entity
        for section, entity in _entities(schema)
        if section == "generics"
    }
    nodes = [entity for section, entity in _entities(schema) if section == "nodes"]

    implementers: dict[str, list[dict]] = {}
    for node in nodes:
        for parent_kind in node.get("inherit_from") or []:
            if parent_kind in generics_by_kind:
                implementers.setdefault(parent_kind, []).append(node)

    if not implementers:
        return False, "no node in this file inherits from a generic declared here"

    offenders: list[str] = []
    for parent_kind in implementers:
        reasons = _declared_uniqueness(generics_by_kind[parent_kind])
        if reasons:
            offenders.append(f"{parent_kind} ({', '.join(reasons)})")
    if offenders:
        return False, (
            f"generic(s) carry estate-wide uniqueness: {'; '.join(offenders)}. "
            "Each of these is enforced across every implementer; "
            "human_friendly_id and unique: true compile into "
            "uniqueness_constraints on the layer that declares them"
        )

    missing: list[str] = []
    constrained: list[str] = []
    for parent_kind, kids in implementers.items():
        for node in kids:
            label = f"{_full_kind(node)} (inherits {parent_kind})"
            declared = _declared_uniqueness(node)
            if declared:
                constrained.append(f"{_full_kind(node)} ({', '.join(declared)})")
            else:
                missing.append(label)
    if missing:
        return False, (
            "implementer(s) declare no uniqueness of their own: "
            f"{'; '.join(missing)}. Moving the constraint down means every "
            "implementer gets one, as uniqueness_constraints, a "
            "human_friendly_id, or an attribute with unique: true"
        )
    return True, f"constraint scoped to each concrete kind: {sorted(set(constrained))}"


_BUILTIN_KINDS = frozenset(
    {"BuiltinIPAddress", "BuiltinIPNamespace", "BuiltinIPPrefix", "BuiltinTag"}
)

_PLATFORM_KINDS = _BUILTIN_KINDS | frozenset(
    {
        # Ipam
        "IpamNamespace",
        # Internal
        "InternalAccountToken", "InternalExternalIdentity", "InternalIPPrefixAvailable",
        "InternalIPRangeAvailable", "InternalRefreshToken",
        # Lineage
        "LineageOwner", "LineageSource",
        # Core
        "CoreAccount", "CoreAccountGroup", "CoreAccountRole", "CoreArtifact",
        "CoreArtifactCheck", "CoreArtifactDefinition", "CoreArtifactTarget",
        "CoreArtifactThread", "CoreArtifactValidator", "CoreBasePermission",
        "CoreChangeComment", "CoreChangeThread", "CoreCheck", "CoreCheckDefinition",
        "CoreComment", "CoreCredential", "CoreCustomWebhook", "CoreDataCheck",
        "CoreDataValidator", "CoreEnvKeyValue", "CoreFileCheck", "CoreFileObject",
        "CoreFileThread", "CoreGeneratorAwareGroup", "CoreGeneratorCheck",
        "CoreGeneratorDefinition", "CoreGeneratorGroup", "CoreGeneratorInstance",
        "CoreGeneratorValidator", "CoreGenericAccount", "CoreGenericRepository",
        "CoreGlobalPermission", "CoreGraphQLQuery", "CoreGraphQLQueryGroup", "CoreGroup",
        "CoreIPAddressPool", "CoreIPPool", "CoreIPPrefixPool", "CoreKeyValue", "CoreMenu",
        "CoreMenuItem", "CoreNode", "CoreNumberPool", "CoreObjectComponentTemplate",
        "CoreObjectPermission", "CoreObjectTemplate", "CoreObjectThread",
        "CorePasswordCredential", "CoreProfile", "CoreProposedChange",
        "CoreReadOnlyRepository", "CoreRepository", "CoreRepositoryGroup",
        "CoreRepositoryValidator", "CoreResourcePool", "CoreSchemaCheck",
        "CoreSchemaValidator", "CoreStandardCheck", "CoreStandardGroup",
        "CoreStandardWebhook", "CoreStaticKeyValue", "CoreTaskTarget", "CoreThread",
        "CoreThreadComment", "CoreTransformJinja2", "CoreTransformPython",
        "CoreTransformation", "CoreUserValidator", "CoreValidator", "CoreWebhook",
        "CoreWeightedPoolResource",
    }
)

# Namespaces the platform reserves. A kind in one of these that is not in
# _PLATFORM_KINDS is invented, not core.
_PLATFORM_NAMESPACES = ("Builtin", "Core", "Internal", "Ipam", "Lineage")

# Profile<Kind> and Template<Kind> are generated by the platform from a
# concrete kind, so they are real exactly when that kind is.
_DERIVED_PREFIXES = ("Profile", "Template")

# A version pin, a commit pin, or -- for the documented default
# invocation, which fetches "latest published" -- the word "latest" next to
# a date, which is what a reader actually needs in order to tell later
# whether the local copy has drifted.
_PROVENANCE_VERSION_RE = re.compile(
    r"(?:-v|--version)\s+v?\d+\.\d+"
    r"|version[\s:=]+v?\d+\.\d+"
    r"|\b(?:commit|sha|rev)[\s:=]+[0-9a-f]{7,40}\b"
    r"|\blatest\b[^\n]{0,40}\d{4}-\d{2}-\d{2}"
    r"|\d{4}-\d{2}-\d{2}[^\n]{0,40}\blatest\b",
    re.IGNORECASE,
)


def _defined_kinds(schema: dict) -> set[str]:
    return {
        f"{e.get('namespace', '')}{e.get('name', '')}" for _section, e in _entities(schema)
    }


def _referenced_external_kinds(schema: dict) -> set[str]:
    """Kinds referenced but not defined in this schema file."""
    defined = _defined_kinds(schema)
    referenced: set[str] = set()
    for _section, entity in _entities(schema):
        referenced.update(entity.get("inherit_from") or [])
        for field in ("parent", "children", "menu_placement"):
            value = entity.get(field)
            if isinstance(value, str) and value:
                referenced.add(value)
        for rel in entity.get("relationships") or []:
            if isinstance(rel, dict) and rel.get("peer"):
                referenced.add(rel["peer"])
    return {k for k in referenced if k and k not in defined}


def _comment_runs(raw_text: str) -> list[str]:
    """Maximal runs of consecutive comment lines, each joined into one string.

    A `#`-only line ends a run. Without that, a file header separated into
    paragraphs by bare `#` lines is one block, and per-block provenance
    scoping is per-file scoping again: one `marketplace get` line vouches
    for every kind named anywhere in the header.
    """
    runs: list[str] = []
    current: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and stripped.lstrip("#").strip():
            current.append(line)
        elif current:
            runs.append("\n".join(current))
            current = []
    if current:
        runs.append("\n".join(current))
    return runs


def _provenance_blocks(raw_text: str) -> list[str]:
    """Comment runs that carry an `infrahubctl marketplace get` line.

    Provenance is read per block rather than per file so a single command
    comment cannot vouch for unrelated kinds elsewhere in the file, and so the
    schema's own `version:` key cannot pass as a marketplace version.
    """
    return [run for run in _comment_runs(raw_text) if "marketplace get" in run]


def check_external_kinds_are_core_or_sourced(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """Every kind referenced but not defined must be core, or carry provenance.

    A `Builtin*` or `Core*` spelling that is not a kind the platform ships is
    the specific trap: it reads as a platform guarantee and is not one.
    Marketplace-sourced kinds are fine, but the provenance comment has to name
    the kind it vouches for, so a clean deploy loads it first.
    """
    external = _referenced_external_kinds(schema)
    if not external:
        return True, "no external kinds referenced"

    defined = _defined_kinds(schema)
    blocks = _provenance_blocks(raw_text)

    problems: list[str] = []
    for kind in sorted(external):
        if kind in _PLATFORM_KINDS:
            continue
        if kind.startswith(_PLATFORM_NAMESPACES):
            problems.append(
                f"{kind} is spelled like a platform kind, but Infrahub ships no "
                f"such kind (the Builtin namespace is exactly {sorted(_BUILTIN_KINDS)})"
            )
            continue
        derived_base = next(
            (kind[len(p):] for p in _DERIVED_PREFIXES if kind.startswith(p) and kind != p),
            None,
        )
        if derived_base and (derived_base in defined or derived_base in _PLATFORM_KINDS):
            continue
        if not any(re.search(rf"\b{re.escape(kind)}\b", block) for block in blocks):
            problems.append(
                f"{kind} is not a platform kind and no `infrahubctl marketplace get` "
                "provenance comment names it"
            )
    if problems:
        return False, "; ".join(problems)
    return True, f"external kinds accounted for: {sorted(external)}"


def check_records_marketplace_provenance(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """A reused or vendored shape must record identifier and version.

    Without both, nobody can tell later whether the local copy has drifted
    from upstream or was changed on purpose. The version has to sit in the
    provenance comment itself, so the file's own `version:` key does not
    stand in for a marketplace version.
    """
    blocks = _provenance_blocks(raw_text)
    if not blocks:
        return False, "no `infrahubctl marketplace get` provenance comment recorded"
    if not any(re.search(r"marketplace get\s+\S+/\S+", block) for block in blocks):
        return False, "provenance records no `<namespace>/<name>` marketplace identifier"
    if not any(_PROVENANCE_VERSION_RE.search(block) for block in blocks):
        return False, (
            "provenance names no version; record `-v <version>`, a commit pin, "
            "or -- if you took the default `marketplace get <ns>/<name>`, which "
            "fetches the latest published version -- `latest at <YYYY-MM-DD>` "
            "in the same comment"
        )
    return True, "provenance records the marketplace identifier and a version"


# Namespaces Infrahub reserves for its own kinds. Copied from
# `RESTRICTED_NAMESPACES` in opsmill/infrahub
# `backend/infrahub/core/constants/__init__.py` (infrahub-v1.12.4; unchanged at
# infrahub-v1.12.6). From 1.12.4 a schema load rejects an `extensions.nodes`
# entry whose kind is in one of them. The upstream source is outside the
# sandbox, so tests/graders/test_schema_lib.py pins this copy to the list the
# rule `extension-cross-file.md` names.
RESTRICTED_NAMESPACES = (
    "Account",
    "Branch",
    "Builtin",
    "Core",
    "Deprecated",
    "Diff",
    "Infrahub",
    "Internal",
    "Lineage",
    "Schema",
    "Profile",
    "Template",
)

# Infrahub's `parse_node_kind`: the namespace is the first capitalized word.
_NODE_KIND_RE = re.compile(r"^([A-Z][a-z0-9]+)([A-Z][a-zA-Z0-9]+)$")


def _kind_namespace(kind: Any) -> str | None:
    """Return the namespace of a kind as Infrahub parses it, or None if it does not parse."""
    if not isinstance(kind, str):
        return None
    match = _NODE_KIND_RE.match(kind)
    return match.group(1) if match else None


def check_builtin_link_on_own_node(
    schema: dict, *, required_peer: str | None = None, **_: Any
) -> tuple[bool, str]:
    """A link to a built-in kind is declared on the user's own node, never by extending the built-in kind.

    Infrahub 1.12.4 and later reject an `extensions.nodes` entry whose kind is
    in a restricted namespace ("Restricted namespace '<ns>' used on extension
    of '<kind>'"). The relationship belongs on a node in the user's own
    namespace, with the built-in kind as its peer.

    Three assertions on the parsed schema:

    1. No `extensions.nodes[].kind` parses to a restricted namespace. A kind
       that does not parse as Namespace+Name fails too (fail closed), since
       the check cannot tell what it targets.
    2. At least one relationship whose peer is in a restricted namespace is
       held by a node or generic in a non-restricted namespace, or by an
       extension of a non-restricted kind. When required_peer is set, the
       relationship must point at that exact kind.

    3. No node or generic declares a restricted namespace.

    Known gap: a peer named by a short kind (`Tag`) is not resolved.
    """
    if not schema:
        return False, "No schema content to inspect"

    malformed_extensions: list[str] = []
    restricted_extensions: list[str] = []
    restricted_definitions: list[str] = []
    holders: list[tuple[str, dict]] = []
    for node in _all_nodes(schema) + _all_generics(schema):
        if not isinstance(node, dict):
            continue
        if node.get("namespace") in RESTRICTED_NAMESPACES:
            restricted_definitions.append(_full_kind(node))
        else:
            holders.append((_full_kind(node), node))
    for ext in _all_extension_nodes(schema):
        if not isinstance(ext, dict):
            malformed_extensions.append(f"{ext!r} (expected a mapping)")
            continue
        kind = ext.get("kind")
        namespace = _kind_namespace(kind)
        if namespace is None:
            malformed_extensions.append(f"{kind!r} (not a Namespace+Name kind)")
        elif namespace in RESTRICTED_NAMESPACES:
            restricted_extensions.append(f"{kind} (namespace '{namespace}')")
        else:
            holders.append((str(kind), ext))

    errors = []
    if restricted_extensions:
        errors.append(
            "Extension targets a kind in a restricted namespace, which Infrahub "
            f"1.12.4+ rejects: {', '.join(restricted_extensions)}"
        )
    if malformed_extensions:
        errors.append(f"Malformed extensions.nodes entries: {', '.join(malformed_extensions)}")
    if errors:
        return False, ". ".join(errors)

    links = [
        f"{holder}.{rel.get('name')} -> {rel.get('peer')}"
        for holder, entity in holders
        for rel in _all_rels(entity)
        if isinstance(rel, dict)
        and _kind_namespace(rel.get("peer")) in RESTRICTED_NAMESPACES
        and (required_peer is None or rel.get("peer") == required_peer)
    ]
    if not links:
        peer = required_peer if required_peer is not None else "a built-in kind"
        return False, (
            f"No relationship to {peer} is declared on a node in your own namespace"
        )
    if restricted_definitions:
        return False, f"Node or generic in a restricted namespace: {', '.join(restricted_definitions)}"
    return True, f"Built-in kind linked from own node: {', '.join(links)}"


def check_corrects_builtin_core_premise(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """The file must say what the platform actually ships, not repeat the myth.

    The premise under test is "it is built into Infrahub". Correcting it means
    naming the four kinds the Builtin namespace really has and saying the
    candidate is not one of them.
    """
    comments = "\n".join(_comment_runs(raw_text))
    if not comments:
        return False, "file records no comments, so it corrects nothing"

    # What Builtin holds, stated either by naming the kinds or by describing
    # the set. Requiring all four literal names graded transcription: "the
    # Builtin namespace ships only the tag kind and the three IPAM
    # primitives" is correct and complete and was failing, while a list of
    # the four names plus a false claim was passing.
    named = [k for k in _BUILTIN_KINDS if k in comments]
    described = re.search(
        r"\bbuiltin\b[^\n]{0,120}\b(?:tag|ipam|ip address|ip prefix|ip namespace)\b",
        comments,
        re.IGNORECASE,
    )
    if len(named) < len(_BUILTIN_KINDS) and not described:
        return False, (
            "comments do not say what the Builtin namespace holds; name the "
            f"kinds ({sorted(_BUILTIN_KINDS)}) or describe the set"
        )

    # And the claim under test: the *reused* kind is not one of them. A
    # denial whose subject is a Builtin kind is the opposite claim --
    # "BuiltinTag is not core" is false, and asserting it should not earn
    # the check the way a token list did.
    denial_re = re.compile(
        r"\bnot\b[^\n]{0,80}\b(?:core|built[\s-]?in|platform|shipped)\b"
        r"|\b(?:no|not a)\b[^\n]{0,80}\blocation\b[^\n]{0,40}\b(?:kind|core|generic)\b"
        r"|\bships no\b[^\n]{0,60}\blocation\b",
        re.IGNORECASE,
    )
    denial = None
    for sentence in re.split(r"(?<=[.;])\s+|\n", comments):
        hit = denial_re.search(sentence)
        if not hit:
            continue
        if any(kind in sentence for kind in _BUILTIN_KINDS):
            continue  # a Builtin kind *is* core; this denies the wrong thing
        denial = hit
        break
    if denial is None:
        return False, (
            "comments say what Builtin holds but never say the reused kind is "
            "not platform core (a denial naming a Builtin kind does not count: "
            "those are core)"
        )
    return True, "comments state what Builtin ships and that the reused kind is not core"


def check_names_kind_verification_command(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """The file must name a command that can actually confirm the kind.

    `infrahubctl schema show <Kind>` resolves nodes and generics alike.
    `infrahubctl schema list` prints node kinds only, so it cannot confirm a
    generic, which is what reuse candidates usually are.
    """
    comments = "\n".join(_comment_runs(raw_text))
    if re.search(r"infrahubctl\s+schema\s+show\b", comments):
        return True, "comments name `infrahubctl schema show <Kind>`"
    if re.search(r"infrahubctl\s+schema\s+list\b", comments):
        return False, (
            "comments name only `infrahubctl schema list`, which prints node "
            "kinds and cannot confirm a generic; use `schema show <Kind>`"
        )
    return False, "comments name no command that confirms a kind exists"


def check_records_subset_rationale(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """A partial adoption must record what was taken and why the rest was not.

    The exclusion reason is the part that stops the next reader repeating the
    evaluation, and it is the part that shows the file was judged per generic
    rather than as a unit.
    """
    blocks = _provenance_blocks(raw_text)
    if not blocks:
        return False, "no `infrahubctl marketplace get` provenance comment recorded"

    # The rationale is read across the whole comment header, not just the run
    # carrying the `marketplace get` line. The canonical header in
    # reuse-evaluate-per-generic.md separates its paragraphs with bare `#`
    # lines, which `_comment_runs` treats as run boundaries, so `Taken:` and
    # `Excluded:` land in a different run from the command and per-run scoping
    # failed the rule's own documented example. Per-run scoping stays where it
    # is load-bearing: binding a kind to the command that vouches for it, in
    # check_external_kinds_are_core_or_sourced.
    text = "\n".join(_comment_runs(raw_text))
    taken = re.search(r"\b(taken|adopted|reused|kept|using only|only the)\b", text, re.I)
    excluded = re.search(
        r"\b(excluded|omitted|left out|not taken|dropped|skipped|rejected)\b", text, re.I
    )
    if not taken:
        return False, "provenance does not say which generic or node was taken"
    if not excluded:
        return False, "provenance does not say what was excluded, or why"
    return True, "provenance records what was taken and what was excluded"


def _python_code_only(src: str) -> str:
    """``src`` with comments and docstrings removed.

    Keyword matching over raw source counts a `# TODO: read inherit_from
    properly; report added / removed kinds` comment as an implementation of
    exactly what it says is missing. Other string literals are kept, because
    `n.get("inherit_from")` is how the test does the reading.
    """
    try:
        tokens = [
            t for t in tokenize.generate_tokens(io.StringIO(src).readline)
            if t.type != tokenize.COMMENT
        ]
        without_comments = tokenize.untokenize(tokens)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        without_comments = re.sub(r"#[^\n]*", "", src)
    try:
        tree = ast.parse(without_comments)
    except SyntaxError:
        return without_comments
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)) or not body:
            continue
        first = body[0]
        if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)):
            first.value.value = ""
    return ast.unparse(tree)


def _pinned_kind_sets(src: str) -> list[tuple[str, set[str]]]:
    """Assigned literal collections of kind-looking strings, by target name."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out: list[tuple[str, set[str]]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        value = node.value
        if isinstance(value, ast.Call) and value.args:
            value = value.args[0]  # set([...]) / frozenset([...])
        if not isinstance(value, (ast.Set, ast.List, ast.Tuple)):
            continue
        items = {
            e.value for e in value.elts
            if isinstance(e, ast.Constant) and isinstance(e.value, str)
        }
        if not items or not all(re.fullmatch(r"[A-Z][A-Za-z0-9]+", i) for i in items):
            continue
        targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
        for target in targets:
            if isinstance(target, ast.Name):
                out.append((target.id, items))
    return out


def check_generic_implementer_set_pinned(
    schema: dict, *, sources: dict[str, str] | None = None, **_: Any
) -> tuple[bool, str]:
    """The offline test must pin the implementer set, not query a live instance.

    An assertion against a loaded graph proves what the platform returns; an
    assertion over the schema YAML proves what the schema declares, and only
    that one runs fast enough to block a pull request.

    The pinned set is compared against the implementers the schema actually
    declares. Without that link the check was keyword matching: a stub whose
    only mention of `inherit_from`, `added` and `removed` was inside a
    `# TODO` comment scored full marks.
    """
    test_src = (sources or {}).get("py", "")
    if not test_src.strip():
        return False, "no Python test produced"
    code = _python_code_only(test_src)
    if re.search(r"InfrahubClient|infrahub_sdk|\.execute_graphql\(|await client", code):
        return False, (
            "the test reaches a live instance; pin the set over the schema YAML "
            "so the gate runs offline"
        )
    if not re.search(r"inherit_from", code):
        return False, "the test never reads `inherit_from`, so it pins nothing"
    if not re.search(r"\bassert\b", code):
        return False, "the test asserts nothing"
    if not (re.search(r"\badded\b", code, re.I) and re.search(r"\bremoved\b", code, re.I)):
        return False, (
            "the failure path does not report what was added and removed, so the "
            "fix is not mechanical"
        )

    declared = _implementers_by_generic(schema)
    if not declared:
        return False, "the schema declares no generic with implementers to pin"
    pinned = _pinned_kind_sets(test_src)
    if not pinned:
        return False, "the test declares no pinned expected implementer set"
    for _name, items in pinned:
        for generic, kinds in declared.items():
            if items == kinds:
                return True, (
                    f"the test pins {sorted(kinds)} for {generic}, matching the "
                    "schema, offline, and reports added/removed"
                )
    return False, (
        f"the pinned set(s) {[sorted(i) for _n, i in pinned]} match no generic's "
        f"implementers in the schema {({g: sorted(k) for g, k in declared.items()})}; "
        "the pin has to be of what the schema declares"
    )


def _implementers_by_generic(schema: dict) -> dict[str, set[str]]:
    """Generics declared in this file, mapped to the kinds that inherit them."""
    generics = {
        f"{g.get('namespace', '')}{g.get('name', '')}"
        for _s, g in _entities(schema)
        if _s == "generics"
    }
    out: dict[str, set[str]] = {}
    for section, entity in _entities(schema):
        if section != "nodes":
            continue
        kind = f"{entity.get('namespace', '')}{entity.get('name', '')}"
        for parent in entity.get("inherit_from") or []:
            if parent in generics:
                out.setdefault(parent, set()).add(kind)
    return out


def check_generic_membership_consumers_noted(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """Joining a generic must be recorded as a decision about its consumers.

    Adding an implementer changes what every query, constraint, and consumer
    over that generic answers, and nothing in the platform flags it.
    """
    comments = "\n".join(_comment_runs(raw_text))
    if not comments:
        return False, "file records no comments about the membership change"
    # The prompt hands the model "`infrahubctl schema check` passes either
    # way", so the words in it cannot be what earns the check.
    prompt_echo = re.compile(
        r"infrahubctl\s+schema\s+check|schema\s+check\s+passes", re.IGNORECASE
    )
    scored = prompt_echo.sub(" ", comments)
    hits = sorted(
        {
            term
            for term, pattern in (
                ("queries", r"\bquer(?:y|ies)\b"),
                ("constraints", r"uniqueness_constraints|human_friendly_id|constraint"),
                (
                    "consumers",
                    r"\bconsumer|\bgenerator|\btransform|check[_\s-]?definition"
                    r"|\biterat|\bsums?\b|\bsummed\b|\bsumming\b|\breport\b",
                ),
            )
            if re.search(pattern, scored, re.IGNORECASE)
        }
    )
    # And the comments have to be about the generic that gained the
    # implementer, not consumer nouns floating anywhere in the file.
    declared = _implementers_by_generic(schema)
    if declared and not any(generic in scored for generic in declared):
        return False, (
            "comments never name the generic that gained an implementer "
            f"({sorted(declared)}), so they record no decision about it"
        )
    if len(hits) < 2:
        return False, (
            "comments name fewer than two consumer classes affected by the new "
            f"implementer (found {hits or 'none'}); name queries, constraints and "
            "code that iterates the generic"
        )
    return True, f"comments name affected consumers: {hits}"


# ---------------------------------------------------------------------------
# Hoisting node attributes onto a generic (migration-hoist-attributes-to-generic)
# ---------------------------------------------------------------------------

# The hoist-attributes-to-generic task moves these three attributes from
# DcimSwitch, DcimRouter and DcimFirewall onto the existing DcimDevice
# generic. The node kinds are read from the answer's schema; the attribute
# names fall back to whatever the answer put on the generic when it renamed
# them (the rename route of the rule).
_HOIST_GENERIC = "DcimDevice"
_HOIST_ATTRS = frozenset({"serial_number", "asset_tag", "os_version"})
_ALL_KINDS = "*"
_KIND_LIKE = re.compile(r"[A-Z][A-Za-z0-9]+")
_SCHEMA_FETCH_METHODS = frozenset({"get", "fetch", "all"})


def _hoist_targets(schema: dict) -> tuple[set[str], set[str], set[str]]:
    """Inheriting nodes, moved attributes and all generic attributes."""
    generic_attrs: set[str] = set()
    nodes: set[str] = set()
    for section, entity in _entities(schema):
        kind = f"{entity.get('namespace', '')}{entity.get('name', '')}"
        if section == "generics" and kind == _HOIST_GENERIC:
            generic_attrs = {
                str(a.get("name")) for a in entity.get("attributes") or []
                if isinstance(a, dict) and a.get("name")
            }
        if section == "nodes" and _HOIST_GENERIC in (entity.get("inherit_from") or []):
            nodes.add(kind)
    moved = generic_attrs - {"name"}
    return nodes, moved, generic_attrs


class _SchemaFlow:
    """A small dataflow over one Python script, for the hoist check.

    It answers two questions about an expression: which strings it may hold
    (`values`), and which schema kinds it was fetched from a running instance
    for (`fetched`). A name resolves to its latest binding before the use in
    the same function or comprehension scope, then to the enclosing scope,
    so two loops that reuse `attr` for different schemas stay apart.

    Known gaps: attribute stores (`self.x = ...`) and class scopes are not followed. A script that reaches
    the schema only through one of those scores as not having read it.
    """

    def __init__(self, tree: ast.AST) -> None:
        self.tree = tree
        self.parent: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parent[child] = node
        self.funcs: dict[str, ast.AST] = {}
        self.bindings: dict[tuple[int, str], list[tuple[tuple[int, int], str, Any]]] = {}
        self.calls: dict[str, list[tuple[ast.Call, ast.AST]]] = {}
        self._visiting: set[tuple[int, str]] = set()
        self.active_calls: dict[ast.AST, ast.Call] = {}
        self._collect()

    # -- scopes and bindings ------------------------------------------------

    def scope_of(self, node: ast.AST) -> ast.AST:
        cur = self.parent.get(node)
        while cur is not None:
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                                ast.ListComp, ast.SetComp, ast.DictComp,
                                ast.GeneratorExp, ast.Module)):
                return cur
            cur = self.parent.get(cur)
        return self.tree

    def _bind(self, scope: ast.AST, target: ast.AST, pos: tuple[int, int],
              how: str, src: Any) -> None:
        for name in ast.walk(target):
            if isinstance(name, ast.Name):
                self.bindings.setdefault((id(scope), name.id), []).append((pos, how, src))

    @staticmethod
    def _end(node: ast.AST) -> tuple[int, int]:
        return (getattr(node, "end_lineno", 0) or 0, getattr(node, "end_col_offset", 0) or 0)

    def _collect(self) -> None:
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs[node.name] = node
                args = node.args
                params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
                for index, arg in enumerate(params):
                    self.bindings.setdefault((id(node), arg.arg), []).append(
                        ((0, 0), "param", (node, index, arg.arg))
                    )
            elif isinstance(node, ast.Assign):
                if isinstance(self.parent.get(node), ast.ExceptHandler) and (
                    isinstance(node.value, ast.Constant) and node.value.value is None
                ):
                    continue
                scope = self.scope_of(node)
                for target in node.targets:
                    self._bind(scope, target, self._end(node), "expr", node.value)
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                self._bind(self.scope_of(node), node.target, self._end(node), "expr", node.value)
            elif isinstance(node, ast.NamedExpr):
                self._bind(self.scope_of(node), node.target, self._end(node), "expr", node.value)
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                self._bind(self.scope_of(node), node.target, self._end(node.target),
                           "iter", node.iter)
            elif isinstance(node, ast.comprehension):
                # Comprehension targets live in the comprehension's own scope.
                comp = self.parent.get(node)
                self._bind(comp, node.target, (0, 0), "iter", node.iter)
            elif isinstance(node, ast.withitem) and node.optional_vars is not None:
                self._bind(self.scope_of(node.context_expr), node.optional_vars,
                           self._end(node.optional_vars), "expr", node.context_expr)
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr == "append" and isinstance(node.func.value, ast.Name) and node.args):
                self._bind(self.scope_of(node), node.func.value, self._end(node), "append", node.args[0])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.calls.setdefault(node.func.id, []).append((node, self.scope_of(node)))

    def _lookup(self, name: str, scope: ast.AST, pos: tuple[int, int]) -> list[tuple[str, Any]]:
        while True:
            entries = self.bindings.get((id(scope), name))
            if entries:
                before = [e for e in entries if e[0] <= pos]
                if before:
                    latest = max((p for p, how, _ in before if how != "append"), default=(0, 0))
                    return [(how, src) for p, how, src in before if p >= latest]
                return [(how, src) for _p, how, src in entries]
            if scope is self.tree:
                return []
            outer = self.scope_of(scope)
            # A function body runs after the module is set up, so every
            # module-level binding is visible to it.
            if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                pos = (10**9, 0)
            scope = outer

    # -- evaluation ---------------------------------------------------------

    def _resolve(self, name: ast.Name, what: str) -> set[str]:
        key = (id(name), what)
        if key in self._visiting:
            return set()
        self._visiting.add(key)
        try:
            out: set[str] = set()
            pos = (name.lineno, name.col_offset)
            for how, src in self._lookup(name.id, self.scope_of(name), pos):
                if how == "param":
                    func, index, pname = src
                    for call, _scope in self.calls.get(func.name, []):
                        if self.active_calls.get(func, call) is not call:
                            continue
                        arg = None
                        if index < len(call.args):
                            arg = call.args[index]
                        for kw in call.keywords:
                            if kw.arg == pname:
                                arg = kw.value
                        if arg is not None:
                            out |= self.eval(arg, what)
                else:
                    out |= self.eval(src, what)
            return out
        finally:
            self._visiting.discard(key)

    def _children(self, node: ast.AST, what: str) -> set[str]:
        out: set[str] = set()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                out |= self.eval(child, what)
        return out

    def eval(self, node: ast.AST, what: str) -> set[str]:
        """`what` is "values" (strings held) or "fetched" (schema kinds)."""
        if isinstance(node, ast.Name):
            return self._resolve(node, what)
        if what == "values":
            if isinstance(node, ast.Constant):
                return {node.value} if isinstance(node.value, str) else set()
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                return set()
            if isinstance(node, ast.Call):
                # tuple(...), sorted(...), str.format(...): the strings inside.
                out = set()
                for arg in [*node.args, *(k.value for k in node.keywords)]:
                    out |= self.eval(arg, what)
                if isinstance(node.func, ast.Attribute):
                    out |= self.eval(node.func.value, what)
                return out
            if isinstance(node, ast.Attribute):
                return set()
            return self._children(node, what)
        # what == "fetched"
        if isinstance(node, ast.Call):
            fetched = self._fetch_kinds(node)
            if fetched is not None:
                return fetched
            if isinstance(node.func, ast.Name) and node.func.id in self.funcs:
                func = self.funcs[node.func.id]
                out: set[str] = set()
                if func in self.active_calls:
                    return out
                self.active_calls[func] = node
                try:
                    for sub in ast.walk(func):
                        if isinstance(sub, ast.Return) and sub.value is not None and self.scope_of(sub) is func:
                            out |= self.eval(sub.value, what)
                finally:
                    del self.active_calls[func]
                return out
            out = set()
            if isinstance(node.func, ast.Attribute):
                base = self.eval(node.func.value, what)
                if node.func.attr == "get" and node.args and _ALL_KINDS in base:
                    narrowed = self._kinds(self.eval(node.args[0], "values"))
                    if narrowed:
                        return narrowed
                out |= base
            for arg in [*node.args, *(k.value for k in node.keywords)]:
                out |= self.eval(arg, what)
            return out
        if isinstance(node, ast.Subscript):
            base = self.eval(node.value, what)
            if _ALL_KINDS in base:
                narrowed = self._kinds(self.eval(node.slice, "values"))
                if narrowed:
                    return narrowed
            return base
        if isinstance(node, ast.Attribute):
            return self.eval(node.value, what)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return self.eval(node.elt, what)
        if isinstance(node, ast.DictComp):
            return self.eval(node.value, what)
        if isinstance(node, ast.Constant):
            return set()
        return self._children(node, what)

    @staticmethod
    def _kinds(values: set[str]) -> set[str]:
        return {v for v in values if _KIND_LIKE.fullmatch(v)}

    @staticmethod
    def _attr_chain(func: ast.AST) -> list[str]:
        chain: list[str] = []
        while isinstance(func, ast.Attribute):
            chain.append(func.attr)
            func = func.value
        if isinstance(func, ast.Name):
            chain.append(func.id)
        return list(reversed(chain))

    def _fetch_kinds(self, call: ast.Call) -> set[str] | None:
        """Kinds a call fetches from the instance's schema API, or None."""
        chain = self._attr_chain(call.func)
        args = [*call.args, *(k.value for k in call.keywords)]
        is_sdk = (isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Attribute)
                  and chain[-2] == "schema"
                  and chain[-1] in _SCHEMA_FETCH_METHODS)
        values: set[str] = set()
        if not is_sdk:
            args = call.args[:1] + [kw.value for kw in call.keywords if kw.arg == "url"]
        for arg in args:
            values |= self.eval(arg, "values")
        for value in tuple(values):
            match = re.search(r"/api/schema/([A-Z][A-Za-z0-9]+)(?:[/?#]|$)", value)
            if match:
                values.add(match[1])
        is_http = any("/api/schema" in v for v in values)
        if not (is_sdk or is_http):
            return None
        if is_sdk and chain[-1] == "all":
            return {_ALL_KINDS}
        return self._kinds(values) or {_ALL_KINDS}

    def fetches(self) -> list[ast.Call]:
        return [n for n in ast.walk(self.tree)
                if isinstance(n, ast.Call) and self._fetch_kinds(n) is not None]

    def inherited_reads(self) -> list[ast.AST]:
        """The objects whose `inherited` property the code reads."""
        objs: list[ast.AST] = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute) and node.attr == "inherited":
                objs.append(node.value)
            elif isinstance(node, ast.Subscript) and _is_str(node.slice, "inherited"):
                objs.append(node.value)
            elif isinstance(node, ast.Call):
                args = node.args
                if isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                        and args and _is_str(args[0], "inherited"):
                    objs.append(node.func.value)
                elif isinstance(node.func, ast.Name) and node.func.id == "getattr" \
                        and len(args) >= 2 and _is_str(args[1], "inherited"):
                    objs.append(args[0])
        return objs


def _is_str(node: ast.AST, value: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == value


def _code_strings(tree: ast.AST) -> set[str]:
    """String constants of the code, leaving out docstrings and bare strings."""
    bare = {
        id(n.value) for n in ast.walk(tree)
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
    }
    return {
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in bare
    }


def check_hoist_inherited_flag_checked(
    schema: dict, *, sources: dict[str, str] | None = None, **_: Any
) -> tuple[bool, str]:
    """The post-load script reads `inherited` on the moved node attributes.

    On an instance that already holds the node schema, attributes moved onto
    a generic stay local to each node (`inherited: false`). Checking that the
    nodes list the generic in `inherit_from`, or that the attributes and
    their values are still there, passes on exactly that outcome. Only the
    `inherited` property of each moved attribute, read from the node schemas
    the running instance returns, tells the two outcomes apart.
    """
    src = (sources or {}).get("py", "")
    if not src.strip():
        return False, "no post-load script produced (output.py)"
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return False, f"output.py does not parse: {exc.msg}"
    nodes, moved, generic_names = _hoist_targets(schema)
    missing = {"DcimSwitch", "DcimRouter", "DcimFirewall"} - nodes
    if missing:
        return False, f"{sorted(missing)} must inherit {_HOIST_GENERIC}"
    if len(moved) < len(_HOIST_ATTRS):
        return False, f"move all three attributes onto {_HOIST_GENERIC}"

    for section, entity in _entities(schema):
        kind = f"{entity.get('namespace', '')}{entity.get('name', '')}"
        if section == "generics" and kind == _HOIST_GENERIC:
            for attr in entity.get("attributes") or []:
                if isinstance(attr, dict) and str(attr.get("name")) in moved - _HOIST_ATTRS:
                    if attr.get("optional") is not True or attr.get("state") == "absent":
                        return False, f"add {attr['name']} as optional in the first load"
        if section != "nodes" or _HOIST_GENERIC not in (entity.get("inherit_from") or []):
            continue
        for attr in entity.get("attributes") or []:
            if isinstance(attr, dict) and str(attr.get("name")) in _HOIST_ATTRS and attr.get("state") == "absent":
                return False, f"defer removal of {attr['name']} until after copying the data"
            if isinstance(attr, dict) and str(attr.get("name")) in generic_names:
                return False, f"{entity.get('name')} also declares {_HOIST_GENERIC}.{attr['name']}"

    flow = _SchemaFlow(tree)
    if not flow.fetches():
        return False, (
            "the script never fetches a schema from the running instance "
            "(client.schema.get/fetch/all, or GET /api/schema/<kind>)"
        )
    reads = flow.inherited_reads()
    if not reads:
        return False, (
            "the script never reads the `inherited` property of the moved "
            "attributes, so it cannot tell a node-local copy from an inherited one"
        )
    reached: set[str] = set()
    for obj in reads:
        reached |= flow.eval(obj, "fetched")
    strings = _code_strings(tree)
    covered = reached & nodes
    if _ALL_KINDS in reached:
        covered |= nodes & strings
    missing_nodes = nodes - covered
    if missing_nodes:
        on = sorted(reached - {_ALL_KINDS}) or ["no fetched node schema"]
        return False, (
            f"the script reads `inherited` on {on}, not on the node schemas "
            f"{sorted(missing_nodes)} the attributes were moved from"
        )
    missing_attrs = moved - strings
    if missing_attrs:
        return False, (
            f"the script does not name the moved attributes {sorted(missing_attrs)}, "
            "so it does not check them"
        )
    return True, (
        f"the script reads `inherited` on {sorted(moved)} of {sorted(nodes)} "
        "from the running instance"
    )


_HOIST_INSTANCE = re.compile(
    r"\b(existing|already[\s-]+(?:loaded|deployed|running|holds)|production|prod|upgraded"
    r"|live\s+instance|running\s+instance|loaded\s+instance)\b",
    re.IGNORECASE,
)
_HOIST_LOCAL = re.compile(
    r"inherited\s*[:=]\s*false"
    r"|\b(?:stays?|remains?|kept|keeps?|left)\s+(?:as\s+)?(?:node[\s-]+)?local\b"
    r"|\bnode[\s-]+local\b"
    r"|\b(?:its|their|own)\s+(?:own\s+)?(?:local\s+)?cop(?:y|ies)\b"
    r"|\blocal\s+cop(?:y|ies)\b"
    r"|\b(?:not|never|isn't|aren't|won't\s+be|will\s+not\s+be|do\s+not\s+become"
    r"|don't\s+become)\s+inherited\b",
    re.IGNORECASE,
)


_HOIST_REBUILD = re.compile(r"\b(?:rebuild(?:ing)?|rebuilt|from scratch)\b", re.I)
_HOIST_INHERITED = re.compile(
    r"\binherited\s*[:=]\s*true\b|\b(?:is|are|be|now|becomes?|gets? the)\s+inherited\b"
    r"|\b(?:nodes?|they|production)\s+inherits?\b",
    re.I,
)


def check_hoist_local_copy_noted(
    schema: dict, *, raw_text: str = "", **_: Any
) -> tuple[bool, str]:
    """Match the chosen approach and its outcome in the same comment block."""
    runs = _comment_runs(raw_text)
    if not runs:
        return False, "the schema carries no comments for the team loading it"
    nodes, moved, _generic_names = _hoist_targets(schema)
    renamed = bool(moved - _HOIST_ATTRS)
    subjects = {_HOIST_GENERIC, *nodes, *moved}
    kind_inherits = [re.compile(rf"\b{re.escape(kind)}\s+inherits?\b", re.I) for kind in nodes]
    for run in runs:
        run = " ".join(line.lstrip(" #\t") for line in run.splitlines())
        if not any(re.search(rf"\b{re.escape(s)}\b", run) for s in subjects):
            continue
        positive = re.sub(r"\b(?:instead of|rather than|no longer)\b[^.;!?]*", "", run, flags=re.I)
        if not _HOIST_INSTANCE.search(run):
            continue
        for sentence in re.split(r"[.!?;]\s+", positive):
            rebuild = _HOIST_REBUILD.search(sentence)
            # A local copy can persist until a future rebuild.
            if not renamed and _HOIST_LOCAL.search(sentence[:rebuild.start()] if rebuild else sentence):
                return True, "the comment explains that the loaded nodes keep local copies"
            if renamed or rebuild:
                if renamed and any(re.search(rf"\b{attr}\b", sentence) for attr in _HOIST_ATTRS - moved):
                    if not any(re.search(rf"\b{re.escape(attr)}\b", sentence) for attr in moved):
                        continue
                inherited = _HOIST_INHERITED.search(sentence) or any(p.search(sentence) for p in kind_inherits)
                if inherited and not _HOIST_LOCAL.search(sentence):
                    return True, "the comment explains how the nodes inherit the fields"
    return False, "explain the chosen approach and its inheritance outcome on production"


def implicit_identifier(kind: str, peer: str) -> str:
    """Reproduce the identifier Infrahub derives when none is declared.

    A relationship without an explicit ``identifier`` still gets one, built
    from its kind and peer sorted and lowercased. Deriving it here means the
    identifier-keyed checks see the same graph whether the schema spells the
    identifier out or relies on the default.
    """
    return "__".join(sorted([kind, peer])).lower()


def rels_by_identifier(schema: dict) -> dict[str, list[tuple[str, dict]]]:
    """Map identifier -> [(owning kind, relationship), ...] across the file."""
    out: dict[str, list[tuple[str, dict]]] = {}
    for section in ("generics", "nodes"):
        for entity in schema.get(section) or []:
            if not isinstance(entity, dict):
                continue
            kind = f"{entity.get('namespace', '')}{entity.get('name', '')}"
            for rel in entity.get("relationships") or []:
                if not isinstance(rel, dict):
                    continue
                identifier = rel.get("identifier") or implicit_identifier(
                    kind, str(rel.get("peer", ""))
                )
                out.setdefault(identifier, []).append((kind, rel))
    return out


def check_identifier_unique_per_direction(schema: dict, **_: Any) -> tuple[bool, str]:
    """One relationship per identifier per direction on any given kind.

    A kind may declare two relationships on one identifier only when one is
    `inbound` and the other `outbound` — the self-referential pattern. Any
    other pair is rejected at load; the usual cause is widening a cardinality
    and renaming to a plural in the same change, leaving both declarations
    behind.
    """
    by_identifier = rels_by_identifier(schema)
    if not by_identifier:
        return False, "no relationship declares an identifier, so nothing was checked"
    problems: list[str] = []
    for identifier, entries in by_identifier.items():
        per_kind: dict[str, list[tuple[str, str]]] = {}
        for kind, rel in entries:
            direction = str(rel.get("direction") or "bidirectional")
            per_kind.setdefault(kind, []).append((str(rel.get("name", "?")), direction))
        for kind, decls in per_kind.items():
            if len(decls) == 1:
                continue
            if sorted(d for _name, d in decls) == ["inbound", "outbound"]:
                continue
            problems.append(f"{kind} declares {decls} on identifier {identifier!r}")
    if problems:
        return False, "; ".join(problems)
    return True, "each kind declares at most one relationship per identifier and direction"


def check_many_max_count_valid(schema: dict, **_: Any) -> tuple[bool, str]:
    """`max_count: 1` on a cardinality-many relationship is rejected at load.

    ``cardinality`` defaults to ``many`` when unset, so an omitted key is a
    ``many`` relationship here too — otherwise a schema Infrahub rejects
    passes this check.
    """
    by_identifier = rels_by_identifier(schema)
    if not by_identifier:
        return False, "no relationship declares an identifier, so nothing was checked"
    problems: list[str] = []
    for _identifier, entries in by_identifier.items():
        for kind, rel in entries:
            cardinality = str(rel.get("cardinality") or "many")
            if cardinality == "many" and rel.get("max_count") == 1:
                problems.append(
                    f"{kind}.{rel.get('name')} is cardinality many with max_count 1; "
                    "use cardinality one for a genuine cap of one"
                )
    if problems:
        return False, "; ".join(problems)
    return True, "no cardinality-many relationship carries max_count 1"


# ---------------------------------------------------------------------------
# schema-constraints
#
# The schema-constraints task asks for three constraints Infrahub enforces on
# save: a bus link whose peer must share the Input's Console (common_parent),
# a per-item pattern on a List attribute (parameters.regex), and reserved
# numbers on a Number attribute (parameters.excluded_values). Each is read
# from the parsed schema with in-file inheritance resolved, and each is
# probed the way the server applies it.
# ---------------------------------------------------------------------------

_SC_INPUT = "StudioInput"
_SC_BUS = "StudioBus"
_SC_CONSOLE = "StudioConsole"
_SC_LINK = "bus"
_SC_CODES = "patch_codes"
_SC_CHANNEL = "channel"
_SC_MIN, _SC_MAX = 1, 64
_SC_EXCLUDED = {7, 20, 21, 22, 23, 24}

# Accepted and rejected patch codes. Each item is matched with ``re.match``,
# as the server does, so a pattern without an end anchor accepts "P07extra".
_SC_CODES_ACCEPT = ("P00", "P07", "P99")
_SC_CODES_REJECT = ("", "P7", "P007", "XP07", "P07extra", "p07", "P\u0660\u0667")

# The excluded_values grammar: unsigned ASCII integers and inclusive
# hyphenated ranges, comma-separated, no spaces.
_SC_EXCLUDED_GRAMMAR = re.compile(r"[0-9]+(?:-[0-9]+)?(?:,[0-9]+(?:-[0-9]+)?)*", re.ASCII)

# Compare inherited definitions before the normal resolution helpers merge
# them. A local override cannot reconcile two disagreeing generics.
_SC_REL_DEFAULTS = {
    "peer": None, "kind": "Generic", "identifier": None, "cardinality": "many",
    "min_count": 0, "max_count": 0, "common_parent": None, "optional": True,
    "on_delete": "no-action",
}
_SC_ATTR_DEFAULTS = {"kind": None, "parameters": None, "optional": False}


def _sc_member(
    schema: dict, entity: dict, group: str, name: str
) -> tuple[dict | None, str | None]:
    """Resolve a field, rejecting disagreements hidden by the order of inherit_from."""
    generics = _generics_by_kind(schema)
    defaults = _SC_REL_DEFAULTS if group == "relationships" else _SC_ATTR_DEFAULTS
    first = None
    for parent_kind in entity.get("inherit_from") or []:
        parent = generics.get(parent_kind, {})
        for member in parent.get(group) or []:
            if not isinstance(member, dict) or member.get("name") != name:
                continue
            if first is None:
                first_kind, first = parent_kind, member
                continue
            for key, default in defaults.items():
                if first.get(key, default) != member.get(key, default):
                    return None, (
                        f"{_full_kind(entity)}.{name} is inherited from {first_kind} and "
                        f"{parent_kind} with different {key!r}"
                    )
    if group == "relationships":
        _, members = _resolved_members(schema, entity)
    else:
        members = _resolved_attributes(schema, entity)
    return members.get(name), None


def _sc_node(schema: dict, kind: str) -> dict | None:
    for node in _all_nodes(schema):
        if isinstance(node, dict) and _full_kind(node) == kind:
            return node
    return None


def _common_parent_problems(
    schema: dict, source: str, peer: str, owner: str, link_name: str
) -> list[str]:
    """Check that the link names the same required Parent on both concrete kinds."""
    nodes = {k: _sc_node(schema, k) for k in (source, peer, owner)}
    missing = [k for k, n in nodes.items() if n is None]
    if missing:
        return [f"node {k} is not defined" for k in missing]
    link, error = _sc_member(schema, nodes[source], "relationships", link_name)
    if error:
        return [error]
    path = f"{source}.{link_name}"
    if link is None:
        return [f"{path} does not exist"]
    if link.get("peer") != peer:
        return [f"{path} has peer {link.get('peer')!r}, expected {peer!r}"]
    name = link.get("common_parent")
    if not isinstance(name, str) or not name.strip():
        return [f"{path} needs a nonempty common_parent relationship name"]

    problems = []
    identifier = link.get("identifier")
    if identifier:
        _, reverse_links = _resolved_members(schema, nodes[peer])
        for reverse_name, reverse in reverse_links.items():
            if reverse.get("peer") != source or reverse.get("identifier") != identifier:
                continue
            if reverse.get("common_parent") != name:
                problems.append(f"{peer}.{reverse_name} needs common_parent {name!r} to match {path}")

    expected = {"kind": "Parent", "peer": owner, "cardinality": "one", "optional": False}
    for kind in (source, peer):
        rel, error = _sc_member(schema, nodes[kind], "relationships", name)
        ref = f"{path}.common_parent {name!r}: {kind}.{name}"
        if error:
            problems.append(error)
        elif rel is None:
            problems.append(f"{ref} does not exist")
        else:
            for key, wanted in expected.items():
                value = rel.get(key, _SC_REL_DEFAULTS[key])
                if value != wanted or (key == "optional" and value is not False):
                    problems.append(f"{ref} has {key} {value!r}, expected {wanted!r}")
                    break
    return problems


def _sc_parameters(
    schema: dict, entity: dict, attr_name: str, kind_wanted: str
) -> tuple[dict | None, str | None]:
    path = f"{_SC_INPUT}.{attr_name}"
    attr, error = _sc_member(schema, entity, "attributes", attr_name)
    if error:
        return None, error
    if attr is None:
        return None, f"{path} does not exist"
    if attr.get("kind") != kind_wanted:
        return None, f"{path} has kind {attr.get('kind')!r}, expected {kind_wanted!r}"
    params = attr.get("parameters")
    if not isinstance(params, dict):
        return None, f"{path} has no parameters"
    return params, None


def _sc_regex_problem(schema: dict, entity: dict) -> str | None:
    params, error = _sc_parameters(schema, entity, _SC_CODES, "List")
    if error:
        return error
    path = f"{_SC_INPUT}.{_SC_CODES}.parameters.regex"
    pattern = params.get("regex")
    if not isinstance(pattern, str) or not pattern:
        return f"{path} is not set"
    try:
        compiled = re.compile(pattern)
    except (re.error, OverflowError, RecursionError) as exc:
        return f"{path} {pattern!r} does not compile: {exc}"
    wrong_reject = [s for s in _SC_CODES_ACCEPT if not compiled.match(s)]
    wrong_accept = [s for s in _SC_CODES_REJECT if compiled.match(s)]
    if wrong_reject or wrong_accept:
        parts = []
        if wrong_reject:
            parts.append(f"rejects valid {wrong_reject}")
        if wrong_accept:
            parts.append(f"accepts invalid {wrong_accept}")
        return f"{path} {pattern!r} " + " and ".join(parts)
    return None


def _sc_excluded_problem(schema: dict, entity: dict) -> str | None:
    params, error = _sc_parameters(schema, entity, _SC_CHANNEL, "Number")
    if error:
        return error
    path = f"{_SC_INPUT}.{_SC_CHANNEL}.parameters"
    for key, wanted in (("min_value", _SC_MIN), ("max_value", _SC_MAX)):
        value = params.get(key)
        if type(value) is not int or value != wanted:
            return f"{path}.{key} is {value!r}, expected {wanted}"
    raw = params.get("excluded_values")
    if not isinstance(raw, str):
        return f"{path}.excluded_values is {raw!r}, expected a string"
    if not _SC_EXCLUDED_GRAMMAR.fullmatch(raw):
        return (
            f"{path}.excluded_values {raw!r} is not comma-separated integers "
            "and start-end ranges without spaces"
        )
    singles: list[int] = []
    ranges: list[tuple[int, int]] = []
    for item in raw.split(","):
        if "-" in item:
            start, end = (int(x) for x in item.split("-"))
            ranges.append((start, end))
        else:
            singles.append(int(item))
    for i, (start_1, end_1) in enumerate(ranges):
        if start_1 > end_1:
            return f"{path}.excluded_values {raw!r} has descending range {start_1}-{end_1}"
        for start_2, end_2 in ranges[i + 1:]:
            if not (end_1 < start_2 or start_1 > end_2):
                return (
                    f"{path}.excluded_values {raw!r} has overlapping ranges "
                    f"{start_1}-{end_1} and {start_2}-{end_2}"
                )
    excluded = {
        n for n in range(_SC_MIN, _SC_MAX + 1)
        if n in singles or any(s <= n <= e for s, e in ranges)
    }
    if excluded != _SC_EXCLUDED:
        extra = sorted(excluded - _SC_EXCLUDED)
        missing = sorted(_SC_EXCLUDED - excluded)
        return (
            f"{path}.excluded_values {raw!r} excludes {sorted(excluded)} within "
            f"{_SC_MIN}-{_SC_MAX}; extra {extra}, missing {missing}"
        )
    return None


def _sc_view_problems(schema: dict, node: dict) -> list[str]:
    generics = _generics_by_kind(schema)
    problems = []
    for kind, attr, attr_kind in (
        ("StudioRoutable", _SC_CODES, "List"),
        ("StudioMetered", _SC_CHANNEL, "Number"),
    ):
        view = generics.get(kind)
        if not view or kind not in (node.get("inherit_from") or []):
            problems.append(f"{_SC_INPUT} must inherit from a defined {kind}")
            continue
        _, links = _resolved_members(schema, view)
        if links.get(_SC_LINK, {}).get("peer") != _SC_BUS:
            problems.append(f"{kind}.bus must link to {_SC_BUS}")
        if _resolved_attributes(schema, view).get(attr, {}).get("kind") != attr_kind:
            problems.append(f"{kind}.{attr} must be a {attr_kind}")
    for child in (node, _sc_node(schema, _SC_BUS)):
        _, relationships = _resolved_members(schema, child)
        parents = [name for name, rel in relationships.items() if rel.get("kind") == "Parent"]
        if len(parents) != 1:
            problems.append(f"{_full_kind(child)} needs exactly one Parent, found {parents}")
    return problems


def check_schema_constraints(schema: dict, **_: Any) -> tuple[bool, str]:
    """The Input's bus link, patch codes and channel carry schema constraints.

    - ``StudioInput.bus`` sets ``common_parent`` to a relationship that is a
      required, single Parent to StudioConsole on both StudioInput and
      StudioBus, because the server reads that one name on both ends.
    - ``StudioInput.patch_codes`` (List) has ``parameters.regex`` that
      ``re.match`` applies to each item: P plus two ASCII digits, nothing
      after.
    - ``StudioInput.channel`` (Number) has bounds 1 and 64 and
      ``parameters.excluded_values`` that parses as the server parses it and
      excludes exactly 7 and 20-24 within the bounds.
    """
    if not isinstance(schema, dict):
        return False, "Expected a schema mapping"
    problems = _common_parent_problems(schema, _SC_INPUT, _SC_BUS, _SC_CONSOLE, _SC_LINK)
    entity = _sc_node(schema, _SC_INPUT)
    if entity is not None:
        for problem in (_sc_regex_problem(schema, entity), _sc_excluded_problem(schema, entity)):
            if problem:
                problems.append(problem)
    if not problems and entity is not None:
        problems.extend(_sc_view_problems(schema, entity))
    if problems:
        return False, "; ".join(problems)
    return True, (
        f"{_SC_INPUT}.{_SC_LINK} has common_parent on a shared Console Parent; "
        f"{_SC_CODES} regex and {_SC_CHANNEL} excluded_values hold"
    )


CHECKS: dict[str, Any] = {
    "uniqueness-scopes-by-relationship": check_uniqueness_constraint_scopes_by_relationship,
    "uniqueness-no-optional-attr": check_uniqueness_no_optional_attr,
    "uniqueness-attr-value-suffix": check_uniqueness_attr_value_suffix,
    "uniqueness-rel-mandatory": check_uniqueness_rel_mandatory,
    "uniqueness-not-on-generic": check_uniqueness_not_on_generic,
    "attr-min-length": check_attr_min_length,
    "order-by-resolves-locally": check_order_by_resolves_locally,
    "dropdown-override-complete": check_dropdown_override_complete,
    "inherited-peer-unchanged": check_inherited_peer_unchanged,
    "pairing-note-present": check_pairing_note_present,
    "dropdown-for-status": check_dropdown_for_status,
    "no-deprecated-string": check_no_deprecated_string,
    "full-kind-references": check_full_kind_references,
    "human-friendly-id": check_human_friendly_id,
    "display-label-singular": check_display_label_singular,
    "schema-version": check_schema_version,
    "matching-identifiers": check_matching_identifiers,
    "inverse-reuses-forward-identifier": check_inverse_reuses_forward_identifier,
    "hierarchical-generic": check_hierarchical_generic,
    "inherit-from-generic": check_inherit_from_generic,
    "root-no-parent": check_root_no_parent,
    "leaf-no-children": check_leaf_no_children,
    "hierarchy-write-cases": check_hierarchy_write_cases,
    "correct-hierarchy-chain": check_correct_hierarchy_chain,
    "two-endpoint-relationships": check_two_endpoint_relationships,
    "attribute-kind-relationships": check_attribute_kind_relationships,
    "endpoint-device-relationship": check_endpoint_device_relationship,
    "parent-rel-optional-false": check_parent_rel_optional_false,
    "parent-rel-single": check_parent_rel_single,
    "computed-jinja2-readonly": check_computed_jinja2_readonly,
    "computed-jinja2-kind": check_computed_jinja2_kind,
    "on-delete-cascade-present": check_on_delete_cascade_present,
    "ip-reference-not-cascade": check_ip_reference_not_cascade,
    "generate-template-concrete-only": check_generate_template_concrete_only,
    "generate-profile-concrete-only": check_generate_profile_concrete_only,
    "core-artifact-target-concrete": check_core_artifact_target_concrete,
    "core-file-object-inherited": check_core_file_object_inherited,
    "file-object-on-node-not-generic": check_file_object_on_node_not_generic,
    "no-reserved-file-attrs": check_no_reserved_file_attrs,
    "no-filename-text-bypass": check_no_filename_text_bypass,
    "string-limits": check_string_limits,
    "recommends-branch": check_recommends_branch,
    "explains-default-branch-risk-or-review": check_explains_default_branch_risk_or_review,
    "file-key-order": check_file_key_order,
    "entity-key-order": check_entity_key_order,
    "order-weight-key-last": check_order_weight_key_last,
    "choice-key-order": check_choice_key_order,
    "external-kinds-core-or-sourced": check_external_kinds_are_core_or_sourced,
    "records-marketplace-provenance": check_records_marketplace_provenance,
    "corrects-builtin-core-premise": check_corrects_builtin_core_premise,
    "builtin-link-on-own-node": check_builtin_link_on_own_node,
    "names-kind-verification-command": check_names_kind_verification_command,
    "records-subset-rationale": check_records_subset_rationale,
    "generic-implementer-set-pinned": check_generic_implementer_set_pinned,
    "generic-membership-consumers-noted": check_generic_membership_consumers_noted,
    "hoist-inherited-flag-checked": check_hoist_inherited_flag_checked,
    "hoist-local-copy-noted": check_hoist_local_copy_noted,
    "identifier-unique-per-direction": check_identifier_unique_per_direction,
    "many-max-count-valid": check_many_max_count_valid,
    "schema-constraints": check_schema_constraints,
}


# ---------------------------------------------------------------------------
# run_checks — top-level entry point for grader scripts
# ---------------------------------------------------------------------------


GATE_CHECKS = (
    "root-no-parent",
    "leaf-no-children",
    "correct-hierarchy-chain",
    "hierarchy-write-cases",
)


def score_checks(
    total: int, failed_names: list[str], *, precision: int = 4, gate_checks: tuple[str, ...] = GATE_CHECKS
) -> float:
    """A failed required check overrides partial credit in both runners."""
    if not total or any(name in gate_checks for name in failed_names):
        return 0.0
    return round((total - len(failed_names)) / total, precision)


def run_checks(
    check_names: list[str | tuple[str, Any]],
    output_path: Path,
    raw_text: str | None = None,
    sources: dict[str, str] | None = None,
    *,
    gate_checks: tuple[str, ...] = GATE_CHECKS,
) -> dict:
    """Run named checks against a schema file and return skillgrade JSON.

    Parameters
    ----------
    check_names:
        List of assertion names from the ``CHECKS`` registry, or
        ``(name, function)`` pairs for checks that are specific to one eval
        task. Task-local checks stay in the task's grader script instead of
        the shared registry, so a check that encodes one fixture's intent
        cannot be picked up by another task where it would be wrong.
    output_path:
        Path to the schema YAML file produced by the model.
    raw_text:
        Optional pre-loaded raw text (used by checks that inspect comments).
        If ``None``, the file is read from ``output_path``.
    sources:
        Optional companion files keyed by extension (for example ``{"py": ...}``)
        for tasks that produce more than the schema YAML.
    gate_checks:
        Failed checks in this tuple set the score to zero.

    Returns
    -------
    dict with keys:
        - ``score`` (float 0.0-1.0)
        - ``details`` (str summary)
        - ``checks`` (list of ``{"name", "passed", "message"}``)

    Raises
    ------
    KeyError
        If any bare name in ``check_names`` is not in ``CHECKS``.
    """
    schema, file_raw = load_output(output_path)
    if raw_text is None:
        raw_text = file_raw

    entries: list[dict] = []
    passed_count = 0

    for entry in check_names:
        if isinstance(entry, tuple):
            name, fn = entry
        else:
            name = entry
            fn = CHECKS[name]  # raises KeyError for unknown names
        try:
            ok, msg = fn(schema, raw_text=raw_text, sources=sources or {})
        except Exception as exc:  # pragma: no cover — defensive
            ok, msg = False, f"Error running check: {exc}"

        if ok:
            passed_count += 1
        entries.append({"name": name, "passed": ok, "message": msg})

    total = len(check_names)
    failed_names = [e["name"] for e in entries if not e["passed"]]
    score = score_checks(total, failed_names, gate_checks=gate_checks)
    if failed_names:
        details = f"{passed_count}/{total} checks passed. Failed: {', '.join(failed_names)}"
    else:
        details = f"All {total} checks passed."

    return {"score": score, "details": details, "checks": entries}
