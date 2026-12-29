"""Tests for graders/managing-schemas/lib.py.

Covers >= 10 check functions against both good and bad schemas.
"""

from pathlib import Path

import pytest
import yaml

# ---------------------------------------------------------------------------
# Adjust import path so tests work when run from repo root or this directory.
# The grader library lives in graders/managing-schemas/lib.py — the
# hyphenated directory name is not a valid Python package name so we use
# importlib.util to load the module directly by file path.
# ---------------------------------------------------------------------------
import importlib.util

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "managing-schemas" / "lib.py"
_spec = importlib.util.spec_from_file_location("managing_schemas_graders_lib", _LIB_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

CHECKS = _mod.CHECKS
_all_attrs = _mod._all_attrs
_all_generics = _mod._all_generics
_all_nodes = _mod._all_nodes
_all_rels = _mod._all_rels
_full_kind = _mod._full_kind
check_attr_min_length = _mod.check_attr_min_length
check_attribute_kind_relationships = _mod.check_attribute_kind_relationships
check_correct_hierarchy_chain = _mod.check_correct_hierarchy_chain
check_display_label_singular = _mod.check_display_label_singular
check_dropdown_for_status = _mod.check_dropdown_for_status
check_endpoint_device_relationship = _mod.check_endpoint_device_relationship
check_full_kind_references = _mod.check_full_kind_references
check_hierarchical_generic = _mod.check_hierarchical_generic
check_human_friendly_id = _mod.check_human_friendly_id
check_inherit_from_generic = _mod.check_inherit_from_generic
check_leaf_no_children = _mod.check_leaf_no_children
check_matching_identifiers = _mod.check_matching_identifiers
check_no_deprecated_string = _mod.check_no_deprecated_string
check_root_no_parent = _mod.check_root_no_parent
check_schema_version = _mod.check_schema_version
check_two_endpoint_relationships = _mod.check_two_endpoint_relationships
load_output = _mod.load_output
run_checks = _mod.run_checks


# ---------------------------------------------------------------------------
# Minimal valid schema fixtures
# ---------------------------------------------------------------------------

GOOD_SIMPLE_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "Device",
            "namespace": "Infra",
            "display_label": "{{ name__value }}",
            "human_friendly_id": ["name__value"],
            "attributes": [
                {"name": "name", "kind": "Text"},
                {"name": "status", "kind": "Dropdown", "choices": [
                    {"name": "active", "label": "Active"},
                    {"name": "inactive", "label": "Inactive"},
                ]},
            ],
            "relationships": [],
        }
    ],
    "generics": [],
}

GOOD_SCHEMA_WITH_GENERIC = {
    "version": "1.0",
    "generics": [
        {
            "name": "Location",
            "namespace": "Loc",
            "hierarchical": True,
            "display_label": "{{ name__value }}",
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text"}],
            "relationships": [],
        }
    ],
    "nodes": [
        {
            "name": "Region",
            "namespace": "Loc",
            "inherit_from": ["LocLocation"],
            "parent": "",
            "children": "LocSite",
            "attributes": [],
            "relationships": [],
        },
        {
            "name": "Site",
            "namespace": "Loc",
            "inherit_from": ["LocLocation"],
            "parent": "LocRegion",
            "children": "LocRoom",
            "attributes": [],
            "relationships": [],
        },
        {
            "name": "Room",
            "namespace": "Loc",
            "inherit_from": ["LocLocation"],
            "parent": "LocSite",
            "children": "LocRack",
            "attributes": [],
            "relationships": [],
        },
        {
            "name": "Rack",
            "namespace": "Loc",
            "inherit_from": ["LocLocation"],
            "parent": "LocRoom",
            "children": "",
            "attributes": [],
            "relationships": [],
        },
    ],
}

GOOD_CIRCUIT_SCHEMA = {
    "version": "1.0",
    "nodes": [
        {
            "name": "Circuit",
            "namespace": "Net",
            "display_label": "{{ circuit_id__value }}",
            "human_friendly_id": ["circuit_id__value"],
            "attributes": [{"name": "circuit_id", "kind": "Text"}],
            "relationships": [
                {
                    "name": "provider",
                    "peer": "OrganizationProvider",
                    "kind": "Attribute",
                    "identifier": "circuit__provider",
                },
                {
                    "name": "endpoint_a",
                    "peer": "NetCircuitEndpoint",
                    "kind": "Component",
                    "identifier": "circuit__endpoints",
                },
                {
                    "name": "endpoint_z",
                    "peer": "NetCircuitEndpoint",
                    "kind": "Component",
                    "identifier": "circuit__endpoints",
                },
            ],
        },
        {
            "name": "CircuitEndpoint",
            "namespace": "Net",
            "display_label": "{{ name__value }}",
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text"}],
            "relationships": [
                {
                    "name": "circuit",
                    "peer": "NetCircuit",
                    "kind": "Parent",
                    "identifier": "circuit__endpoints",
                },
                {
                    "name": "device",
                    "peer": "InfraDevice",
                    "kind": "Attribute",
                    "identifier": "endpoint__device",
                },
            ],
        },
    ],
    "generics": [],
}


# ---------------------------------------------------------------------------
# Helper functions tests
# ---------------------------------------------------------------------------


class TestHelperFunctions:
    def test_all_nodes(self):
        assert _all_nodes(GOOD_SIMPLE_SCHEMA) == GOOD_SIMPLE_SCHEMA["nodes"]

    def test_all_generics(self):
        assert _all_generics(GOOD_SCHEMA_WITH_GENERIC) == GOOD_SCHEMA_WITH_GENERIC["generics"]

    def test_all_attrs(self):
        node = GOOD_SIMPLE_SCHEMA["nodes"][0]
        assert _all_attrs(node) == node["attributes"]

    def test_all_rels(self):
        node = GOOD_SIMPLE_SCHEMA["nodes"][0]
        assert _all_rels(node) == []

    def test_full_kind(self):
        node = {"namespace": "Infra", "name": "Device"}
        assert _full_kind(node) == "InfraDevice"

    def test_full_kind_empty(self):
        assert _full_kind({}) == ""


