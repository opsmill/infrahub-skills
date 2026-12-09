"""Tests for the NetBox live-instance exporter.

Fixtures are trimmed from real responses captured from the public NetBox
demo (demo.netbox.dev), so the shapes here are the shapes NetBox actually
returns rather than a guess at them: choice fields as ``{value, label}``,
related objects as nested documents, and unset fields as ``null``.
"""

import importlib.util
import io
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_SCRIPT = (
    _REPO_ROOT
    / "skills"
    / "infrahub-converting-netbox-device-types"
    / "scripts"
    / "netbox_export_device_types.py"
)

_spec = importlib.util.spec_from_file_location("netbox_export_device_types", _SCRIPT)
_mod = importlib.util.module_from_spec(_spec)
sys.modules["netbox_export_device_types"] = _mod
_spec.loader.exec_module(_mod)

ExportError = _mod.ExportError
NetBoxSource = _mod.NetBoxSource
as_number = _mod.as_number
field = _mod.field
build_document = _mod.build_document
carry_fields = _mod.carry_fields
export = _mod.export
export_tree = _mod.export_tree
is_present = _mod.is_present
main = _mod.main
missing_required = _mod.missing_required
output_path = _mod.output_path
port_mappings = _mod.port_mappings
rear_port_links = _mod.rear_port_links
render_document = _mod.render_document
unwrap = _mod.unwrap
uses_legacy_port_shape = _mod.uses_legacy_port_shape


@pytest.fixture
def typed_token(monkeypatch):
    """Stand in for the user typing a token at the prompt."""
    monkeypatch.setattr(_mod, "prompt_for_token", lambda: "t")


# ---------------------------------------------------------------------------
# Fixtures shaped like real NetBox responses
# ---------------------------------------------------------------------------

# `url` matters: pynetbox only lazy-fetches a record that carries one, so a
# fixture without it cannot reproduce the N+1 that bare getattr caused.
MANUFACTURER = {
    "id": 11,
    "url": "http://127.0.0.1/api/dcim/manufacturers/11/",
    "name": "APC",
    "slug": "apc",
    "description": "",
}

DEVICE_TYPE = {
    "id": 8,
    "manufacturer": MANUFACTURER,
    "model": "AP7901",
    "slug": "ap7901",
    "part_number": "AP7901B",
    "u_height": 1,
    "is_full_depth": False,
    "subdevice_role": None,
    "airflow": None,
    "weight": None,
    "weight_unit": None,
    "front_image": None,
    "rear_image": None,
    "description": "",
    "comments": "",
    "device_count": 15,
}

POWER_PORT = {
    "id": 16,
    "device_type": {"id": 8},
    "name": "Input",
    "label": "",
    "type": None,
    "maximum_draw": None,
    "allocated_draw": None,
    "description": "",
}

POWER_OUTLET = {
    "id": 1,
    "device_type": {"id": 8},
    "name": "Outlet 1",
    "label": "",
    "type": {"value": "nema-5-20r", "label": "NEMA 5-20R"},
    "color": "",
    "power_port": {
        "id": 16,
        "url": "http://127.0.0.1/api/dcim/power-port-templates/16/",
        "name": "Input",
        "description": "",
    },
    "feed_leg": None,
    "description": "",
}

INTERFACE = {
    "id": 40,
    "device_type": {"id": 2},
    "name": "GigabitEthernet1/0/1",
    "label": "",
    "type": {"value": "1000base-t", "label": "1000BASE-T (1GE)"},
    "enabled": True,
    "mgmt_only": False,
    "poe_mode": {"value": "pse", "label": "PSE"},
    "poe_type": None,
    "description": "",
}

REAR_PORT = {
    "id": 70,
    "device_type": {"id": 3},
    "name": "Port 1",
    "label": "",
    "type": {"value": "sc", "label": "SC"},
    "positions": 1,
    "color": "",
    # 4.5's reverse of the front port's rear_ports, as RearPortTemplateSerializer
    # sends it.
    "front_ports": [{"position": 1, "front_port": 90, "front_port_position": 1}],
    "description": "",
}

FRONT_PORT = {
    "id": 90,
    "device_type": {"id": 3},
    "name": "Port 1",
    "label": "",
    "type": {"value": "sc", "label": "SC"},
    "positions": 1,
    "color": "",
    "rear_ports": [{"position": 1, "rear_port": 70, "rear_port_position": 1}],
    "description": "",
}

MODULE_TYPE = {
    "id": 1,
    "manufacturer": {"id": 3, "name": "Juniper", "slug": "juniper"},
    "model": "EX9200-32XS",
    "part_number": "",
    "comments": "32x10GE interfaces",
    "weight": None,
    "weight_unit": None,
}


class FakeSource:
    """A Source serving canned tables, honouring the id filters.

    pynetbox itself does the pagination, so there is none to model here; what
    matters is that the exporter asks for the right things and attributes the
    answers to the right parent.
    """

    def __init__(self, tables):
        self.tables = tables
        self.calls = []

    def records(self, endpoint, **filters):
        self.calls.append((endpoint, filters))
        rows = list(self.tables.get(endpoint, []))
        for key, parent in (
            ("device_type_id", "device_type"),
            ("module_type_id", "module_type"),
        ):
            if key in filters:
                want = set(filters[key])
                rows = [r for r in rows if (r.get(parent) or {}).get("id") in want]
        for key in ("manufacturer", "slug"):
            if key in filters:
                want = set(filters[key])
                rows = [
                    r
                    for r in rows
                    if (r.get(key) if key == "slug" else (r.get("manufacturer") or {}).get("slug"))
                    in want
                ]
        return rows


# ---------------------------------------------------------------------------
# Value reshaping
# ---------------------------------------------------------------------------


def test_choice_fields_unwrap_to_the_bare_value():
    """NetBox sends {value, label}; the library format wants the value."""
    assert unwrap({"value": "nema-5-20r", "label": "NEMA 5-20R"}) == "nema-5-20r"


def test_related_objects_unwrap_to_their_name():
    assert unwrap({"id": 16, "name": "Input", "description": ""}) == "Input"
    assert unwrap(MANUFACTURER) == "APC"


def test_a_plain_value_passes_through_unwrap():
    for value in ("Port 1", 3, True, None):
        assert unwrap(value) == value


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("1.5", 1.5), ("2", 2), (2.0, 2), (3, 3), ("", ""), (None, None)],
)
def test_decimal_strings_become_numbers(raw, expected):
    """NetBox may serialize a DecimalField as a string; YAML would quote it."""
    assert as_number(raw) == expected


def test_booleans_survive_number_coercion():
    """bool is an int subclass, so a naive float() would turn False into 0."""
    assert as_number(True) is True
    assert as_number(False) is False


def test_absent_values_are_omitted_but_false_and_zero_are_kept():
    assert not is_present(None)
    assert not is_present("")
    assert not is_present("   ")
    assert not is_present([])
    assert is_present(False)  # is_full_depth: false is meaningful
    assert is_present(0)  # u_height: 0 is meaningful


def test_carry_fields_keeps_declared_order():
    carried = carry_fields(DEVICE_TYPE, ("model", "manufacturer", "slug"))
    assert list(carried) == ["model", "manufacturer", "slug"]


def test_carry_fields_drops_nulls_and_empty_strings():
    carried = carry_fields(DEVICE_TYPE, _mod.DEVICE_TYPE_FIELDS)
    assert "airflow" not in carried
    assert "description" not in carried
    assert carried["is_full_depth"] is False


