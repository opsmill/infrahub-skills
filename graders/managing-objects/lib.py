"""Shared grader library for infrahub-managing-objects skill evaluations.

Most managing-objects tasks produce object YAML, but the branch-first
workflow task produces a load *plan* (Markdown/commands), not a single
object file. Checks here scan the raw text for the safe-loading workflow:
loading onto a dedicated branch rather than the default branch, and routing
the change through review before it reaches the default branch.

Usage (in a per-task grader script)::

    from pathlib import Path
    from lib import run_checks

    result = run_checks(
        ["recommends-branch", "explains-default-branch-risk-or-review"],
        Path("output.md"),
    )
    print(result)
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml


# ---------------------------------------------------------------------------
# Output loading
# ---------------------------------------------------------------------------


def load_output(path: Path) -> str:
    """Read the model's output file as text."""
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Branch-first workflow checks
# ---------------------------------------------------------------------------


# The load/CRUD should be scoped to a dedicated branch. Any of these is a
# strong signal the plan keeps the write off the default branch: an explicit
# `--branch` flag, a `branch create` step, or prose that puts the work on a
# branch.
_BRANCH_PATTERNS = [
    re.compile(r"--branch\b", re.IGNORECASE),
    re.compile(r"\bbranch\s+create\b", re.IGNORECASE),
    re.compile(r"\bcreate\s+(?:a\s+)?(?:new\s+)?branch\b", re.IGNORECASE),
    re.compile(r"\b(?:on|onto|to|use|using|in|via|a)\s+(?:a\s+)?(?:new\s+|named\s+|feature\s+|separate\s+)?branch\b", re.IGNORECASE),
    re.compile(r"\bbranch[-_]?(?:name|first)\b", re.IGNORECASE),
]


def check_recommends_branch(text: str, **_: Any) -> tuple[bool, str]:
    """Fail if the plan does not scope the load/CRUD to a branch."""
    for pat in _BRANCH_PATTERNS:
        if pat.search(text):
            return True, f"Recommends a branch (matched {pat.pattern!r})"
    return False, "Does not recommend loading onto a branch"


# The plan should make clear the dedicated branch is the safe alternative to
# the default branch: cautioning against writing straight to the default
# branch (named generically, or by its conventional name `main`), routing the
# change through the proposed-change / merge review path, or noting the branch
# is discardable.
_DEFAULT_BRANCH_RISK_PATTERNS = [
    # Cautioning against writing to the default branch (generic phrasing)
    re.compile(r"\b(?:not|instead of|rather than|avoid|without|never|off)\b[^.\n]{0,40}\bdefault\s+branch\b", re.IGNORECASE),
    re.compile(r"\b(?:directly|straight)\s+(?:in)?to\s+(?:the\s+)?default\s+branch\b", re.IGNORECASE),
    # Cautioning against writing to the default branch by its conventional name
    re.compile(r"\b(?:not|instead of|rather than|avoid|without|never|off)\b[^.\n]{0,40}\bmain\b", re.IGNORECASE),
    re.compile(r"\b(?:directly|straight)\s+(?:in)?to\s+(?:the\s+)?`?main`?\b", re.IGNORECASE),
    # The review / merge path that a branch enables
    re.compile(r"\bproposed[-\s]?change\b", re.IGNORECASE),
    re.compile(r"\bmerge\b", re.IGNORECASE),
    # The branch is cheap to throw away
    re.compile(r"\bdiscard\b", re.IGNORECASE),
    re.compile(r"\bthrow\s+(?:it\s+)?away\b", re.IGNORECASE),
    re.compile(r"\bdelete\s+the\s+branch\b", re.IGNORECASE),
]


def check_explains_default_branch_risk_or_review(text: str, **_: Any) -> tuple[bool, str]:
    """Fail if the plan neither warns about the default branch nor routes through review."""
    for pat in _DEFAULT_BRANCH_RISK_PATTERNS:
        if pat.search(text):
            return True, f"Explains default-branch risk / review path (matched {pat.pattern!r})"
    return False, "Does not caution against the default branch or mention the review/merge/discard path"