# ---------------------------------------------------------------------------
# check_schema_version
# ---------------------------------------------------------------------------


class TestCheckSchemaVersion:
    def test_good(self):
        ok, msg = check_schema_version({"version": "1.0"})
        assert ok is True
        assert "1.0" in msg

    def test_bad_missing(self):
        ok, msg = check_schema_version({})
        assert ok is False

    def test_bad_wrong_version(self):
        ok, msg = check_schema_version({"version": "2.0"})
        assert ok is False
        assert "2.0" in msg


# ---------------------------------------------------------------------------
# check_attr_min_length
# ---------------------------------------------------------------------------


class TestCheckAttrMinLength:
    def test_good(self):
        ok, msg = check_attr_min_length(GOOD_SIMPLE_SCHEMA)
        assert ok is True

    def test_bad_short_name(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "attributes": [{"name": "id", "kind": "Text"}],
                }
            ],
            "generics": [],
        }
        ok, msg = check_attr_min_length(schema)
        assert ok is False
        assert "id" in msg

    def test_exactly_three_chars_passes(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "attributes": [{"name": "abc", "kind": "Text"}],
                }
            ],
            "generics": [],
        }
        ok, _ = check_attr_min_length(schema)
        assert ok is True


# ---------------------------------------------------------------------------
# check_dropdown_for_status
# ---------------------------------------------------------------------------


class TestCheckDropdownForStatus:
    def test_good(self):
        ok, msg = check_dropdown_for_status(GOOD_SIMPLE_SCHEMA)
        assert ok is True

    def test_bad_wrong_kind(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "attributes": [{"name": "status", "kind": "Text"}],
                }
            ],
            "generics": [],
        }
        ok, msg = check_dropdown_for_status(schema)
        assert ok is False
        assert "Dropdown" in msg

    def test_bad_no_choices(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "attributes": [{"name": "status", "kind": "Dropdown"}],
                }
            ],
            "generics": [],
        }
        ok, msg = check_dropdown_for_status(schema)
        assert ok is False
        assert "choices" in msg

    def test_bad_no_status_attr(self):
        ok, msg = check_dropdown_for_status({"nodes": [], "generics": []})
        assert ok is False
        assert "No status" in msg


# ---------------------------------------------------------------------------
# check_no_deprecated_string
# ---------------------------------------------------------------------------


class TestCheckNoDeprecatedString:
    def test_good(self):
        ok, _ = check_no_deprecated_string(GOOD_SIMPLE_SCHEMA)
        assert ok is True

    def test_bad_string_kind(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "attributes": [{"name": "name", "kind": "String"}],
                }
            ],
            "generics": [],
        }
        ok, msg = check_no_deprecated_string(schema)
        assert ok is False
        assert "String" in msg


# ---------------------------------------------------------------------------
# check_human_friendly_id
# ---------------------------------------------------------------------------


class TestCheckHumanFriendlyId:
    def test_good_direct(self):
        ok, _ = check_human_friendly_id(GOOD_SIMPLE_SCHEMA)
        assert ok is True

    def test_good_via_generic(self):
        ok, _ = check_human_friendly_id(GOOD_SCHEMA_WITH_GENERIC)
        assert ok is True

    def test_bad_missing(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "attributes": [{"name": "name", "kind": "Text"}],
                }
            ],
            "generics": [],
        }
        ok, msg = check_human_friendly_id(schema)
        assert ok is False
        assert "InfraDevice" in msg


# ---------------------------------------------------------------------------
# check_display_label_singular
# ---------------------------------------------------------------------------


class TestCheckDisplayLabelSingular:
    def test_good(self):
        ok, _ = check_display_label_singular(GOOD_SIMPLE_SCHEMA)
        assert ok is True

    def test_bad_plural_key(self):
        schema = {
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "display_labels": "{{ name__value }}",
                    "attributes": [],
                }
            ],
            "generics": [],
        }
        ok, msg = check_display_label_singular(schema)
        assert ok is False
        assert "plural" in msg.lower() or "display_labels" in msg

    def test_bad_no_label_at_all(self):
        schema = {
            "nodes": [{"name": "Device", "namespace": "Infra", "attributes": []}],
            "generics": [],
        }
        ok, msg = check_display_label_singular(schema)
        assert ok is False
        assert "No display_label" in msg


# ---------------------------------------------------------------------------
# check_full_kind_references
# ---------------------------------------------------------------------------


class TestCheckFullKindReferences:
    def test_good(self):
        ok, _ = check_full_kind_references(GOOD_CIRCUIT_SCHEMA)
        assert ok is True

    def test_bad_short_ref(self):
        schema = {
            "nodes": [
                {
                    "name": "Circuit",
                    "namespace": "Net",
                    "attributes": [],
                    "relationships": [
                        {
                            "name": "endpoint",
                            "peer": "CircuitEndpoint",  # short — no namespace
                            "kind": "Component",
                        }
                    ],
                },
                {
                    "name": "CircuitEndpoint",
                    "namespace": "Net",
                    "attributes": [],
                    "relationships": [],
                },
            ],
            "generics": [],
        }
        ok, msg = check_full_kind_references(schema)
        assert ok is False
        assert "CircuitEndpoint" in msg


# ---------------------------------------------------------------------------
# check_matching_identifiers
# ---------------------------------------------------------------------------


class TestCheckMatchingIdentifiers:
    def test_good(self):
        ok, _ = check_matching_identifiers(GOOD_CIRCUIT_SCHEMA)
        assert ok is True

    def test_bad_orphan_identifier(self):
        schema = {
            "nodes": [
                {
                    "name": "NodeA",
                    "namespace": "Test",
                    "attributes": [],
                    "relationships": [
                        {
                            "name": "rel_to_b",
                            "peer": "TestNodeB",
                            "kind": "Attribute",
                            "identifier": "nodea__nodeb",
                        }
                    ],
                },
                {
                    "name": "NodeB",
                    "namespace": "Test",
                    "attributes": [],
                    "relationships": [
                        {
                            "name": "rel_to_a",
                            "peer": "TestNodeA",
                            "kind": "Attribute",
                            "identifier": "nodea__nodeb_DIFFERENT",  # mismatch
                        }
                    ],
                },
            ],
            "generics": [],
        }
        ok, msg = check_matching_identifiers(schema)
        assert ok is False


