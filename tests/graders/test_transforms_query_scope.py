"""Tests for graders/managing-transforms/lib.py query scope."""

import ast
import importlib.util
from pathlib import Path

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_LIB_PATH = _REPO_ROOT / "graders" / "managing-transforms" / "lib.py"
_spec = importlib.util.spec_from_file_location(
    "managing_transforms_graders_lib", _LIB_PATH
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


@pytest.mark.parametrize(
    ("case", "score", "failures"),
    [
        ("pass", 1.0, []),
        ("pass-variant", 1.0, []),
        (
            "fail",
            0.0,
            [
                "transform or a helper calls a method on self.client",
                "Missing connected_interface -> device -> name selection",
            ],
        ),
        ("fail-nearmiss", 0.5, ["transform or a helper calls a method on self.client"]),
    ],
)
def test_query_scope(case, score, failures):
    directory = (
        Path(__file__).parent
        / "fixtures"
        / "managing-transforms"
        / "query-scope"
        / case
    )
    result = _mod.run_checks(
        ["transform-reads-no-client-data", "query-selects-connected-device"],
        {kind: directory / f"output.{kind}" for kind in ("py", "gql")},
    )
    assert result["score"] == score
    assert [
        entry["message"] for entry in result["checks"] if not entry["passed"]
    ] == failures


@pytest.mark.parametrize(
    "read",
    [
        "return self.client.execute_graphql(query='...')",
        "c: Client = self.client\n        return c.all('InfrahubDevice')",
        "c = self.client\n        sdk = c\n        return sdk.query_gql_query('peers')",
    ],
)
def test_transitive_helper_reads(read):
    tree = ast.parse(f"""
class Ports(InfrahubTransform):
    def transform(self, data):
        return self.describe(data)

    def describe(self, data):
        return self.lookup(data)

    def lookup(self, data):
        {read}
""")
    assert _mod.check_transform_reads_no_client_data(tree) == (
        False,
        "transform or a helper calls a method on self.client",
    )


def test_only_called_methods_and_current_bindings_count():
    tree = ast.parse("""
class Ports(InfrahubTransform):
    def transform(self, data):
        client = self.client
        client = data
        return client.get("self.client.get()")

    def unused(self):
        return self.client.get()
""")
    assert _mod.check_transform_reads_no_client_data(tree)[0]


@pytest.mark.parametrize(
    "source",
    ["", "def transform(self): pass", "class Other:\n    def transform(self): pass"],
)
def test_missing_transform_fails(source):
    assert _mod.check_transform_reads_no_client_data(ast.parse(source)) == (
        False,
        "Missing InfrahubTransform.transform",
    )


@pytest.mark.parametrize(
    "fields",
    [
        "",
        "# connected_interface { device { name { value } } }",
        'description(value: "connected_interface { device { name { value } } }") { value }',
        "connected_interface { node { name { value } } } device { node { name { value } } }",
        "connected_interface { node { device { node { role { node { name { value } } } } } } }",
        "connected_interface { node { device { node { name: description { value } } } } }",
    ],
)
def test_device_name_must_belong_to_peer(fields):
    query = "query Ports($id: ID!) { InfrahubInterface(device__ids: [$id]) { edges { node { " + fields + " } } } }"
    assert _mod.check_query_selects_connected_device(query) == (
        False,
        "Missing connected_interface -> device -> name selection",
    )


def test_conditional_reassignment_preserves_possible_client():
    tree = ast.parse("""
class Ports(InfrahubTransform):
    def transform(self, data):
        client = self.client
        if data:
            client = data
        return client.get("name")
""")
    assert not _mod.check_transform_reads_no_client_data(tree)[0]


@pytest.mark.parametrize(("result", "passed"), [("data", True), ("lookup()", False)])
def test_nested_function_scope(result, passed):
    tree = ast.parse(f"""
class Ports(InfrahubTransform):
    def transform(self, data):
        class Unused:
            def lookup(self):
                return self.client.get()

        def lookup():
            return self.client.get()

        return {result}
""")
    assert _mod.check_transform_reads_no_client_data(tree)[0] is passed


@pytest.mark.parametrize(
    "root",
    [
        "Other",
        "InfrahubDevice(ids: [$id]) { edges { node { interfaces",
        "InfrahubInterface",
    ],
)
def test_peer_must_be_on_target_interfaces(root):
    fields = """
        edges { node {
            name { value }
            connected_interface { node { name { value } device { node { name { value } } } } }
        } }
    """
    query = "query Ports($id: ID!) { " + root + " { " + fields + " }"
    if root.startswith("InfrahubDevice"):
        query += " } } }"
    assert not _mod.check_query_selects_connected_device(query + " }")[0]


@pytest.mark.parametrize(
    ("signature", "call", "receiver", "passed"),
    [
        ("c", "read(client)", "c", False),
        ("*, client", "read(client=data)", "client", True),
        ("other, c, /", "read(data, client)", "c", False),
        ("*, c", "read(c=self.client)", "c", False),
        ("client", "read(data)", "client", True),
        ("c", "data", "client", True),
        ("c", "read(data)", "client", False),
    ],
)
def test_local_helper_argument_binding(signature, call, receiver, passed):
    tree = ast.parse(f"""
class Ports(InfrahubTransform):
    def transform(self, data):
        client = self.client

        def read({signature}):
            return {receiver}.get("name")

        return {call}
""")
    assert _mod.check_transform_reads_no_client_data(tree)[0] is passed