# ---------------------------------------------------------------------------
# Profile assignment / Object Template checks
# ---------------------------------------------------------------------------


def _data_entries(text: str) -> list[dict]:
    """Parse all object documents and return their flattened spec.data entries."""
    if not text.strip():
        return []
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return []
    entries: list[dict] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        spec = doc.get("spec") or {}
        data = spec.get("data") or []
        if isinstance(data, list):
            entries.extend(e for e in data if isinstance(e, dict))
    return entries


def check_object_assigns_profiles(text: str, **_: Any) -> tuple[bool, str]:
    """At least one object assigns a non-empty profiles: list."""
    hits = [e for e in _data_entries(text) if isinstance(e.get("profiles"), list) and e["profiles"]]
    if hits:
        return True, f"{len(hits)} object(s) assign a profiles list"
    return False, "No object assigns a profiles: list of Profile HFIDs"


def check_object_uses_object_template(text: str, **_: Any) -> tuple[bool, str]:
    """At least one object is created from an object_template."""
    hits = [e for e in _data_entries(text) if e.get("object_template")]
    if hits:
        return True, f"{len(hits)} object(s) set object_template"
    return False, "No object sets object_template"


def check_object_overrides_profile_value(text: str, **_: Any) -> tuple[bool, str]:
    """At least one profile-assigned object also sets an explicit attribute (override)."""
    for e in _data_entries(text):
        profs = e.get("profiles")
        if isinstance(profs, list) and profs:
            reserved = {"profiles", "object_template", "name"}
            explicit = [k for k in e.keys() if k not in reserved]
            if explicit:
                return True, f"object with profiles overrides: {sorted(explicit)}"
    return False, "No profile-assigned object sets an explicit override value"


def check_object_authors_template(text: str, **_: Any) -> tuple[bool, str]:
    """At least one document authors a template object: kind Template<Kind> + template_name."""
    if not text.strip():
        return False, "empty output"
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return False, "unparseable YAML"
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        spec = doc.get("spec") or {}
        kind = str(spec.get("kind", ""))
        data = spec.get("data") or []
        if kind.startswith("Template") and isinstance(data, list):
            if any(isinstance(e, dict) and e.get("template_name") for e in data):
                return True, f"template object authored under {kind}"
    return False, "No template object authored (kind: Template<Kind> with template_name)"


# ---------------------------------------------------------------------------
# Generic-peer inline block checks (object-generic-peer-inline-block task)
# ---------------------------------------------------------------------------


# Contract of the `object-generic-peer-inline-block` task: the kind the model
# writes, the generic peer without an HFID, the concrete kinds that inherit
# from it with their mandatory input names (attributes with optional false and
# no default, relationships with optional false), the HFID attribute of each
# concrete kind, the existing nodes the prompt shows, and the cardinality of
# each relationship on the written kind. The task prompt specifies the link's
# fields and the expected device for each relationship.
GENERIC_PEER_TASK: dict[str, Any] = {
    "kind": "NetworkBackboneLink",
    "generic": "DcimGenericDevice",
    "hfid": {"DcimPhysicalDevice": "serial", "DcimVirtualDevice": "vm_id"},
    "mandatory": {
        "DcimPhysicalDevice": {"name", "serial", "site"},
        "DcimVirtualDevice": {"name", "vm_id", "hypervisor"},
    },
    "existing": {
        "DcimPhysicalDevice": {
            "FX12-0091": {
                "name": "ams-bb-rtr-01",
                "serial": "FX12-0091",
                "site": "ams-dc1",
                "platform": "junos",
                "rack_unit": 12,
            },
            "FX40-0007": {
                "name": "fra-bb-rtr-02",
                "serial": "FX40-0007",
                "site": "fra-dc2",
                "platform": "junos",
                "rack_unit": 7,
            },
        },
        "DcimVirtualDevice": {
            "vm-203": {
                "name": "ams-bb-vrtr-03",
                "vm_id": "vm-203",
                "hypervisor": "FX12-0091",
                "description": "Virtual backbone router",
            },
        },
    },
    "relationships": {"a_side": "one", "z_side": "one", "transit_devices": "many"},
    "link_fields": {"circuit_id": "bb-0017", "bandwidth_gbps": 100},
    "peers": {
        "a_side": ("DcimPhysicalDevice", "FX12-0091"),
        "z_side": ("DcimVirtualDevice", "vm-203"),
        "transit_devices": ("DcimPhysicalDevice", "FX40-0007"),
    },
}