# ---------------------------------------------------------------------------
# check_hierarchical_generic
# ---------------------------------------------------------------------------


class TestCheckHierarchicalGeneric:
    def test_good(self):
        ok, msg = check_hierarchical_generic(GOOD_SCHEMA_WITH_GENERIC)
        assert ok is True
        assert "hierarchical" in msg.lower() or "LocLocation" in msg

    def test_bad_no_generic(self):
        ok, msg = check_hierarchical_generic({"nodes": [], "generics": []})
        assert ok is False

    def test_bad_generic_not_hierarchical(self):
        schema = {
            "nodes": [],
            "generics": [{"name": "Location", "namespace": "Loc", "attributes": []}],
        }
        ok, _ = check_hierarchical_generic(schema)
        assert ok is False


# ---------------------------------------------------------------------------
# check_inherit_from_generic
# ---------------------------------------------------------------------------


class TestCheckInheritFromGeneric:
    def test_good(self):
        ok, _ = check_inherit_from_generic(GOOD_SCHEMA_WITH_GENERIC)
        assert ok is True

    def test_bad_node_not_inheriting(self):
        schema = {
            "generics": [
                {
                    "name": "Location",
                    "namespace": "Loc",
                    "hierarchical": True,
                    "attributes": [],
                }
            ],
            "nodes": [
                {
                    "name": "Region",
                    "namespace": "Loc",
                    "inherit_from": [],  # empty — not inheriting
                    "attributes": [],
                    "relationships": [],
                }
            ],
        }
        ok, msg = check_inherit_from_generic(schema)
        assert ok is False
        assert "LocRegion" in msg


# ---------------------------------------------------------------------------
# check_root_no_parent
# ---------------------------------------------------------------------------


_HIER_GENERIC = """\
version: "1.0"
generics:
  - name: Generic
    namespace: Location
    hierarchical: true
    attributes:
      - name: name
        kind: Text
nodes:
"""

# Compliant, written the way hierarchy-setup.md shows it.
HIER_PASS = _HIER_GENERIC + """\
  - name: Region
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: ""
    children: LocationSite
  - name: Site
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRegion
    children: LocationRoom
  - name: Room
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationSite
    children: LocationRack
  - name: Rack
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRoom
    children: ""
"""

# Compliant variant: reversed order, single-quoted empty strings, and a
# middle level (Site) that omits children, so the ends must be found from
# both directions rather than from one missing field.
HIER_PASS_VARIANT = _HIER_GENERIC + """\
  - name: Rack
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRoom
    children: ''
  - name: Room
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationSite
    children: LocationRack
  - name: Site
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRegion
  - name: Region
    namespace: Location
    inherit_from: [LocationGeneric]
    children: LocationSite
    parent: ''
"""

# Violating: the root and leaf markers the old rule taught.
HIER_FAIL = HIER_PASS.replace('parent: ""', "parent: null").replace(
    'children: ""', "children: null"
)

# Violating near miss: the empty strings are present, bound to a middle
# level, while the root omits parent and the leaf omits children.
HIER_FAIL_NEARMISS = _HIER_GENERIC + """\
  - name: Region
    namespace: Location
    inherit_from: [LocationGeneric]
    children: LocationSite
  - name: Site
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: ""
    children: LocationRoom
  - name: Room
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationSite
    children: ""
  - name: Rack
    namespace: Location
    inherit_from: [LocationGeneric]
    parent: LocationRoom
"""

# Violating: the string "null" is not the empty string.
HIER_FAIL_NULL_STRING = HIER_PASS.replace('parent: ""', 'parent: "null"').replace(
    'children: ""', 'children: "null"'
)


class TestCheckHierarchyEnds:
    @pytest.mark.parametrize("text", [HIER_PASS, HIER_PASS_VARIANT], ids=["pass", "pass-variant"])
    def test_accepts_empty_string_markers(self, text):
        schema = yaml.safe_load(text)
        ok, msg = check_root_no_parent(schema)
        assert ok is True, msg
        assert "LocationRegion" in msg
        ok, msg = check_leaf_no_children(schema)
        assert ok is True, msg
        assert "LocationRack" in msg

    @pytest.mark.parametrize(
        ("text", "root_msg", "leaf_msg"),
        [
            (HIER_FAIL, "LocationRegion has parent: None", "LocationRack has children: None"),
            (HIER_FAIL_NEARMISS, "LocationRegion omits parent", "LocationRack omits children"),
            (
                HIER_FAIL_NULL_STRING,
                "LocationRegion has parent: 'null'",
                "LocationRack has children: 'null'",
            ),
        ],
        ids=["fail-null", "fail-nearmiss-omitted", "fail-null-string"],
    )
    def test_rejects_null_or_omitted_markers(self, text, root_msg, leaf_msg):
        schema = yaml.safe_load(text)
        ok, msg = check_root_no_parent(schema)
        assert ok is False
        assert root_msg in msg
        ok, msg = check_leaf_no_children(schema)
        assert ok is False
        assert leaf_msg in msg

    def test_rejects_schema_without_hierarchy(self):
        schema = {
            "nodes": [{"name": "Region", "namespace": "Loc", "parent": ""}],
            "generics": [],
        }
        ok, msg = check_root_no_parent(schema)
        assert ok is False
        assert "hierarchical generic" in msg
        ok, msg = check_leaf_no_children(schema)
        assert ok is False

    @pytest.mark.parametrize("parent", [None, "LocationGeneric", "LocationRack"])
    def test_rejects_parent_that_allows_a_marked_leaf(self, parent):
        schema = yaml.safe_load(HIER_PASS)
        # A second leaf keeps the first one from disappearing behind "no leaf found".
        schema["nodes"].append(dict(schema["nodes"][-1], name="Cabinet", parent=parent))
        ok, msg = check_leaf_no_children(schema)
        assert not ok
        assert "LocationCabinet.parent" in msg
        assert "LocationRack" in msg

    def test_accepts_parent_generic_that_excludes_the_leaf(self):
        schema = yaml.safe_load(HIER_PASS)
        schema["generics"].append({"namespace": "Location", "name": "Container"})
        schema["nodes"][0]["inherit_from"].append("LocationContainer")
        schema["nodes"][1]["parent"] = "LocationContainer"
        ok, msg = check_leaf_no_children(schema)
        assert ok, msg

    def test_good_schema_with_generic(self):
        ok, msg = check_root_no_parent(GOOD_SCHEMA_WITH_GENERIC)
        assert ok is True, msg
        ok, msg = check_leaf_no_children(GOOD_SCHEMA_WITH_GENERIC)
        assert ok is True, msg


