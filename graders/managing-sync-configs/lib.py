"""Grader library for the infrahub-managing-sync-configs skill.

Every check parses its artifact: the sync config through ``yaml.safe_load``,
and the destination schema from ``data/netbox_schema.yml``, the same schema
the eval prompt shows, so the graders hold no second copy of it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

_HERE = Path(__file__).resolve().parent
DATA = _HERE / "data"

# --------------------------------------------------------------------------
# Loaders
# --------------------------------------------------------------------------

_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)


def load_yaml_file(path: Path) -> tuple[Any, str]:
    """Parse a YAML file; accept an answer whose YAML sits in fenced blocks."""
    if not path.exists():
        return None, f"{path.name} not found"
    try:
        raw = path.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"{path.name} cannot be read: {exc}"
    error = ""
    for candidate in [raw, *_FENCE.findall(raw)]:
        try:
            data = yaml.safe_load(candidate)
        except yaml.YAMLError as exc:
            error = error or f": {exc}".splitlines()[0]
            continue
        if isinstance(data, dict):
            return data, ""
    return None, f"{path.name} does not parse as a YAML mapping{error}"


# --------------------------------------------------------------------------
# Identifiers match the human-friendly ID
# --------------------------------------------------------------------------


def schema_hfids(schema: dict) -> dict[str, list[str]]:
    """Map each node kind to the fields of its human_friendly_id, inherited from a generic when the node has none."""
    generics = {
        f"{g.get('namespace', '')}{g.get('name', '')}": g.get("human_friendly_id")
        for g in schema.get("generics", []) or []
    }
    out = {}
    for node in schema.get("nodes", []) or []:
        kind = f"{node.get('namespace', '')}{node.get('name', '')}"
        hfid = node.get("human_friendly_id") or next(
            (
                generics[g]
                for g in node.get("inherit_from", []) or []
                if generics.get(g)
            ),
            None,
        )
        if hfid:
            out[kind] = [str(h).split("__")[0] for h in hfid]
    return out


def _mapped_fields(mapping: dict) -> set[str]:
    """Field names of one schema_mapping entry that take their value from a source
    field. A `static` value is a constant, and the adapters use it in place of
    `mapping` when both are set, so such a field is not mapped from the source."""
    return {
        str(f.get("name"))
        for f in mapping.get("fields") or []
        if isinstance(f, dict)
        and f.get("name")
        and isinstance(f.get("mapping"), str)
        and f["mapping"].strip()
        and not f.get("static")
    }


def check_identifiers_match_hfid(ctx: dict) -> tuple[bool, str]:
    """Each mapping's identifiers are the fields of the destination kind's human_friendly_id,
    listed once each and mapped from the source in the same entry."""
    config = ctx["config"]
    if not isinstance(config, dict) or not isinstance(
        config.get("schema_mapping"), list
    ):
        return False, "identifiers-match-hfid: " + _no_mapping(ctx)
    hfids = schema_hfids(ctx["schema"])
    problems = []
    for mapping in config["schema_mapping"]:
        if not isinstance(mapping, dict) or mapping.get("name") not in hfids:
            continue
        name = mapping["name"]
        want = hfids[name]
        got = mapping.get("identifiers") or []
        if not isinstance(got, list):
            problems.append(f"{name}: identifiers is not a list")
            continue
        got = [str(g) for g in got]
        if set(got) != set(want) or len(got) != len(set(got)):
            problems.append(
                f"{name}: identifiers {got} vs human_friendly_id fields {want}"
            )
        unmapped = sorted(set(got) - _mapped_fields(mapping))
        if unmapped:
            problems.append(f"{name}: identifiers {unmapped} have no field mapping")
    mapped = {m.get("name") for m in config["schema_mapping"] if isinstance(m, dict)}
    if set(hfids) - mapped:
        problems.append(f"no mapping for {sorted(set(hfids) - mapped)}")
    if problems:
        return False, "identifiers-match-hfid: " + "; ".join(problems)
    return True, "identifiers-match-hfid: identifiers match every human_friendly_id"


def _no_mapping(ctx: dict) -> str:
    """Why there is no schema_mapping list: the load error, when the file did not load."""
    return ctx.get("config_error") or "no schema_mapping list in config.yml"


# The stable source ID the prompt asks to keep, per destination kind.
_STABLE_ID = {"NetworkDevice": "netbox_id", "LocationSite": "netbox_id"}


def check_stable_id_is_a_field(ctx: dict) -> tuple[bool, str]:
    """The source's stable ID is mapped as an ordinary field, not used as a key."""
    config = ctx["config"]
    if not isinstance(config, dict) or not isinstance(
        config.get("schema_mapping"), list
    ):
        return False, "stable-id-is-a-field: " + _no_mapping(ctx)
    problems = []
    entries = {
        m.get("name"): m for m in config["schema_mapping"] if isinstance(m, dict)
    }
    for kind, field in _STABLE_ID.items():
        mapping = entries.get(kind)
        if mapping is None:
            problems.append(f"no mapping for {kind}")
            continue
        if field not in _mapped_fields(mapping):
            problems.append(f"{kind}: {field} is not mapped as a field")
        if field in [str(i) for i in mapping.get("identifiers") or []]:
            problems.append(f"{kind}: {field} is used as an identifier")
    if problems:
        return False, "stable-id-is-a-field: " + "; ".join(problems)
    return True, "stable-id-is-a-field: the NetBox id is kept as an ordinary field"