# ---------------------------------------------------------------------------
# Port mappings
# ---------------------------------------------------------------------------


def test_port_mappings_resolve_primary_keys_to_names():
    mappings = port_mappings([FRONT_PORT], [REAR_PORT])

    assert mappings == [
        {
            "front_port": "Port 1",
            "front_port_position": 1,
            "rear_port": "Port 1",
            "rear_port_position": 1,
        }
    ]


def test_a_mapping_to_an_unknown_rear_port_is_dropped_not_guessed():
    orphan = {**FRONT_PORT, "rear_ports": [{"position": 1, "rear_port": 999}]}

    assert port_mappings([orphan], [REAR_PORT]) == []


def test_no_mappings_when_nothing_is_wired():
    assert port_mappings([{**FRONT_PORT, "rear_ports": []}], [REAR_PORT]) == []


# NetBox 4.5 replaced FrontPortTemplate.rear_port / rear_port_position with a
# rear_ports list of mappings, and gave front ports their own `positions`.
# Reading only the newer shape drops every mapping on 4.4 and earlier in
# silence: the field is absent, so the export claims nothing was wired.
LEGACY_FRONT_PORT = {
    "id": 90,
    "device_type": {"id": 3},
    "name": "Port 1",
    "label": "",
    "type": {"value": "sc", "label": "SC"},
    "color": "",
    "rear_port": 70,
    "rear_port_position": 2,
    "description": "",
}


def test_port_mappings_read_the_pre_4_5_singular_shape():
    mappings = port_mappings([LEGACY_FRONT_PORT], [REAR_PORT])

    assert mappings == [
        {
            "front_port": "Port 1",
            "front_port_position": 1,
            "rear_port": "Port 1",
            "rear_port_position": 2,
        }
    ]


def test_the_two_front_port_shapes_are_told_apart_by_shape_not_by_version():
    assert uses_legacy_port_shape([LEGACY_FRONT_PORT])
    assert not uses_legacy_port_shape([FRONT_PORT])
    assert not uses_legacy_port_shape([{**FRONT_PORT, "rear_ports": []}])


def test_a_legacy_front_port_maps_one_rear_port_at_position_one():
    """The pre-4.5 model held exactly one link, so the shape is exact."""
    assert rear_port_links(LEGACY_FRONT_PORT) == [
        {"position": 1, "rear_port": 70, "rear_port_position": 2}
    ]
    assert rear_port_links({**FRONT_PORT, "rear_ports": []}) == []


# ---------------------------------------------------------------------------
# Document assembly
# ---------------------------------------------------------------------------


def test_device_type_document_matches_the_library_shape():
    document, _ = build_document(
        DEVICE_TYPE,
        {"power-ports": [POWER_PORT], "power-outlets": [POWER_OUTLET]},
        is_module=False,
    )

    assert document["manufacturer"] == "APC"
    assert document["slug"] == "ap7901"
    assert document["u_height"] == 1
    assert document["power-outlets"][0]["type"] == "nema-5-20r"
    # The outlet's power_port cross-reference becomes the port's name.
    assert document["power-outlets"][0]["power_port"] == "Input"


def test_a_component_missing_a_schema_required_field_is_reported():
    """Real case: the demo's AP7901 has a power port with no type."""
    _, notes = build_document(
        DEVICE_TYPE, {"power-ports": [POWER_PORT]}, is_module=False
    )

    assert any("unset 'type'" in note for note in notes)
    assert any("library schema requires" in note for note in notes)


def test_a_pre_4_5_front_port_gets_the_positions_the_library_requires():
    """`positions` arrived on front ports in 4.5; before it the value is 1.

    Without this the export both drops the mapping and reports every front
    port as missing a field its NetBox never had.
    """
    document, notes = build_document(
        DEVICE_TYPE,
        {"front-ports": [LEGACY_FRONT_PORT], "rear-ports": [REAR_PORT]},
        is_module=False,
    )

    assert document["front-ports"][0]["positions"] == 1
    assert document["port-mappings"][0]["rear_port"] == "Port 1"
    assert not any("unset 'positions'" in note for note in notes)
    assert any("older than 4.5" in note for note in notes)


def test_the_current_front_port_shape_is_reported_as_nothing_unusual():
    _, notes = build_document(
        DEVICE_TYPE,
        {"front-ports": [FRONT_PORT], "rear-ports": [REAR_PORT]},
        is_module=False,
    )

    assert not any("older than" in note for note in notes)


def test_fields_netbox_holds_and_the_library_cannot_are_reported():
    """The mirror of the "unset but required" note, and it was missing.

    These four are what demo.netbox.dev actually populates on device types
    109 and 5. Before this they vanished between the two formats silently,
    while `reference.md` claimed the export reports what it cannot carry.
    """
    rich = {
        **DEVICE_TYPE,
        "default_platform": {"id": 2, "name": "ios"},
        "cooling_method": "passive",
        "end_of_life": "2030-01-01",
        "tags": [{"id": 1, "name": "edge"}],
    }

    _, notes = build_document(rich, {}, is_module=False)

    lost = next(n for n in notes if "no field for" in n)
    for name in ("cooling_method", "default_platform", "end_of_life", "tags"):
        assert name in lost


def test_module_bay_fields_the_library_cannot_hold_are_reported():
    """`enabled` on a module bay is the component-level case.

    False, because True is NetBox's default and leaving a default out loses
    nothing; see test_netbox_defaults_with_no_library_field_are_not_reported.
    """
    bay = {
        "id": 7,
        "device_type": {"id": 3},
        "name": "Slot 1",
        "position": "1",
        "enabled": False,
    }

    _, notes = build_document(DEVICE_TYPE, {"module-bays": [bay]}, is_module=False)

    assert any("module-bays" in n and "enabled" in n for n in notes)


@pytest.mark.parametrize("front", [FRONT_PORT, LEGACY_FRONT_PORT], ids=["4.5", "pre-4.5"])
def test_a_mapped_port_link_is_not_reported_as_a_loss(front):
    """The link is carried as `port-mappings`, so naming it as lost is noise.

    Both sides serialize it: a front port as `rear_ports` (or the pre-4.5
    pair), a 4.5 rear port as `front_ports`. Each used to produce "NetBox
    holds ..., which the library format has no field for" on every wired
    port, masking any real loss on that list behind it.
    """
    document, notes = build_document(
        DEVICE_TYPE, {"front-ports": [front], "rear-ports": [REAR_PORT]}, is_module=False
    )

    assert document["port-mappings"]
    port_notes = [n for n in notes if n.startswith(("front-ports:", "rear-ports:"))]
    assert not any("no field for" in n for n in port_notes)


def test_netbox_bookkeeping_is_not_reported_as_a_loss():
    """A note naming `id`, `url` and `created` would bury the real losses."""
    _, notes = build_document(DEVICE_TYPE, {}, is_module=False)

    lost = [n for n in notes if "no field for" in n]
    for noise in ("id", "url", "display", "created", "last_updated", "device_count"):
        assert not any(f" {noise}," in n or n.endswith(f" {noise}") for n in lost)


def test_a_complete_component_produces_no_note():
    _, notes = build_document(DEVICE_TYPE, {"interfaces": [INTERFACE]}, is_module=False)

    assert notes == []