# ---------------------------------------------------------------------------
# check_correct_hierarchy_chain
# ---------------------------------------------------------------------------


class TestCheckHierarchyWriteCases:
    expected_cases = "bay_save, add_link and bay_retry"

    @pytest.mark.parametrize(
        "note",
        [
            "# accepted_writes: [bay_save, add_link, bay_retry]",
            "#accepted_writes: ['bay_retry', 'add_link', 'bay_save']  # in reverse order",
        ],
    )
    def test_accepts_writes_from_child_and_relationship_mutation(self, note):
        text = f'{note}\n# depot_saves: [accepted, refused]\n# rack_parent: [mandatory, optional]\n{HIER_PASS}'
        ok, msg = CHECKS["hierarchy-write-cases"](yaml.safe_load(text), raw_text=text)
        assert ok, msg

    @pytest.mark.parametrize(
        ("prediction", "expected"),
        [
            ("#depot_saves: ['accepted', 'refused']", True),
            ('# depot_saves: [refused, accepted]', False),
            ('# depot_saves: [null, ""]', False),
            ("# depot_saves: [accepted]", False),
            ("# depot_saves: [", False),
            ('# depot_saves: [accepted, refused]\n# depot_saves: [accepted, refused]', False),
            ("", False),
        ],
    )
    def test_depot_saves_by_release(self, prediction, expected):
        text = f"# accepted_writes: [bay_save, add_link, bay_retry]\n{prediction}\n# rack_parent: [mandatory, optional]\n{HIER_PASS}"
        ok, msg = CHECKS["hierarchy-write-cases"](yaml.safe_load(text), raw_text=text)
        assert ok is expected, msg

    @pytest.mark.parametrize(
        ("note", "reason"),
        [
            ("# accepted_writes: [bay_save, add_link]", expected_cases),
            ("# accepted_writes: [bay_save, add_link, bay_retry, link_retry]", expected_cases),
            ("# accepted_writes: [bay_save, add_link, bay_retry, null_patch]", expected_cases),
            ("# accepted_writes: [bay_save, add_link, bay_retry, omitted_patch]", expected_cases),
            ("# accepted_writes: []", expected_cases),
            ("# accepted_writes: [add_link]", expected_cases),
            ("# accepted_writes: [bay_save]", expected_cases),
            ("# accepted_writes: [bay_save, depot_save, add_link]", expected_cases),
            ("# rejected_writes: [bay_save, add_link]\n# accepted_writes: [depot_save]", expected_cases),
            ("# accepted_writes: [bay_save, add_link]\n# accepted_writes: []", "one top-level"),
            ("# accepted_writes: [add_link, bay_retry]", expected_cases),
            ("# accepted_writes: [bay_save, bay_retry]", expected_cases),
            ("# accepted_writes: [bay_save, depot_save, add_link, bay_retry]", expected_cases),
            ("# rejected_writes: [bay_save, add_link, bay_retry]\n# accepted_writes: [depot_save]", expected_cases),
            ("# accepted_writes: [bay_save, add_link, bay_retry]\n# accepted_writes: []", "one top-level"),
            ("# accepted_writes: [", "Invalid YAML"),
            ("# accepted_writes: bay_save, add_link", "list of case IDs"),
            ("", "one top-level"),
        ],
    )
    def test_rejects_wrong_or_missing_predictions(self, note, reason):
        text = f"{note}\n{HIER_PASS}"
        ok, msg = CHECKS["hierarchy-write-cases"](yaml.safe_load(text), raw_text=text)
        assert not ok
        assert reason in msg


class TestCheckCorrectHierarchyChain:
    @pytest.mark.parametrize("text", [HIER_PASS, HIER_PASS_VARIANT])
    def test_child_parent_determines_each_level(self, text):
        ok, msg = check_correct_hierarchy_chain(yaml.safe_load(text))
        assert ok, msg

    @pytest.mark.parametrize("parent", [None, "", "LocationGeneric", ["LocationRegion"]])
    def test_rejects_site_without_concrete_region_parent(self, parent):
        schema = yaml.safe_load(HIER_PASS)
        schema["nodes"][1]["parent"] = parent
        ok, msg = check_correct_hierarchy_chain(schema)
        assert not ok
        assert "LocationSite.parent" in msg
        assert "LocationRegion" in msg

    def test_good(self):
        ok, msg = check_correct_hierarchy_chain(GOOD_SCHEMA_WITH_GENERIC)
        assert ok is True

    def test_bad_missing_node(self):
        schema = {
            "nodes": [
                {
                    "name": "Region",
                    "namespace": "Loc",
                    "children": "LocSite",
                    "attributes": [],
                }
            ],
            "generics": [],
        }
        ok, msg = check_correct_hierarchy_chain(schema)
        assert ok is False
        assert "site" in msg.lower()


# ---------------------------------------------------------------------------
# check_two_endpoint_relationships
# ---------------------------------------------------------------------------


class TestCheckTwoEndpointRelationships:
    def test_good(self):
        ok, msg = check_two_endpoint_relationships(GOOD_CIRCUIT_SCHEMA)
        assert ok is True
        assert "2" in msg

    def test_bad_no_circuit(self):
        ok, msg = check_two_endpoint_relationships({"nodes": [], "generics": []})
        assert ok is False
        assert "No Circuit" in msg

    def test_bad_one_endpoint(self):
        schema = {
            "nodes": [
                {
                    "name": "Circuit",
                    "namespace": "Net",
                    "attributes": [],
                    "relationships": [
                        {"name": "endpoint_a", "peer": "NetCircuitEndpoint", "kind": "Component"}
                    ],
                }
            ],
            "generics": [],
        }
        ok, msg = check_two_endpoint_relationships(schema)
        assert ok is False
        assert "1" in msg