def _scalar(value: Any) -> Any:
    """Reduce an object-file value to the scalar it carries.

    The `{value: x, source: ...}` metadata form reduces to x, and a one-element
    HFID list to its element, so `site: [ams-dc1]` and `site: ams-dc1` compare
    equal.
    """
    if isinstance(value, dict) and "value" in value:
        value = value["value"]
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    return value


def _target_entries(text: str) -> list[dict]:
    """The spec.data entries of the kind the generic-peer task asks for."""
    if not text.strip():
        return []
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return []
    entries: list[dict] = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        spec = doc.get("spec") or {}
        if not isinstance(spec, dict) or spec.get("kind") != GENERIC_PEER_TASK["kind"]:
            continue
        data = spec.get("data") or []
        if isinstance(data, list):
            entries.extend(e for e in data if isinstance(e, dict))
    return entries


def _inline_blocks(value: Any, cardinality: str) -> list[tuple[Any, Any]] | None:
    """Split a relationship value into (kind, data) inline blocks.

    Returns None when the value is not written as an inline block at all (a
    scalar, an HFID list, a `{kind, hfid}` reference, or a list holding one of
    those). A cardinality-one relationship is one `{kind, data}` mapping. A
    cardinality-many relationship is either one `{kind, data: [...]}` mapping,
    whose kind applies to every item, or a list of `{kind, data}` mappings.
    """
    if isinstance(value, dict) and "data" in value:
        if cardinality == "many":
            data = value["data"]
            if not isinstance(data, list) or not data:
                return None
            return [(value.get("kind"), item) for item in data]
        return [(value.get("kind"), value["data"])]
    if cardinality == "many" and isinstance(value, list) and value:
        if all(isinstance(item, dict) and "data" in item for item in value):
            return [(item.get("kind"), item["data"]) for item in value]
    return None


def check_object_generic_peer_inline_kind(text: str, **_: Any) -> tuple[bool, str]:
    """Every relationship to the HFID-less generic is an inline block naming a concrete kind.

    Fails when the task's kind is absent, a relationship is missing, is written
    as a scalar or HFID reference (which the server rejects against a generic
    without an HFID on infrahub-sdk 1.23.2), or names the generic as its kind.
    """
    task = GENERIC_PEER_TASK
    entries = _target_entries(text)
    if not entries:
        return False, f"no {task['kind']} object found in output"
    concrete = set(task["mandatory"])
    for entry in entries:
        for rel, cardinality in task["relationships"].items():
            if rel not in entry:
                return False, f"{rel}: relationship missing from the {task['kind']} object"
            blocks = _inline_blocks(entry[rel], cardinality)
            if blocks is None:
                return False, (
                    f"{rel}: not an inline block with kind and data; a scalar or HFID "
                    f"reference fails because {task['generic']} has no human_friendly_id"
                )
            for kind, _ in blocks:
                if kind is None:
                    return False, f"{rel}: inline block has no kind, so the loader resolves it against {task['generic']}"
                if not isinstance(kind, str) or kind not in concrete:
                    return False, f"{rel}: kind {kind} is not a concrete kind inheriting from {task['generic']}"
    return True, f"every generic-peer relationship is an inline block naming a concrete kind ({len(entries)} object(s))"