def test_missing_required_counts_only_the_absent_entries():
    entries = [{"name": "a", "type": "x"}, {"name": "b"}, {"name": "c"}]

    notes = missing_required(entries, "interfaces")

    assert len(notes) == 1
    assert "2 of 3" in notes[0]


def test_module_documents_carry_no_slug_or_rack_geometry():
    document, _ = build_document(
        MODULE_TYPE, {"interfaces": [INTERFACE]}, is_module=True
    )

    assert "slug" not in document
    assert "u_height" not in document
    assert document["model"] == "EX9200-32XS"


def test_a_module_type_rejects_lists_it_cannot_own():
    _, notes = build_document(
        MODULE_TYPE, {"device-bays": [{"name": "Bay 1"}]}, is_module=True
    )

    assert any("device-bays" in note and "module type" in note for note in notes)


def test_a_device_type_missing_a_required_top_level_field_is_reported():
    _, notes = build_document({**DEVICE_TYPE, "slug": ""}, {}, is_module=False)

    assert any("slug" in note and "library schema" in note for note in notes)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def test_documents_render_as_library_yaml():
    text = render_document({"manufacturer": "APC", "model": "AP7901"})

    assert text.startswith("---\n")
    assert yaml.safe_load(text) == {"manufacturer": "APC", "model": "AP7901"}


def test_output_follows_the_library_directory_layout(tmp_path):
    path = output_path({"manufacturer": "APC", "slug": "ap7901"}, tmp_path, False)

    assert path == tmp_path / "device-types" / "APC" / "ap7901.yaml"


def test_module_output_is_keyed_on_model_since_there_is_no_slug(tmp_path):
    path = output_path(
        {"manufacturer": "Juniper", "model": "EX9200-32XS"}, tmp_path, True
    )

    assert path == tmp_path / "module-types" / "Juniper" / "EX9200-32XS.yaml"


def test_path_separators_in_a_model_do_not_escape_the_output_directory(tmp_path):
    path = output_path({"manufacturer": "A/B", "model": "C/D"}, tmp_path, True)

    assert path.parent.parent == tmp_path / "module-types"
    assert path.name == "C-D.yaml"


# ---------------------------------------------------------------------------
# Reading fields from records as well as mappings
# ---------------------------------------------------------------------------


class FakeRecord:
    """Stands in for a pynetbox Record, which exposes fields as attributes."""

    def __init__(self, **values):
        self.__dict__.update(values)


def test_field_reads_mappings_and_records_alike():
    assert field({"name": "Input"}, "name") == "Input"
    assert field(FakeRecord(name="Input"), "name") == "Input"
    assert field({"a": 1}, "missing") is None
    assert field(FakeRecord(a=1), "missing") is None


def test_unwrap_handles_record_style_choices_and_relations():
    assert unwrap(FakeRecord(value="nema-5-20r", label="NEMA 5-20R")) == "nema-5-20r"
    assert unwrap(FakeRecord(id=16, name="Input")) == "Input"


def test_carry_fields_works_on_records():
    """The live path hands pynetbox records straight to the same code."""
    record = FakeRecord(
        name="Outlet 1",
        label="",
        type=FakeRecord(value="nema-5-20r", label="NEMA 5-20R"),
        power_port=FakeRecord(id=16, name="Input"),
        feed_leg=None,
        description="",
    )

    carried = carry_fields(record, _mod.COMPONENT_FIELDS["power-outlets"])

    assert carried == {"name": "Outlet 1", "type": "nema-5-20r", "power_port": "Input"}


def test_components_are_requested_with_a_batched_id_filter():
    """One call per endpoint per batch, not one per device type."""
    source = FakeSource({"dcim.device_types": [DEVICE_TYPE]})
    _mod.fetch_components(source, [1, 2, 3], is_module=False)

    interface_calls = [c for c in source.calls if c[0] == "dcim.interface_templates"]
    assert len(interface_calls) == 1
    assert interface_calls[0][1] == {"device_type_id": [1, 2, 3]}


def test_module_exports_skip_endpoints_a_module_cannot_own():
    source = FakeSource({})
    _mod.fetch_components(source, [1], is_module=True)

    assert not [c for c in source.calls if c[0] == "dcim.device_bay_templates"]


# ---------------------------------------------------------------------------
# End to end
# ---------------------------------------------------------------------------


@pytest.fixture
def tables():
    return {
        "dcim.device_types": [DEVICE_TYPE],
        "dcim.module_types": [MODULE_TYPE],
        "dcim.power_port_templates": [POWER_PORT],
        "dcim.power_outlet_templates": [POWER_OUTLET],
    }


def test_export_writes_one_file_per_type(tmp_path, tables):
    written, _ = export(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=True
    )

    assert sorted(p.name for p in written) == ["EX9200-32XS.yaml", "ap7901.yaml"]


def test_a_narrower_second_export_does_not_leave_the_wider_one_behind(tmp_path, tables):
    """The converter reads the directory, so a stale file is a silent wrong answer.

    Writing in place, a second `--manufacturer juniper` run into a directory
    holding a full export left the earlier files beside the new ones and the
    converter took the mixture for one export.
    """
    export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=True
    )
    assert (tmp_path / "device-types/APC/ap7901.yaml").exists()

    narrower = {"dcim.device_types": [{**DEVICE_TYPE, "id": 9, "slug": "c9200",
                                       "model": "C9200",
                                       "manufacturer": {"id": 1, "name": "Cisco"}}]}
    written, notes = export_tree(
        FakeSource(narrower), tmp_path, filters={}, in_use=False, include_modules=False
    )

    assert [p.name for p in written] == ["c9200.yaml"]
    assert (tmp_path / "device-types/Cisco/c9200.yaml").exists()
    assert not (tmp_path / "device-types/APC/ap7901.yaml").exists()
    assert any("removed" in note and "earlier export" in note for note in notes)


def test_a_subtree_this_run_did_not_produce_is_removed_too(tmp_path, tables):
    """Without --module-types, an earlier run's module-types/ is just as stale.

    The swap used to replace only the subtrees a run staged, so this run's
    device types sat beside the earlier run's module types and the converter
    read both as one export, with nothing said. That contradicted
    export_tree's own promise: the directory ends "in the state this run
    actually produced".
    """
    export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=True
    )
    assert (tmp_path / "module-types/Juniper/EX9200-32XS.yaml").exists()

    _, notes = export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=False
    )

    assert not (tmp_path / "module-types").exists()
    assert any(n.startswith("module-types: removed") for n in notes)


def test_a_failed_export_leaves_the_previous_one_intact(tmp_path, tables):
    """Staging is what makes a half-finished run harmless."""
    export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=False
    )
    before = (tmp_path / "device-types/APC/ap7901.yaml").read_text()

    class Fails(FakeSource):
        def records(self, endpoint, **filters):
            raise _mod.ExportError("NetBox went away mid-export")

    with pytest.raises(_mod.ExportError):
        export_tree(
            Fails(tables), tmp_path, filters={}, in_use=False, include_modules=False
        )

    assert (tmp_path / "device-types/APC/ap7901.yaml").read_text() == before
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".netbox-export-")]


def test_export_leaves_unrelated_contents_of_the_output_dir_alone(tmp_path, tables):
    """`--output-dir .` is a reasonable thing to type."""
    keep = tmp_path / "notes.md"
    keep.write_text("mine")

    export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=False
    )

    assert keep.read_text() == "mine"