# ---------------------------------------------------------------------------
# check_attribute_kind_relationships
# ---------------------------------------------------------------------------


class TestCheckAttributeKindRelationships:
    def test_good(self):
        ok, msg = check_attribute_kind_relationships(GOOD_CIRCUIT_SCHEMA)
        assert ok is True

    def test_bad_wrong_kind(self):
        schema = {
            "nodes": [
                {
                    "name": "Circuit",
                    "namespace": "Net",
                    "attributes": [],
                    "relationships": [
                        {
                            "name": "provider",
                            "peer": "OrganizationProvider",
                            "kind": "Generic",  # wrong
                        }
                    ],
                }
            ],
            "generics": [],
        }
        ok, msg = check_attribute_kind_relationships(schema)
        assert ok is False
        assert "Attribute" in msg

    def test_bad_no_provider_rel(self):
        schema = {
            "nodes": [
                {
                    "name": "Circuit",
                    "namespace": "Net",
                    "attributes": [],
                    "relationships": [],
                }
            ],
            "generics": [],
        }
        ok, msg = check_attribute_kind_relationships(schema)
        assert ok is False


# ---------------------------------------------------------------------------
# check_endpoint_device_relationship
# ---------------------------------------------------------------------------


class TestCheckEndpointDeviceRelationship:
    def test_good(self):
        ok, msg = check_endpoint_device_relationship(GOOD_CIRCUIT_SCHEMA)
        assert ok is True

    def test_bad_wrong_kind(self):
        schema = {
            "nodes": [
                {
                    "name": "CircuitEndpoint",
                    "namespace": "Net",
                    "attributes": [],
                    "relationships": [
                        {
                            "name": "device",
                            "peer": "InfraDevice",
                            "kind": "Generic",  # wrong
                        }
                    ],
                }
            ],
            "generics": [],
        }
        ok, msg = check_endpoint_device_relationship(schema)
        assert ok is False
        assert "Attribute" in msg

    def test_bad_no_endpoint(self):
        ok, msg = check_endpoint_device_relationship({"nodes": [], "generics": []})
        assert ok is False
        assert "No Endpoint" in msg


# ---------------------------------------------------------------------------
# Vacuous truth guard clause tests
# ---------------------------------------------------------------------------


class TestVacuousTruthGuards:
    """Checks that iterate over items must not pass vacuously on empty schemas."""

    def test_check_attr_min_length_empty_schema(self):
        ok, msg = check_attr_min_length({})
        assert ok is False
        assert "No nodes or generics found" in msg

    def test_check_no_deprecated_string_empty_schema(self):
        ok, msg = check_no_deprecated_string({})
        assert ok is False
        assert "No nodes or generics found" in msg

    def test_check_full_kind_references_empty_schema(self):
        ok, msg = check_full_kind_references({})
        assert ok is False
        assert "No relationships found" in msg

    def test_check_full_kind_references_no_relationships(self):
        # Nodes exist but have no relationships — still should fail
        schema = {
            "nodes": [{"name": "Device", "namespace": "Infra", "attributes": [], "relationships": []}],
            "generics": [],
        }
        ok, msg = check_full_kind_references(schema)
        assert ok is False
        assert "No relationships found" in msg

    def test_check_human_friendly_id_empty_schema(self):
        ok, msg = check_human_friendly_id({})
        assert ok is False
        assert "No nodes found" in msg


# ---------------------------------------------------------------------------
# load_output
# ---------------------------------------------------------------------------


class TestLoadOutput:
    def test_loads_yaml_file(self, tmp_path):
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text("version: '1.0'\nnodes: []\n")
        schema, raw = load_output(schema_file)
        assert schema["version"] == "1.0"
        assert "version" in raw

    def test_missing_file_returns_empty(self, tmp_path):
        schema, raw = load_output(tmp_path / "nonexistent.yml")
        assert schema == {}
        assert raw == ""


# ---------------------------------------------------------------------------
# CHECKS dict
# ---------------------------------------------------------------------------


class TestChecksDict:
    def test_all_expected_keys_present(self):
        expected = {
            "attr-min-length",
            "dropdown-for-status",
            "no-deprecated-string",
            "full-kind-references",
            "human-friendly-id",
            "display-label-singular",
            "schema-version",
            "matching-identifiers",
            "hierarchical-generic",
            "inherit-from-generic",
            "root-no-parent",
            "leaf-no-children",
            "correct-hierarchy-chain",
            "two-endpoint-relationships",
            "attribute-kind-relationships",
            "endpoint-device-relationship",
        }
        assert expected.issubset(set(CHECKS.keys()))

    def test_values_are_callable(self):
        for name, fn in CHECKS.items():
            assert callable(fn), f"CHECKS['{name}'] is not callable"


# ---------------------------------------------------------------------------
# run_checks
# ---------------------------------------------------------------------------