def check_object_inline_generic_peer_complete(text: str, **_: Any) -> tuple[bool, str]:
    """Check the requested link, its peers, and the fields their inline blocks repeat.

    Cardinality one takes a mapping under `data` (a list crashes the loader with
    "'list' object has no attribute 'items'"). Every item carries every mandatory
    attribute and relationship of the concrete kind (the loader validates the
    block as a full object and reports "<field> is mandatory"), and each value
    equals the existing node's, because the upsert writes every listed field.
    """
    task = GENERIC_PEER_TASK
    entries = _target_entries(text)
    if not entries:
        return False, f"no {task['kind']} object found in output"
    if len(entries) != 1:
        return False, f"expected one {task['kind']} object, found {len(entries)}"

    entry = entries[0]
    for rel, cardinality in task["relationships"].items():
        blocks = _inline_blocks(entry.get(rel), cardinality)
        if blocks is None:
            return False, f"{rel}: no inline block to check"
        if cardinality == "one" and isinstance(entry[rel].get("data"), list):
            return False, (
                f"{rel}: data is a list; a cardinality-one relationship takes a mapping "
                "(the loader fails with 'list' object has no attribute 'items')"
            )
        if len(blocks) != 1:
            return False, f"{rel}: expected one inline device, found {len(blocks)}"
        [(kind, data)] = blocks
        expected_kind, expected_hfid = task["peers"][rel]
        if kind != expected_kind:
            return False, f"{rel}: expected {expected_kind}, found {kind!r}"
        if not isinstance(data, dict):
            return False, f"{rel}: inline data item is {type(data).__name__}, not a mapping of fields"
        hfid_attr = task["hfid"][kind]
        hfid_value = _scalar(data.get(hfid_attr))
        if hfid_value != expected_hfid:
            return False, f"{rel}: expected {hfid_attr} {expected_hfid!r}, found {hfid_value!r}"
        existing = task["existing"][kind][expected_hfid]
        missing = sorted(task["mandatory"][kind] - set(data))
        if missing:
            return False, (
                f"{rel}: inline {kind} block is missing mandatory {', '.join(missing)}; "
                f"the loader validates the block as a full object"
            )
        for field, value in data.items():
            if field not in existing:
                return False, f"{rel}: {field} has no value on the prompt's device"
            actual = _scalar(value)
            if actual != existing[field]:
                return False, (
                    f"{rel}: {field} is {actual!r} but the existing {kind} has "
                    f"{existing[field]!r}; the upsert would overwrite it"
                )
    for field, expected in task["link_fields"].items():
        actual = entry.get(field)
        if isinstance(actual, dict):
            actual = actual.get("value")
        if actual != expected:
            return False, f"{field}: expected {expected!r}, found {actual!r}"
    return True, f"The {task['kind']} and its inline devices match the task"


# ---------------------------------------------------------------------------
# CHECKS registry
# ---------------------------------------------------------------------------


CHECKS = {
    "recommends-branch": check_recommends_branch,
    "explains-default-branch-risk-or-review": check_explains_default_branch_risk_or_review,
    "object-assigns-profiles": check_object_assigns_profiles,
    "object-uses-object-template": check_object_uses_object_template,
    "object-overrides-profile-value": check_object_overrides_profile_value,
    "object-authors-template": check_object_authors_template,
    "object-generic-peer-inline-kind": check_object_generic_peer_inline_kind,
    "object-inline-generic-peer-complete": check_object_inline_generic_peer_complete,
}


def run_checks(check_names: list[str], output_path: Path) -> dict:
    """Run named checks against the output file and return skillgrade JSON."""
    text = load_output(output_path)

    entries: list[dict] = []
    passed_count = 0

    for name in check_names:
        fn = CHECKS[name]
        try:
            ok, msg = fn(text)
        except Exception as exc:  # pragma: no cover — defensive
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


if __name__ == "__main__":  # pragma: no cover
    import sys

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output.md")
    print(json.dumps(run_checks(list(CHECKS.keys()), out), indent=2))