def test_slug_with_module_types_says_it_does_not_narrow_them(tmp_path, tables):
    """A module type has no slug, so the filter is dropped and everything ships."""
    _, notes = export_tree(
        FakeSource(tables),
        tmp_path,
        filters={"slug": ["ap7901"]},
        in_use=False,
        include_modules=True,
    )

    assert any("--slug" in note and "does not narrow" in note for note in notes)


def test_netbox_image_urls_are_reported_rather_than_written(tmp_path, tables):
    """The library types front_image/rear_image as booleans, not URLs.

    `true` would assert an elevation image file this export does not write,
    and the URL is the wrong type outright, so neither is emitted.
    """
    tables["dcim.device_types"] = [
        {**DEVICE_TYPE, "front_image": "http://nb/media/devicetype-images/a.png"}
    ]

    written, notes = export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=False
    )
    document = yaml.safe_load(written[0].read_text())

    assert "front_image" not in document
    assert any("front_image" in note and "no field for" in note for note in notes)


def test_module_types_are_skipped_unless_asked_for(tmp_path, tables):
    written, _ = export(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=False
    )

    assert [p.name for p in written] == ["ap7901.yaml"]


def test_in_use_keeps_only_device_types_with_devices(tmp_path, tables):
    tables["dcim.device_types"] = [
        DEVICE_TYPE,
        {**DEVICE_TYPE, "id": 9, "slug": "unused", "device_count": 0},
    ]

    written, _ = export(
        FakeSource(tables), tmp_path, filters={}, in_use=True, include_modules=False
    )

    assert [p.name for p in written] == ["ap7901.yaml"]


def test_components_are_attributed_to_the_right_parent(tmp_path):
    """Two device types in one batched response must not pool their ports."""
    second = {**DEVICE_TYPE, "id": 2, "slug": "c9200", "model": "C9200"}
    tables = {
        "dcim.device_types": [DEVICE_TYPE, second],
        "dcim.power_port_templates": [POWER_PORT],
        "dcim.interface_templates": [INTERFACE],
    }
    export(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=False
    )

    ap = yaml.safe_load((tmp_path / "device-types/APC/ap7901.yaml").read_text())
    c9200 = yaml.safe_load((tmp_path / "device-types/APC/c9200.yaml").read_text())

    assert "power-ports" in ap and "interfaces" not in ap
    assert "interfaces" in c9200 and "power-ports" not in c9200


def test_exported_files_reload_as_the_library_format(tmp_path, tables):
    written, _ = export(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=True
    )

    for path in written:
        document = yaml.safe_load(path.read_text())
        assert isinstance(document, dict)
        assert document.get("manufacturer") and document.get("model")
        # No API scaffolding leaks into the library format.
        for leaked in (
            "id",
            "url",
            "display",
            "created",
            "last_updated",
            "device_count",
        ):
            assert leaked not in document


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_requires_a_token(tmp_path, monkeypatch, capsys):
    """With no terminal to ask at, the run stops."""
    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: False)

    code = main(["--url", "https://nb.example.com", "--output-dir", str(tmp_path)])

    assert code == 1
    assert "No API token" in capsys.readouterr().err


def test_the_typed_token_reaches_netbox(tmp_path, monkeypatch):
    """The token typed at the prompt is the one sent to NetBox."""
    seen: dict = {}

    def recording_source(url, token, **kwargs):
        seen["token"] = token
        raise _mod.ExportError("stop after recording the token")

    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(_mod.getpass, "getpass", lambda prompt: "typed")
    monkeypatch.setattr(_mod, "NetBoxSource", recording_source)

    code = main(["--url", "https://nb.example.com", "--output-dir", str(tmp_path)])

    assert code == 1
    assert seen["token"] == "typed"


def test_cli_rejects_a_non_http_url(tmp_path, typed_token, capsys):
    code = main(["--url", "file:///etc/passwd", "--output-dir", str(tmp_path)])

    assert code == 1
    assert "must be an http(s) URL" in capsys.readouterr().err


def test_cli_ignores_a_token_in_the_environment(tmp_path, monkeypatch, capsys):
    """The Claude plugin directory refuses a script that reads a credential
    from the user's environment, so the old NETBOX_TOKEN default is gone."""
    monkeypatch.setenv("NETBOX_TOKEN", "from-env")
    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: False)

    code = main(["--url", "https://nb.example.com", "--output-dir", str(tmp_path)])

    assert code == 1
    assert "No API token" in capsys.readouterr().err


def _record_token(monkeypatch) -> dict:
    """Swap in a NetBoxSource that records the token it was given, then stops."""
    seen: dict = {}

    def recording_source(url, token, **kwargs):
        seen["token"] = token
        raise _mod.ExportError("stop after recording the token")

    monkeypatch.setattr(_mod, "NetBoxSource", recording_source)
    return seen


def test_token_stdin_reads_a_piped_token(tmp_path, monkeypatch):
    """A run with no terminal, such as cron or CI, pipes the token in."""
    seen = _record_token(monkeypatch)
    monkeypatch.setattr(_mod.sys, "stdin", io.StringIO(" piped \nsecond line\n"))

    code = main(
        ["--url", "https://nb.example.com", "--token-stdin", "--output-dir", str(tmp_path)]
    )

    assert code == 1
    assert seen["token"] == "piped"


def test_token_stdin_refuses_a_terminal(tmp_path, monkeypatch, capsys):
    """At a terminal the token would be typed with echo on, so the run stops."""
    seen = _record_token(monkeypatch)
    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: True)

    code = main(
        ["--url", "https://nb.example.com", "--token-stdin", "--output-dir", str(tmp_path)]
    )

    assert code == 1
    assert "stdin is a terminal" in capsys.readouterr().err
    assert seen == {}