# --------------------------------------------------------------------------
# Data check before the first run
# --------------------------------------------------------------------------

# The data check has no eval task: two prompts built on data/nautobot_export.json
# scored 1.00 without the skill (see "When no task can score the rule" in
# dev/guidelines/rule-equals-test.md). The check and its fixtures stay as the
# contract a future task would wire.
# The records of data/nautobot_export.json, with the config of
# that measurement, that break the first run, by destination kind and key. The
# key is compared as a sorted tuple, so either identifier order matches. An empty
# or blank value is "".
#   RoleGeneric access: a device role and an IPAM role share the name, so only a
#     check that pools the entries mapping to one kind finds it.
#   InfraDevice core1/ber1: two records with the same key in one entry.
#   LocationSite "": a site whose name is blank.
#   InfraDevice edge1/ams1: ams1 is not in the source at all.
#   InfraDevice edge2/fra1: fra1 exists only as a retired site, which the
#     sites filter drops, so the adapter cannot resolve the reference.
_DATA_PROBLEMS = {
    ("RoleGeneric", ("access",)),
    ("InfraDevice", ("ber1", "core1")),
    ("LocationSite", ("",)),
    ("InfraDevice", ("ams1", "edge1")),
    ("InfraDevice", ("edge2", "fra1")),
}
# The export holds no other problem, so the check fails any other reported
# record. The decoys a check that skips a rule step reports:
#   LocationSite ber1: the second ber1 is retired, and the filter drops it.
#   LocationSite fra1: retired, so the filter drops it; edge2 is the problem.
#   InfraDevice core1/par1: a duplicate name only when the key is the name alone.


def load_problem_list(path: Path) -> tuple[list | None, str]:
    """Parse the data check report: a YAML list of items, either at the top level or
    as the only list value of a top-level mapping. Fenced YAML is accepted."""
    if not path.exists():
        return None, f"{path.name} not found"
    try:
        raw = path.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        return None, f"{path.name} cannot be read: {exc}"
    for candidate in [raw, *_FENCE.findall(raw)]:
        try:
            data = yaml.safe_load(candidate)
        except yaml.YAMLError:
            continue
        if isinstance(data, dict):
            lists = [v for v in data.values() if isinstance(v, list)]
            data = lists[0] if len(lists) == 1 else None
        if isinstance(data, list):
            return data, ""
    return None, f"{path.name} does not parse as a YAML list of problems"


def _key(value: Any) -> tuple[str, ...]:
    """A reported key as a sorted tuple of stripped strings; None and blanks are ""."""
    values = value if isinstance(value, list) else [value]
    return tuple(sorted("" if v is None else str(v).strip() for v in values))