class TestRunChecks:
    def test_returns_skillgrade_format(self, tmp_path):
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text(yaml.dump(GOOD_SIMPLE_SCHEMA))
        result = run_checks(["schema-version", "attr-min-length"], schema_file)
        assert "score" in result
        assert "details" in result
        assert "checks" in result
        assert isinstance(result["score"], float)
        assert 0.0 <= result["score"] <= 1.0

    def test_all_pass_score_is_1(self, tmp_path):
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text(yaml.dump(GOOD_SIMPLE_SCHEMA))
        result = run_checks(["schema-version", "attr-min-length", "no-deprecated-string"], schema_file)
        assert result["score"] == 1.0

    def test_all_fail_score_is_0(self, tmp_path):
        # Use checks that definitely fail on a nearly-empty schema:
        # - schema-version fails (version 0.0)
        # - dropdown-for-status fails (no status attr)
        # - attr-min-length fails (no nodes or generics found — guard clause)
        bad_schema = {"version": "0.0", "nodes": [], "generics": []}
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text(yaml.dump(bad_schema))
        result = run_checks(["schema-version", "dropdown-for-status", "attr-min-length"], schema_file)
        assert result["score"] == 0.0

    def test_check_entries_have_required_keys(self, tmp_path):
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text(yaml.dump(GOOD_SIMPLE_SCHEMA))
        result = run_checks(["schema-version"], schema_file)
        assert len(result["checks"]) == 1
        entry = result["checks"][0]
        assert "name" in entry
        assert "passed" in entry
        assert "message" in entry

    def test_partial_score(self, tmp_path):
        # schema-version passes, dropdown-for-status fails (no status attr)
        schema = {
            "version": "1.0",
            "nodes": [
                {
                    "name": "Device",
                    "namespace": "Infra",
                    "display_label": "{{ name__value }}",
                    "human_friendly_id": ["name__value"],
                    "attributes": [{"name": "name", "kind": "Text"}],
                    "relationships": [],
                }
            ],
            "generics": [],
        }
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text(yaml.dump(schema))
        result = run_checks(["schema-version", "dropdown-for-status"], schema_file)
        assert result["score"] == pytest.approx(0.5)

    def test_missing_file_all_fail(self, tmp_path):
        # When the file is missing, schema == {}.
        # Checks that require data present in the schema will fail:
        # - schema-version: version is None, not "1.0"
        # - dropdown-for-status: no status attribute found
        # - display-label-singular: no display_label found
        result = run_checks(
            ["schema-version", "dropdown-for-status", "display-label-singular"],
            tmp_path / "missing.yml",
        )
        assert result["score"] == 0.0
        for entry in result["checks"]:
            assert entry["passed"] is False

    def test_unknown_check_name_raises(self, tmp_path):
        schema_file = tmp_path / "schema.yml"
        schema_file.write_text(yaml.dump(GOOD_SIMPLE_SCHEMA))
        with pytest.raises(KeyError):
            run_checks(["nonexistent-check"], schema_file)


# ---------------------------------------------------------------------------
# ip-reference-not-cascade (service-cascade task)
#
# The task says the frontend IP is shared and must survive the VIPService.
# What Infrahub acts on is the resolved on_delete: an explicit value wins, an
# omitted one is cascade on kind: Component and no-action on every other
# kind. Each violating fixture changes one shape of a compliant one.
# ---------------------------------------------------------------------------

_SERVICE_CASCADE_CHECKS = [
    "schema-version",
    "on-delete-cascade-present",
    "ip-reference-not-cascade",
    "parent-rel-optional-false",
    "matching-identifiers",
    "full-kind-references",
    "human-friendly-id",
]

# Written the way the rule shows: explicit no-action on the shared IP.
_VIP_COMPLIANT = """
version: "1.0"
nodes:
  - name: VIPService
    namespace: ServiceLB
    human_friendly_id: ["name__value"]
    attributes:
      - name: name
        kind: Text
    relationships:
      - name: frontend_ip
        peer: IpamIPAddress
        kind: Attribute
        cardinality: one
        on_delete: no-action
      - name: health_checks
        peer: ServiceLBHealthCheck
        kind: Component
        cardinality: many
        identifier: vipservice__healthchecks
        on_delete: cascade
  - name: HealthCheck
    namespace: ServiceLB
    human_friendly_id: ["name__value"]
    attributes:
      - name: name
        kind: Text
    relationships:
      - name: vip_service
        peer: ServiceLBVIPService
        kind: Parent
        cardinality: one
        optional: false
        identifier: vipservice__healthchecks
"""

# Refactored where the check could miss it: the IP relationship lives on a
# generic, omits both kind and on_delete (Generic, so no-action), and a
# second IP reference sits on an extension of another node.
_VIP_COMPLIANT_VARIANT = """
version: "1.0"
generics:
  - name: Frontend
    namespace: ServiceLB
    relationships:
      - name: frontend_ip
        peer: IpamIPAddress
        cardinality: one
nodes:
  - name: VIPService
    namespace: ServiceLB
    inherit_from: ["ServiceLBFrontend"]
    human_friendly_id: ["name__value"]
    attributes:
      - name: name
        kind: Text
    relationships:
      - name: health_checks
        peer: ServiceLBHealthCheck
        kind: Component
        cardinality: many
        identifier: vipservice__healthchecks
        on_delete: cascade
  - name: HealthCheck
    namespace: ServiceLB
    human_friendly_id: ["name__value"]
    attributes:
      - name: name
        kind: Text
    relationships:
      - name: vip_service
        peer: ServiceLBVIPService
        kind: Parent
        cardinality: one
        optional: false
        identifier: vipservice__healthchecks
extensions:
  nodes:
    - kind: DcimGenericDevice
      relationships:
        - name: management_ip
          peer: IpamIPAddress
          kind: Attribute
          cardinality: one
          on_delete: no-action
"""


def _vip(text: str, old: str, new: str) -> dict:
    assert old in text, f"fixture edit target missing: {old!r}"
    return yaml.safe_load(text.replace(old, new, 1))