def test_token_stdin_with_nothing_piped_stops(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(_mod.sys, "stdin", io.StringIO(""))

    code = main(
        ["--url", "https://nb.example.com", "--token-stdin", "--output-dir", str(tmp_path)]
    )

    assert code == 1
    assert "No API token" in capsys.readouterr().err


def test_token_and_token_stdin_together_are_refused(tmp_path, monkeypatch, capsys):
    seen = _record_token(monkeypatch)
    monkeypatch.setattr(_mod.sys, "stdin", io.StringIO("piped\n"))

    code = main(
        [
            "--url", "https://nb.example.com",
            "--token", "t", "--token-stdin",
            "--output-dir", str(tmp_path),
        ]
    )

    assert code == 1
    assert "not both" in capsys.readouterr().err
    assert seen == {}


def test_deprecated_token_option_still_works_and_warns(tmp_path, monkeypatch, capsys):
    """Existing scripted runs keep working for now, told what to switch to."""
    seen = _record_token(monkeypatch)

    code = main(["--url", "https://nb.example.com", "--token", "t", "--output-dir", str(tmp_path)])

    assert code == 1
    assert seen["token"] == "t"
    err = capsys.readouterr().err
    assert "--token is deprecated" in err
    assert "--token-stdin" in err


def test_help_offers_token_stdin_and_hides_token(capsys):
    """The help text is what an agent reads, so it names only the safe option."""
    with pytest.raises(SystemExit):
        _mod.build_parser().parse_args(["--help"])

    out = capsys.readouterr().out
    assert "--token-stdin" in out
    assert "--token " not in out and "--token\n" not in out


def test_prompt_for_token_asks_at_a_terminal(monkeypatch):
    """A token typed at the prompt stays out of shell history and the agent."""
    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(_mod.getpass, "getpass", lambda prompt: " typed \n")

    assert _mod.prompt_for_token() == "typed"


def test_prompt_for_token_stops_when_the_terminal_cannot_hide_input(monkeypatch):
    """getpass warns and then reads with echo on, which shows the token."""
    import getpass as _getpass
    import warnings as _warnings

    def echoing_getpass(prompt):
        # What getpass's fallback does: warn, then read with echo on.
        _warnings.warn("Can not control echo on the terminal.", _getpass.GetPassWarning)
        return "visible-token"

    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(_mod.getpass, "getpass", echoing_getpass)

    with pytest.raises(_mod.ExportError, match="cannot hide the token"):
        _mod.prompt_for_token()


def test_ctrl_d_at_the_prompt_gives_the_no_token_error(tmp_path, monkeypatch, capsys):
    """EOFError from getpass used to escape main() as a traceback."""

    def ctrl_d(prompt):
        raise EOFError

    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(_mod.getpass, "getpass", ctrl_d)

    code = main(["--url", "https://nb", "--output-dir", str(tmp_path)])

    assert code == 1
    assert "No API token" in capsys.readouterr().err


def test_prompt_for_token_does_not_ask_without_a_terminal(monkeypatch):
    def fail(prompt):
        raise AssertionError("getpass called with no terminal")

    monkeypatch.setattr(_mod.sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(_mod.getpass, "getpass", fail)

    assert _mod.prompt_for_token() == ""


# ---------------------------------------------------------------------------
# The live path, against a local server speaking NetBox's REST dialect
# ---------------------------------------------------------------------------
#
# Everything above stops at the Source boundary. These exercise the real
# NetBoxSource, and so pynetbox itself: auth header, pagination, filters,
# and the record shapes the exporter then reads.


@pytest.fixture
def netbox_server():
    """Serve a minimal NetBox REST API over loopback."""
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from urllib.parse import parse_qs, urlparse

    tables = {
        "/api/dcim/device-types/": [DEVICE_TYPE],
        # Reachable so a stray lazy fetch resolves rather than erroring, which
        # keeps the N+1 test measuring requests instead of failures.
        "/api/dcim/manufacturers/11/": MANUFACTURER,
        "/api/dcim/power-port-templates/": [POWER_PORT],
        "/api/dcim/power-outlet-templates/": [POWER_OUTLET],
        # 300 rows forces pynetbox to page, since NetBox caps a page at 50 here.
        "/api/dcim/interface-templates/": [
            {**INTERFACE, "id": n, "name": f"Gi1/0/{n}", "device_type": {"id": 8}}
            for n in range(300)
        ],
    }
    # Endpoints a real NetBox has but this fixture leaves empty. Without
    # these the server would 404 and the exporter would (correctly) report a
    # missing endpoint, which is a different test.
    for empty in (
        "/api/dcim/console-port-templates/",
        "/api/dcim/console-server-port-templates/",
        "/api/dcim/front-port-templates/",
        "/api/dcim/rear-port-templates/",
        "/api/dcim/module-bay-templates/",
        "/api/dcim/device-bay-templates/",
        "/api/dcim/inventory-item-templates/",
    ):
        tables[empty] = []
    seen = {"tokens": set(), "pages": 0, "paths": []}
    page_size = 50

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler's interface
            seen["tokens"].add(self.headers.get("Authorization"))
            seen["paths"].append(urlparse(self.path).path)
            parsed = urlparse(self.path)
            query = parse_qs(parsed.query)
            rows = tables.get(parsed.path)
            if isinstance(rows, dict):  # a detail endpoint, not a list
                body = _json.dumps(rows).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if rows is None:
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b'{"detail":"Not found."}')
                return
            if "device_type_id" in query:
                want = {int(v) for v in query["device_type_id"]}
                rows = [r for r in rows if (r.get("device_type") or {}).get("id") in want]
            offset = int(query.get("offset", [0])[0])
            # NetBox treats limit=0 as "no client limit", capped by the server.
            requested = int(query.get("limit", [page_size])[0]) or page_size
            limit = min(requested, page_size)
            page = rows[offset : offset + limit]
            following = offset + limit
            nxt = (
                f"http://{self.headers['Host']}{parsed.path}?limit={limit}&offset={following}"
                if following < len(rows)
                else None
            )
            seen["pages"] += 1
            body = _json.dumps({"count": len(rows), "next": nxt, "previous": None,
                                "results": page}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_live_path_exports_through_pynetbox(netbox_server, tmp_path):
    url, _ = netbox_server
    source = NetBoxSource(url, "secret-token")

    written, notes = export(source, tmp_path, filters={}, in_use=False, include_modules=False)

    assert [p.name for p in written] == ["ap7901.yaml"]
    document = yaml.safe_load(written[0].read_text())
    assert document["manufacturer"] == "APC"
    # The outlet's related power_port survived as a name, not a primary key.
    assert document["power-outlets"][0]["power_port"] == "Input"
    assert any("unset 'type'" in note for note in notes)


def test_live_path_sends_the_token(netbox_server, tmp_path):
    url, seen = netbox_server
    export(
        NetBoxSource(url, "secret-token"),
        tmp_path,
        filters={},
        in_use=False,
        include_modules=False,
    )

    assert "Token secret-token" in seen["tokens"]


def test_live_path_follows_pagination(netbox_server, tmp_path):
    """300 interfaces over a 50-row page cap must all arrive."""
    url, _ = netbox_server
    export(
        NetBoxSource(url, "t"), tmp_path, filters={}, in_use=False, include_modules=False
    )

    document = yaml.safe_load((tmp_path / "device-types/APC/ap7901.yaml").read_text())
    assert len(document["interfaces"]) == 300


def test_a_transient_failure_is_retried_rather_than_aborting_the_export(tmp_path):
    """One 503 mid-sequence must not take down a thousand-request export.

    pynetbox mounts no adapter, so the session default is ``Retry(total=0)``
    and this fails outright without ``_mount_retries``.
    """
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = {"attempts": 0}

    class Flaky(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler's interface
            seen["attempts"] += 1
            if seen["attempts"] == 1:
                self.send_response(503)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = _json.dumps(
                {"count": 0, "next": None, "previous": None, "results": []}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Flaky)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        source = NetBoxSource(f"http://127.0.0.1:{server.server_port}", "t")
        assert list(source.records("dcim.device_types")) == []
        assert seen["attempts"] >= 2, "the 503 was not retried"
    finally:
        server.shutdown()


def test_retries_are_bounded_and_scoped_to_reads():
    """A retry policy that never gives up is its own outage.

    Also pins the statuses: a 500 is an application error that answers the
    same next time, and 401/403/404 are what the failure classifier explains
    rather than hammers.
    """
    source = NetBoxSource("http://127.0.0.1:1", "t")
    retry = source._api.http_session.get_adapter("http://127.0.0.1:1").max_retries

    assert retry.total == 3
    assert set(retry.status_forcelist) == {429, 502, 503, 504}
    assert set(retry.allowed_methods) == {"GET"}
    for status in (400, 401, 403, 404, 500):
        assert status not in retry.status_forcelist
    # A read timeout means the query is still running server-side. Retrying it
    # sends a second copy and multiplies --timeout by the attempt count.
    assert retry.read == 0


def test_a_dropped_connection_is_still_retried_despite_read_being_zero():
    """`read=0` must not switch off the retry this adapter exists for.

    urllib3 classifies `ProtocolError` as a read error alongside
    `ReadTimeoutError`, so `read=0` on the stock policy also stops retrying a
    pooled connection the server closed between requests. Nothing was
    processed there and nothing is re-sent, so it falls back to `total`.
    """
    from urllib3.exceptions import ProtocolError, ReadTimeoutError

    source = NetBoxSource("http://127.0.0.1:1", "t")
    retry = source._api.http_session.get_adapter("http://127.0.0.1:1").max_retries

    assert retry._is_read_error(ReadTimeoutError(None, "u", "stalled"))
    assert not retry._is_read_error(ProtocolError("Connection aborted."))


def test_a_server_that_drops_the_first_connection_still_exports(tmp_path):
    """The dropped pooled connection is the case the adapter was added for."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from socketserver import ThreadingMixIn

    seen = {"attempts": 0}

    class Drops(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler's interface
            seen["attempts"] += 1
            if seen["attempts"] == 1:
                self.close_connection = True
                self.wfile.close()
                return
            body = b'{"count": 0, "next": null, "previous": null, "results": []}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    class Server(ThreadingMixIn, HTTPServer):
        daemon_threads = True

    server = Server(("127.0.0.1", 0), Drops)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        source = NetBoxSource(f"http://127.0.0.1:{server.server_port}", "t")
        assert list(source.records("dcim.device_types")) == []
    finally:
        server.shutdown()

    assert seen["attempts"] >= 2, "the dropped connection was not retried"


def test_a_long_retry_after_is_capped_rather_than_slept_in_full():
    """`Retry-After: 3600` over three retries is a three-hour hang, not a retry.

    urllib3 only grew a 6-hour default cap in 2.6.3, and `requests` still
    allows `urllib3>=1.26`, where the header is slept in full and the
    `retry_after_max` argument does not exist. So the bound is applied here
    rather than handed to the library.
    """

    class Response:
        def __init__(self, value):
            self.headers = {"Retry-After": value} if value else {}

    source = NetBoxSource("http://127.0.0.1:1", "t")
    retry = source._api.http_session.get_adapter("http://127.0.0.1:1").max_retries

    assert retry.get_retry_after(Response("3600")) == 30.0
    assert retry.get_retry_after(Response("86400")) == 30.0
    # A short one is still honoured: cooperating with a 429 is the point.
    assert retry.get_retry_after(Response("5")) == 5
    assert retry.get_retry_after(Response(None)) is None
    # urllib3 rebuilds the policy on every increment, so the cap has to
    # survive `.new()` or it applies to the first sleep only.
    assert retry.new().get_retry_after(Response("3600")) == 30.0


def test_a_stalled_netbox_fails_once_rather_than_four_times_over(tmp_path):
    """With `read` left at None a `--timeout 30` stall costs 120s per request.

    The server here accepts the connection and never answers, which is what a
    NetBox chewing on a slow query looks like from the client side.
    """
    import threading
    import time as _time
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen = {"attempts": 0}

    class Stalls(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - BaseHTTPRequestHandler's interface
            seen["attempts"] += 1
            _time.sleep(2)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Stalls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        source = NetBoxSource(f"http://127.0.0.1:{server.server_port}", "t", timeout=0.3)
        started = _time.monotonic()
        with pytest.raises(ExportError):
            list(source.records("dcim.device_types"))
        elapsed = _time.monotonic() - started
    finally:
        server.shutdown()

    assert seen["attempts"] == 1, f"the stalled read was retried {seen['attempts']} times"
    assert elapsed < 2, f"took {elapsed:.1f}s; the read timeout was retried"


def test_live_path_reports_an_unreachable_host(tmp_path):
    source = NetBoxSource("http://127.0.0.1:1", "t")

    with pytest.raises(ExportError) as excinfo:
        list(source.records("dcim.device_types"))

    assert "127.0.0.1:1" in str(excinfo.value)


def test_an_endpoint_this_netbox_lacks_is_reported_not_fatal(netbox_server, tmp_path):
    """Component endpoints come and go across NetBox versions."""
    url, _ = netbox_server
    source = NetBoxSource(url, "t")
    # Point one component list at an endpoint the server does not serve.
    original = _mod.DEVICE_COMPONENTS
    _mod.DEVICE_COMPONENTS = (*original, ("dcim.gone_templates", "device-bays"))
    try:
        written, notes = export(
            source, tmp_path, filters={}, in_use=False, include_modules=False
        )
    finally:
        _mod.DEVICE_COMPONENTS = original

    assert written, "the rest of the export must still complete"
    assert any("gone_templates" in note and "absent" in note for note in notes)


def test_reading_a_nested_object_does_not_trigger_a_second_request(netbox_server, tmp_path):
    """pynetbox lazily fetches unknown attributes; probing must not do that.

    Record.__getattr__ calls full_details() for anything the record does not
    already hold, which is an HTTP GET. unwrap() probes 'value' before 'name',
    so a bare getattr fired one request per nested manufacturer, power_port
    and device_type — thousands across a real catalogue, to learn nothing.
    """
    url, seen = netbox_server
    export(
        NetBoxSource(url, "t"), tmp_path, filters={}, in_use=False, include_modules=False
    )

    detail_calls = [
        path
        for path in seen["paths"]
        if path.rstrip("/").rsplit("/", 1)[-1].isdigit()  # /api/dcim/manufacturers/11/
    ]
    assert detail_calls == [], f"lazy detail fetches leaked: {detail_calls}"


def test_the_export_stays_within_one_call_per_endpoint(netbox_server, tmp_path):
    """One list call per endpoint per batch, plus pagination — nothing per object."""
    url, seen = netbox_server
    export(
        NetBoxSource(url, "t"), tmp_path, filters={}, in_use=False, include_modules=False
    )

    # 1 device-types call + 10 component endpoints + 5 extra interface pages
    # (300 rows over a 50-row cap). Anything materially above that is N+1.
    assert len(seen["paths"]) <= 20, seen["paths"]


# ---------------------------------------------------------------------------
# Filename collisions
# ---------------------------------------------------------------------------
#
# NetBox enforces (manufacturer, slug) and (manufacturer, model) uniqueness,
# but not after sanitising for the filesystem. Two legal records can want the
# same file, and the loser used to vanish while still being counted as
# written.


def test_sanitising_collision_keeps_both_records(tmp_path):
    """'EX9200 32XS' and 'EX9200-32XS' are both legal and both want one name."""
    mods = [
        {"id": 1, "manufacturer": {"name": "Juniper"}, "model": "EX9200 32XS"},
        {"id": 2, "manufacturer": {"name": "Juniper"}, "model": "EX9200-32XS"},
    ]
    source = FakeSource({"dcim.module_types": mods})

    written, notes = export(
        source, tmp_path, filters={}, in_use=False, include_modules=True
    )

    on_disk = sorted(p.name for p in tmp_path.rglob("*.yaml"))
    assert len(written) == 2
    assert on_disk == ["EX9200-32XS-2.yaml", "EX9200-32XS.yaml"]
    assert any("collided" in note for note in notes)


def test_every_claimed_file_actually_exists(tmp_path):
    """The count the script reports must match what is on disk."""
    mods = [
        {"id": n, "manufacturer": {"name": "J"}, "model": m}
        for n, m in enumerate(["A B", "A-B", "A/B", "A  B"], start=1)
    ]
    source = FakeSource({"dcim.module_types": mods})

    written, _ = export(source, tmp_path, filters={}, in_use=False, include_modules=True)

    assert len(written) == len(mods)
    assert all(p.exists() for p in written)
    assert len(set(written)) == len(written)


def test_output_path_without_a_taken_set_is_unchanged(tmp_path):
    """The 3-argument form stays stable for callers that do not track paths."""
    path = output_path({"manufacturer": "APC", "slug": "ap7901"}, tmp_path, False)

    assert path == tmp_path / "device-types" / "APC" / "ap7901.yaml"


def test_a_manufacturer_with_a_slash_stays_one_directory(tmp_path):
    taken: set = set()
    path = output_path({"manufacturer": "A/B", "slug": "x"}, tmp_path, False, taken)

    assert path.parent == tmp_path / "device-types" / "A-B"


# ---------------------------------------------------------------------------
# Failure modes found in review
# ---------------------------------------------------------------------------


def _request_error(status: int, url: str, reason: str):
    """Build the pynetbox error a real response of this shape would raise."""
    from pynetbox.core.query import RequestError

    class Response:
        status_code, text = status, "{}"

        class request:
            body = None

        def json(self):
            return {"detail": reason}

    Response.url, Response.reason = url, reason
    return RequestError(Response())


@pytest.mark.parametrize(
    ("status", "port", "expected"),
    [
        (404, 40312, "returned 404"),
        (403, 8000, "rejected the token"),
        (401, 8000, "rejected the token"),
        (500, 8401, "failed:"),
    ],
)
def test_http_failures_are_classified_by_status_not_by_digits_in_the_url(
    status, port, expected
):
    """A port of 40312 contains '403'; a port of 8401 contains '401'.

    pynetbox embeds the URL in its message for a 404, so matching '403' and
    '401' as substrings of that message diagnosed a 404 at port 40312 as a
    rejected token — telling the user to check their credentials when the
    real answer was their `--url`. CI found it the honest way: the test
    server binds an ephemeral port, and the run that happened to draw one
    containing 403 failed while every earlier run passed.
    """
    source = NetBoxSource(f"http://127.0.0.1:{port}", "t")
    exc = _request_error(status, f"http://127.0.0.1:{port}/api/dcim/device-types/", "x")

    assert expected in source._explain(exc, "dcim.device_types")
    assert source._is_missing_endpoint(exc) is (status == 404)


def test_a_wrong_url_fails_loudly_rather_than_exporting_nothing(tmp_path):
    """pynetbox reports a bad base URL as a 404 on every endpoint.

    Treating that as "this NetBox lacks the endpoint" swallowed all twelve
    reads and exited 2 with 'No device types matched the given filters',
    pointing the user at their filters instead of their URL.
    """
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class NotFound(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(_json.dumps({"detail": "Not found."}).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), NotFound)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        source = NetBoxSource(f"http://127.0.0.1:{server.server_port}", "t")
        with pytest.raises(ExportError) as excinfo:
            export(source, tmp_path, filters={}, in_use=False, include_modules=False)
        assert "--url" in str(excinfo.value)
    finally:
        server.shutdown()


def test_slug_is_not_sent_to_the_module_type_query(tmp_path):
    """ModuleType has no slug, and NetBox 400s on an unknown filter."""
    source = FakeSource({"dcim.device_types": [], "dcim.module_types": []})

    export(
        source,
        tmp_path,
        filters={"slug": ["ap7901"], "manufacturer": ["apc"]},
        in_use=False,
        include_modules=True,
    )

    module_call = next(f for ep, f in source.calls if ep == "dcim.module_types")
    device_call = next(f for ep, f in source.calls if ep == "dcim.device_types")
    assert "slug" not in module_call
    assert "manufacturer" in module_call  # manufacturer is valid on both
    assert "slug" in device_call


def test_notes_are_printed_even_when_nothing_was_written(tmp_path, typed_token, capsys, monkeypatch):
    """An empty export is exactly when the reader needs the diagnostics."""
    monkeypatch.setattr(
        _mod, "export", lambda *a, **k: ([], ["dcim.widget_templates — endpoint absent"])
    )
    monkeypatch.setattr(_mod, "NetBoxSource", lambda *a, **k: object())

    code = main(["--url", "https://nb", "--output-dir", str(tmp_path)])

    assert code == 2
    assert "endpoint absent" in capsys.readouterr().err


def test_notes_are_written_to_a_report_in_the_output_dir(tmp_path, typed_token, monkeypatch):
    """The user runs the export in their own terminal, so stderr never reaches
    the agent; the report file in --output-dir does."""
    written = tmp_path / "device-types" / "Acme" / "x.yaml"
    monkeypatch.setattr(
        _mod,
        "export_tree",
        lambda *a, **k: ([written], ["AP7901: power-ports: 1 of 1 unset 'type'"]),
    )
    monkeypatch.setattr(_mod, "NetBoxSource", lambda *a, **k: object())

    code = main(["--url", "https://nb", "--output-dir", str(tmp_path)])

    assert code == 0
    report = (tmp_path / _mod.REPORT_NAME).read_text()
    assert "AP7901: power-ports: 1 of 1 unset 'type'" in report


def test_a_clean_export_overwrites_an_earlier_report(tmp_path, typed_token, monkeypatch):
    """An earlier run's notes must not be read as this run's."""
    (tmp_path / _mod.REPORT_NAME).write_text("- stale note\n")
    written = tmp_path / "device-types" / "Acme" / "x.yaml"
    monkeypatch.setattr(_mod, "export_tree", lambda *a, **k: ([written], []))
    monkeypatch.setattr(_mod, "NetBoxSource", lambda *a, **k: object())

    assert main(["--url", "https://nb", "--output-dir", str(tmp_path)]) == 0

    report = (tmp_path / _mod.REPORT_NAME).read_text()
    assert "stale note" not in report
    assert "Nothing was reported" in report


def test_an_export_that_matches_nothing_writes_no_report(tmp_path, typed_token, monkeypatch):
    """A run that matches nothing changes nothing in the output directory."""
    monkeypatch.setattr(_mod, "export", lambda *a, **k: ([], ["a note"]))
    monkeypatch.setattr(_mod, "NetBoxSource", lambda *a, **k: object())

    assert main(["--url", "https://nb", "--output-dir", str(tmp_path)]) == 2
    assert not (tmp_path / _mod.REPORT_NAME).exists()


def test_the_configured_timeout_reaches_the_session():
    """--timeout parsed but never applied left a stalled NetBox hanging forever.

    pynetbox has no timeout setting of its own, so the session's request
    method is wrapped. This asserts the wrapper supplies the default.
    """
    source = NetBoxSource("http://127.0.0.1:9", "t", timeout=7.5)
    seen: dict = {}
    inner = source._api.http_session.request

    # Replace what the wrapper delegates to, then call the wrapper.
    source._api.http_session.__dict__["_probe"] = None
    captured = []

    def fake_send(*args, **kwargs):
        captured.append(kwargs)
        raise RuntimeError("stop before the socket")

    source._api.http_session.send = fake_send
    try:
        inner("GET", "http://127.0.0.1:9/api/")
    except RuntimeError:
        pass
    seen = captured[0] if captured else {}
    assert seen.get("timeout") == 7.5


# ---------------------------------------------------------------------------
# Findings from reviewing the previous round of fixes
# ---------------------------------------------------------------------------


def test_collision_suffixes_do_not_depend_on_arrival_order(tmp_path):
    """Otherwise the two files swap contents whenever NetBox reorders."""
    a = {"id": 1, "manufacturer": {"name": "J"}, "model": "EX9200 32XS", "part_number": "AAA"}
    b = {"id": 2, "manufacturer": {"name": "J"}, "model": "EX9200-32XS", "part_number": "BBB"}

    results = []
    for order in ([a, b], [b, a]):
        out = tmp_path / f"run{len(results)}"
        export(
            FakeSource({"dcim.module_types": order}),
            out,
            filters={},
            in_use=False,
            include_modules=True,
        )
        results.append(
            {p.name: yaml.safe_load(p.read_text())["part_number"] for p in out.rglob("*.yaml")}
        )

    assert results[0] == results[1], "file identity must not depend on NetBox's ordering"


def test_in_use_filters_module_types_too(tmp_path):
    mods = [
        {"id": 1, "manufacturer": {"name": "J"}, "model": "UNUSED", "module_count": 0},
        {"id": 2, "manufacturer": {"name": "J"}, "model": "USED", "module_count": 4},
    ]

    written, _ = export(
        FakeSource({"dcim.module_types": mods}),
        tmp_path,
        filters={},
        in_use=True,
        include_modules=True,
    )

    assert [p.stem for p in written] == ["USED"]


def test_in_use_keeps_records_whose_count_is_absent(tmp_path):
    """Treating a missing count as zero exported nothing, silently."""
    dts = [
        {
            "id": 1,
            "manufacturer": {"name": "A"},
            "model": "M",
            "slug": "m",
            "u_height": 1,
            "is_full_depth": True,
        }
    ]

    written, notes = export(
        FakeSource({"dcim.device_types": dts}),
        tmp_path,
        filters={},
        in_use=True,
        include_modules=False,
    )

    assert len(written) == 1
    assert any("could not judge" in note for note in notes)


@pytest.mark.parametrize("manufacturer", ["..", ".", "  ..  ", "", "/"])
def test_a_reserved_manufacturer_stays_inside_the_layout(tmp_path, manufacturer):
    """NetBox names are free text; '..' landed the file in the output root."""
    path = output_path({"manufacturer": manufacturer, "slug": "x"}, tmp_path, False)

    assert (tmp_path / "device-types").resolve() in path.resolve().parents


@pytest.mark.parametrize(("slug", "expected"), [("..", "unnamed.yaml"), ("", "unnamed.yaml")])
def test_a_reserved_slug_becomes_a_real_file_name(tmp_path, slug, expected):
    path = output_path({"manufacturer": "APC", "slug": slug}, tmp_path, False)

    assert path.name == expected


# ---------------------------------------------------------------------------
# Found running the exporter against a local NetBox 4.7.2
# ---------------------------------------------------------------------------


def test_netbox_defaults_with_no_library_field_are_not_reported():
    """620 of 620 notes on a clean export were these three defaults.

    `exclude_from_utilization: false` and a bay's `enabled: true` are what
    NetBox assigns when nothing is set, and what it assigns again when the
    file is imported back, so leaving them out of the file loses nothing.
    """
    bay = {"id": 7, "device_type": {"id": 8}, "name": "Slot 1", "position": "1", "enabled": True}
    device_bay = {"id": 8, "device_type": {"id": 8}, "name": "Bay 1", "enabled": True}
    source = {**DEVICE_TYPE, "exclude_from_utilization": False}

    _, notes = build_document(
        source, {"module-bays": [bay], "device-bays": [device_bay]}, is_module=False
    )

    assert not [n for n in notes if "no field for" in n]


def test_a_non_default_value_with_no_library_field_is_still_reported():
    bay = {"id": 7, "device_type": {"id": 8}, "name": "Slot 1", "position": "1", "enabled": False}
    source = {**DEVICE_TYPE, "exclude_from_utilization": True}

    _, notes = build_document(source, {"module-bays": [bay]}, is_module=False)

    lost = " ".join(n for n in notes if "no field for" in n)
    assert "exclude_from_utilization" in lost
    assert "module-bays" in lost and "enabled" in lost


def test_an_unknown_manufacturer_is_named_and_exits_2(tmp_path, typed_token, capsys):
    """reference.md documents exit 2 for "nothing matched"; this exited 1 with a raw 400.

    NetBox validates a filter value against its choices and answers 400 with
    the offending field, which is the body served here.
    """
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class BadChoice(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            body = {"manufacturer": ["Select a valid choice. nope is not one of the available choices."]}
            self.wfile.write(_json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), BadChoice)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        code = main(
            [
                "--url", f"http://127.0.0.1:{server.server_port}",
                "--manufacturer", "nope",
                "--output-dir", str(tmp_path),
            ]
        )
    finally:
        server.shutdown()

    err = capsys.readouterr().err
    assert code == 2
    assert "--manufacturer" in err and "nope" in err


def test_a_run_that_matches_nothing_leaves_the_previous_export_alone(tmp_path, tables):
    """Exit 2 means nothing happened; a mistyped filter must not wipe the last export."""
    export_tree(
        FakeSource(tables), tmp_path, filters={}, in_use=False, include_modules=True
    )

    written, _ = export_tree(
        FakeSource({}), tmp_path, filters={}, in_use=False, include_modules=False
    )

    assert written == []
    assert (tmp_path / "device-types/APC/ap7901.yaml").exists()
    assert (tmp_path / "module-types/Juniper/EX9200-32XS.yaml").exists()


# ---------------------------------------------------------------------------
# Module-type profiles (NetBox 4.3+)
# ---------------------------------------------------------------------------


def _module_record(profile_name: str, attributes: dict):
    """A module type as pynetbox really returns it, nested values as Records.

    A plain mapping hides the trap: pynetbox turns `attributes` into a Record,
    and `unwrap` collapses a Record to its `name`, so an attribute called
    `name` would have replaced the whole object.
    """
    import pynetbox

    api = pynetbox.api("http://127.0.0.1", token="t")
    endpoint = api.dcim.module_types
    return endpoint.return_obj(
        {
            **MODULE_TYPE,
            "url": "http://127.0.0.1/api/dcim/module-types/1/",
            "profile": {
                "id": 3,
                "url": "http://127.0.0.1/api/dcim/module-type-profiles/3/",
                "display": profile_name,
                "name": profile_name,
            },
            "attributes": attributes,
        },
        api,
        endpoint,
    )


def test_a_library_profile_and_its_attribute_data_are_carried():
    """The library format has both fields; dropping them lost real data."""
    attributes = {"name": "psu-a", "input_current": "AC", "wattage": 320}

    document, notes = build_document(
        _module_record("Power supply", attributes), {}, is_module=True
    )

    assert document["profile"] == "Power supply"
    assert document["attribute_data"] == attributes
    assert not [n for n in notes if "profile" in n or "attributes" in n]


def test_a_profile_the_library_does_not_define_is_reported_not_written():
    """The library's `profile` is an enum; a custom profile would be invalid YAML."""
    document, notes = build_document(
        _module_record("Line card", {"slots": 4}), {}, is_module=True
    )

    assert "profile" not in document and "attribute_data" not in document
    assert any("Line card" in n for n in notes)