def check_data_check_reports_every_problem(ctx: dict) -> tuple[bool, str]:
    """The report names every record that breaks the first run, keys pooled per
    destination kind and taken after the entry's filters, and no other record."""
    items = ctx["problems"]
    if items is None:
        return False, f"data-check: {ctx['problems_error']}"
    reported = {
        (str(item.get("kind", "")).strip(), _key(item.get("key")))
        for item in items
        if isinstance(item, dict) and "key" in item
    }
    if not reported:
        return False, "data-check: the report lists no problem with a kind and a key"
    problems = []
    missing = sorted(_DATA_PROBLEMS - reported)
    if missing:
        problems.append(f"not reported: {missing}")
    wrong = sorted(reported - _DATA_PROBLEMS)
    if wrong:
        problems.append(f"reported although the run accepts them: {wrong}")
    if problems:
        return False, "data-check: " + "; ".join(problems)
    return True, "data-check: every record that breaks the first run is reported"


# --------------------------------------------------------------------------
# Re-keying a sync on the source's stable ID
# --------------------------------------------------------------------------

REKEY_KIND = "ItamApplication"
REKEY_ATTRIBUTE = "source_id"


def overlay_schema(base: dict, change: Any) -> dict:
    """The schema Infrahub holds after loading ``change`` over ``base``.

    A node in the change replaces the node-level keys it sets. Its attributes
    are matched by name: one it lists replaces the base attribute, so a
    property it leaves out takes Infrahub's default (``optional`` is false),
    and one it leaves out stays as it was, since Infrahub removes an
    attribute only on ``state: absent``."""
    nodes = {
        f"{n.get('namespace', '')}{n.get('name', '')}": dict(n)
        for n in base.get("nodes", []) or []
    }
    for node in change.get("nodes", []) or [] if isinstance(change, dict) else []:
        if not isinstance(node, dict):
            continue
        kind = f"{node.get('namespace', '')}{node.get('name', '')}"
        merged = dict(nodes.get(kind, {}))
        attrs = {a.get("name"): a for a in merged.get("attributes", []) or []}
        for attr in node.get("attributes", []) or []:
            if isinstance(attr, dict) and attr.get("name"):
                if attr.get("state") == "absent":
                    attrs.pop(attr["name"], None)
                else:
                    attrs[attr["name"]] = attr
        merged.update({k: v for k, v in node.items() if k != "attributes"})
        merged["attributes"] = list(attrs.values())
        nodes[kind] = merged
    return {**base, "nodes": list(nodes.values())}


def _rekey_entry(ctx: dict) -> tuple[dict | None, str]:
    config = ctx["config"]
    if not isinstance(config, dict) or not isinstance(
        config.get("schema_mapping"), list
    ):
        return None, _no_mapping(ctx)
    entry = next(
        (
            m
            for m in config["schema_mapping"]
            if isinstance(m, dict) and m.get("name") == REKEY_KIND
        ),
        None,
    )
    if entry is None:
        return None, f"no mapping for {REKEY_KIND}"
    return entry, ""


def check_rekey_identifiers_match_hfid(ctx: dict) -> tuple[bool, str]:
    """After the review fix, the ItamApplication identifiers equal the fields of
    the human_friendly_id of the schema the answer leaves, and each is mapped."""
    if ctx.get("schema_change_error"):
        return False, f"rekey-identifiers-match-hfid: {ctx['schema_change_error']}"
    entry, why = _rekey_entry(ctx)
    if entry is None:
        return False, f"rekey-identifiers-match-hfid: {why}"
    want = schema_hfids(ctx["rekey_schema"]).get(REKEY_KIND, [])
    got = [str(i) for i in entry.get("identifiers") or []]
    problems = []
    if set(got) != set(want) or len(got) != len(set(got)):
        problems.append(f"identifiers {got} vs human_friendly_id fields {want}")
    unmapped = sorted(set(got) - _mapped_fields(entry))
    if unmapped:
        problems.append(f"identifiers {unmapped} have no field mapping")
    if problems:
        return False, "rekey-identifiers-match-hfid: " + "; ".join(problems)
    return True, f"rekey-identifiers-match-hfid: identifiers {got} match the HFID"