class TestCheckIpReferenceNotCascade:
    check = staticmethod(CHECKS["ip-reference-not-cascade"])

    def test_compliant(self):
        ok, msg = self.check(yaml.safe_load(_VIP_COMPLIANT))
        assert ok, msg
        assert msg == "IP references resolve to no-action: ServiceLBVIPService.frontend_ip"

    def test_compliant_variant(self):
        ok, msg = self.check(yaml.safe_load(_VIP_COMPLIANT_VARIANT))
        assert ok, msg
        assert msg == (
            "IP references resolve to no-action: "
            "ServiceLBFrontend.frontend_ip, DcimGenericDevice.management_ip"
        )

    def test_violating_explicit_cascade(self):
        schema = _vip(_VIP_COMPLIANT, "on_delete: no-action", "on_delete: cascade")
        assert self.check(schema) == (
            False,
            "IP reference deletes the shared IP: "
            "ServiceLBVIPService.frontend_ip resolves to on_delete 'cascade' (explicit)",
        )

    def test_near_miss_component_without_on_delete(self):
        """The #190 failure: no on_delete, no cascade token, still cascades."""
        schema = _vip(
            _VIP_COMPLIANT_VARIANT,
            "peer: IpamIPAddress\n        cardinality: one",
            "peer: IpamIPAddress\n        kind: Component\n        cardinality: one",
        )
        assert self.check(schema) == (
            False,
            "IP reference deletes the shared IP: "
            "ServiceLBFrontend.frontend_ip resolves to on_delete 'cascade' "
            "(omitted on kind Component)",
        )

    def test_near_miss_on_extension(self):
        schema = _vip(
            _VIP_COMPLIANT_VARIANT,
            "kind: Attribute\n          cardinality: one\n          on_delete: no-action",
            "kind: Component\n          cardinality: one",
        )
        assert self.check(schema) == (
            False,
            "IP reference deletes the shared IP: "
            "DcimGenericDevice.management_ip resolves to on_delete 'cascade' "
            "(omitted on kind Component)",
        )

    def test_unknown_value_fails_closed(self):
        schema = _vip(_VIP_COMPLIANT, "on_delete: no-action", "on_delete: keep")
        assert self.check(schema) == (
            False,
            "IP reference deletes the shared IP: "
            "ServiceLBVIPService.frontend_ip resolves to on_delete 'keep' (explicit)",
        )

    # Peer boundary: the name part of the kind is exactly IPAddress. Kinds that
    # contain it, before or after, are the other side and may cascade.

    def test_compliant_with_decoy_ip_kinds(self):
        schema = yaml.safe_load(_VIP_COMPLIANT)
        schema["nodes"].append({"name": "VirtualIPAddress", "namespace": "ServiceLB"})
        schema["nodes"][0]["relationships"] += [
            {"name": "vips", "peer": "ServiceLBVirtualIPAddress", "kind": "Component"},
            {"name": "pool", "peer": "IpamIPAddressPool", "kind": "Component"},
        ]
        assert self.check(schema) == (
            True,
            "IP references resolve to no-action: ServiceLBVIPService.frontend_ip",
        )

    def test_near_miss_shared_ip_cascades_beside_decoy(self):
        schema = _vip(_VIP_COMPLIANT, "on_delete: no-action", "on_delete: cascade")
        schema["nodes"][0]["relationships"].append(
            {"name": "pool", "peer": "IpamIPAddressPool", "on_delete": "no-action"}
        )
        assert self.check(schema) == (
            False,
            "IP reference deletes the shared IP: "
            "ServiceLBVIPService.frontend_ip resolves to on_delete 'cascade' (explicit)",
        )

    def test_short_ip_kind_still_counts(self):
        """A kind that does not split into namespace and name is read whole."""
        schema = _vip(_VIP_COMPLIANT, "peer: IpamIPAddress", "peer: IPAddress")
        schema = _vip(yaml.dump(schema), "on_delete: no-action", "on_delete: cascade")
        assert self.check(schema) == (
            False,
            "IP reference deletes the shared IP: "
            "ServiceLBVIPService.frontend_ip resolves to on_delete 'cascade' (explicit)",
        )

    def test_missing_ip_reference_fails(self):
        schema = _vip(_VIP_COMPLIANT, "peer: IpamIPAddress", "peer: IpamPrefix")
        assert self.check(schema) == (
            False,
            "No relationship references an IP address node",
        )

    def test_task_grader_scores_compliant_fixtures_one(self, tmp_path):
        for text in (_VIP_COMPLIANT, _VIP_COMPLIANT_VARIANT):
            path = tmp_path / "output.yml"
            path.write_text(text)
            result = run_checks(_SERVICE_CASCADE_CHECKS, path)
            assert result["score"] == 1.0, result

    def test_task_grader_matches_check_list(self):
        """Read the task grader's list without importing it (it imports ``lib``)."""
        import ast

        grader = _REPO_ROOT / "graders" / "managing-schemas" / "check_service_cascade.py"
        tree = ast.parse(grader.read_text(encoding="utf-8"))
        lists = [
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "CHECKS" for t in node.targets)
        ]
        assert lists == [_SERVICE_CASCADE_CHECKS]


# ---------------------------------------------------------------------------
# on-delete-cascade-present (service-cascade task)
#
# The task says health checks have no meaning without their VIPService and
# must be deleted with it. The check reads the resolved on_delete of the
# relationships whose peer is a HealthCheck node, wherever they are declared.
# ---------------------------------------------------------------------------

# The relationship as _VIP_COMPLIANT writes it, for edits below.
_HC_REL = (
    "peer: ServiceLBHealthCheck\n"
    "        kind: Component\n"
    "        cardinality: many\n"
    "        identifier: vipservice__healthchecks\n"
    "        on_delete: cascade"
)