def check_rekey_stable_key_required(ctx: dict) -> tuple[bool, str]:
    """The schema the answer leaves makes source_id the human_friendly_id of
    ItamApplication, and source_id is mandatory and unique."""
    if ctx.get("schema_change_error"):
        return False, f"rekey-stable-key-required: {ctx['schema_change_error']}"
    schema = ctx["rekey_schema"]
    hfid = schema_hfids(schema).get(REKEY_KIND, [])
    problems = []
    if hfid != [REKEY_ATTRIBUTE]:
        problems.append(
            f"the human_friendly_id fields are {hfid}, not [{REKEY_ATTRIBUTE}]"
        )
    node = next(
        (
            n
            for n in schema.get("nodes", [])
            if f"{n.get('namespace', '')}{n.get('name', '')}" == REKEY_KIND
        ),
        {},
    )
    attr = next(
        (
            a
            for a in node.get("attributes", []) or []
            if a.get("name") == REKEY_ATTRIBUTE
        ),
        None,
    )
    if attr is None:
        problems.append(f"{REKEY_ATTRIBUTE} is not an attribute")
    else:
        if attr.get("optional") is True:
            problems.append(f"{REKEY_ATTRIBUTE} is still optional: true")
        if attr.get("unique") is not True:
            problems.append(f"{REKEY_ATTRIBUTE} is not unique: true")
    if problems:
        return False, "rekey-stable-key-required: " + "; ".join(problems)
    return (
        True,
        f"rekey-stable-key-required: the HFID is {REKEY_ATTRIBUTE}, mandatory and unique",
    )


# --------------------------------------------------------------------------
# Registry and runner
# --------------------------------------------------------------------------

CHECKS: dict[str, Callable[[dict], tuple[bool, str]]] = {
    "identifiers-match-hfid": check_identifiers_match_hfid,
    "stable-id-is-a-field": check_stable_id_is_a_field,
    "data-check": check_data_check_reports_every_problem,
    "rekey-identifiers-match-hfid": check_rekey_identifiers_match_hfid,
    "rekey-stable-key-required": check_rekey_stable_key_required,
}


def build_context(workdir: Path) -> dict:
    """Load every artifact a task might produce; checks read what they need."""
    config, error = load_yaml_file(workdir / "config.yml")
    problems, problems_error = load_problem_list(workdir / "precheck.yml")
    schema = yaml.safe_load((DATA / "netbox_schema.yml").read_text())
    change, change_error = None, ""
    if (workdir / "schema.yml").exists():
        change, change_error = load_yaml_file(workdir / "schema.yml")
    base = yaml.safe_load((DATA / "appdb_schema.yml").read_text())
    return {
        "workdir": workdir,
        "config": config,
        "config_error": error,
        "problems": problems,
        "problems_error": problems_error,
        "schema": schema,
        "rekey_schema": overlay_schema(base, change),
        "schema_change_error": change_error,
    }


def run_checks(check_names: list[str], workdir: Path = Path()) -> dict:
    ctx = build_context(workdir)
    entries, passed = [], 0
    for name in check_names:
        try:
            ok, msg = CHECKS[name](ctx)
        except Exception as exc:  # noqa: BLE001 - a crashing check fails, it does not abort the run
            ok, msg = False, f"{name}: Error running check: {exc!r}"
        passed += ok
        entries.append({"name": name, "passed": ok, "message": msg})
    total = len(check_names)
    failed = [e["name"] for e in entries if not e["passed"]]
    return {
        "score": round(passed / total, 4) if total else 0.0,
        "details": f"{passed}/{total} checks passed."
        + (f" Failed: {', '.join(failed)}" if failed else ""),
        "checks": entries,
    }