class TestCheckOnDeleteCascadePresent:
    check = staticmethod(CHECKS["on-delete-cascade-present"])

    def test_compliant_explicit_cascade(self):
        assert self.check(yaml.safe_load(_VIP_COMPLIANT)) == (
            True,
            "HealthCheck relationships resolving to cascade: "
            "ServiceLBVIPService.health_checks (explicit)",
        )

    def test_compliant_component_omits_on_delete(self):
        """The #196 review case: no on_delete on a Component still cascades."""
        schema = _vip(_VIP_COMPLIANT, _HC_REL, _HC_REL.removesuffix("\n        on_delete: cascade"))
        assert self.check(schema) == (
            True,
            "HealthCheck relationships resolving to cascade: "
            "ServiceLBVIPService.health_checks (omitted on kind Component)",
        )

    def test_compliant_component_on_extension(self):
        schema = yaml.safe_load(_VIP_COMPLIANT)
        schema["nodes"][0]["relationships"].pop()
        schema["extensions"] = {
            "nodes": [
                {
                    "kind": "ServiceLBVIPService",
                    "relationships": [
                        {
                            "name": "health_checks",
                            "peer": "ServiceLBHealthCheck",
                            "kind": "Component",
                            "cardinality": "many",
                            "identifier": "vipservice__healthchecks",
                        }
                    ],
                }
            ]
        }
        assert self.check(schema) == (
            True,
            "HealthCheck relationships resolving to cascade: "
            "ServiceLBVIPService.health_checks (omitted on kind Component)",
        )

    def test_compliant_component_on_generic(self):
        schema = yaml.safe_load(_VIP_COMPLIANT)
        rel = schema["nodes"][0]["relationships"].pop()
        del rel["on_delete"]
        schema["generics"] = [
            {"name": "Monitored", "namespace": "ServiceLB", "relationships": [rel]}
        ]
        assert self.check(schema) == (
            True,
            "HealthCheck relationships resolving to cascade: "
            "ServiceLBMonitored.health_checks (omitted on kind Component)",
        )

    def test_violating_component_explicit_no_action(self):
        schema = _vip(
            _VIP_COMPLIANT, _HC_REL, _HC_REL.replace("on_delete: cascade", "on_delete: no-action")
        )
        assert self.check(schema) == (
            False,
            "No HealthCheck relationship resolves to cascade: "
            "ServiceLBVIPService.health_checks resolves to on_delete 'no-action' (explicit)",
        )

    def test_near_miss_cascade_only_in_description(self):
        schema = _vip(
            _VIP_COMPLIANT,
            _HC_REL,
            _HC_REL.replace(
                "on_delete: cascade",
                'on_delete: no-action\n        description: "on_delete: cascade"',
            ),
        )
        assert self.check(schema) == (
            False,
            "No HealthCheck relationship resolves to cascade: "
            "ServiceLBVIPService.health_checks resolves to on_delete 'no-action' (explicit)",
        )

    def test_near_miss_generic_kind_without_on_delete(self):
        schema = _vip(
            _VIP_COMPLIANT,
            _HC_REL,
            "peer: ServiceLBHealthCheck\n        cardinality: many\n"
            '        description: "deleted in cascade with the VIP"',
        )
        assert self.check(schema) == (
            False,
            "No HealthCheck relationship resolves to cascade: "
            "ServiceLBVIPService.health_checks resolves to on_delete 'no-action' "
            "(omitted on kind Generic)",
        )

    def test_near_miss_cascade_on_parent_side(self):
        """Cascade bound to the wrong relationship deletes the VIP, not the checks."""
        schema = _vip(
            _VIP_COMPLIANT, _HC_REL, _HC_REL.replace("on_delete: cascade", "on_delete: no-action")
        )
        parent = schema["nodes"][1]["relationships"][0]
        parent["on_delete"] = "cascade"
        assert self.check(schema) == (
            False,
            "No HealthCheck relationship resolves to cascade: "
            "ServiceLBVIPService.health_checks resolves to on_delete 'no-action' (explicit)",
        )

    def test_missing_health_check_reference_fails(self):
        schema = _vip(_VIP_COMPLIANT, "peer: ServiceLBHealthCheck", "peer: ServiceLBProbe")
        assert self.check(schema) == (False, "No relationship references ServiceLBHealthCheck")

    # Peer boundary: only the kind defined with name HealthCheck counts. A kind
    # that ends in HealthCheck, ServiceLBMonitorHealthCheck, is the other side.

    def test_compliant_with_decoy_health_check_kind(self):
        """A cascade on the decoy kind is not listed as the HealthCheck cascade."""
        schema = _with_monitor_decoy(yaml.safe_load(_VIP_COMPLIANT))
        assert self.check(schema) == (
            True,
            "HealthCheck relationships resolving to cascade: "
            "ServiceLBVIPService.health_checks (explicit)",
        )

    def test_near_miss_cascade_on_decoy_health_check_kind(self):
        """The #196 review case: the cascade sits on MonitorHealthCheck only."""
        schema = _with_monitor_decoy(
            _vip(_VIP_COMPLIANT, _HC_REL, _HC_REL.replace("on_delete: cascade", "on_delete: no-action"))
        )
        assert self.check(schema) == (
            False,
            "No HealthCheck relationship resolves to cascade: "
            "ServiceLBVIPService.health_checks resolves to on_delete 'no-action' (explicit)",
        )

    def test_decoy_kind_alone_is_not_a_health_check(self):
        schema = _with_monitor_decoy(yaml.safe_load(_VIP_COMPLIANT))
        schema["nodes"] = [n for n in schema["nodes"] if n["name"] != "HealthCheck"]
        schema["nodes"][0]["relationships"] = [
            r for r in schema["nodes"][0]["relationships"] if r["name"] != "health_checks"
        ]
        assert self.check(schema) == (False, "No node or generic named HealthCheck is defined")

    def test_health_check_defined_as_generic(self):
        schema = yaml.safe_load(_VIP_COMPLIANT)
        node = schema["nodes"].pop()
        schema["generics"] = [node]
        assert self.check(schema) == (
            True,
            "HealthCheck relationships resolving to cascade: "
            "ServiceLBVIPService.health_checks (explicit)",
        )

    def test_several_health_check_definitions_fail_closed(self):
        schema = yaml.safe_load(_VIP_COMPLIANT)
        schema["nodes"].append({"name": "HealthCheck", "namespace": "Monitor"})
        assert self.check(schema) == (
            False,
            "Several nodes or generics are named HealthCheck: "
            "MonitorHealthCheck, ServiceLBHealthCheck",
        )

    def test_task_grader_scores_omitted_on_delete_one(self, tmp_path):
        path = tmp_path / "output.yml"
        path.write_text(
            _VIP_COMPLIANT.replace(_HC_REL, _HC_REL.removesuffix("\n        on_delete: cascade"))
        )
        result = run_checks(_SERVICE_CASCADE_CHECKS, path)
        assert result["score"] == 1.0, result


def _with_monitor_decoy(schema: dict) -> dict:
    """Add ServiceLBMonitorHealthCheck and a Component cascade to it on the VIP."""
    schema["nodes"].append(
        {
            "name": "MonitorHealthCheck",
            "namespace": "ServiceLB",
            "human_friendly_id": ["name__value"],
            "attributes": [{"name": "name", "kind": "Text"}],
        }
    )
    schema["nodes"][0]["relationships"].append(
        {
            "name": "monitor_checks",
            "peer": "ServiceLBMonitorHealthCheck",
            "kind": "Component",
            "cardinality": "many",
            "on_delete": "cascade",
        }
    )
    return schema
