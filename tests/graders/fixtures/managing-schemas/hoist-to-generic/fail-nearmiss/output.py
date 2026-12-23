"""Check that serial_number, asset_tag and os_version are inherited."""

from infrahub_sdk import InfrahubClientSync

NODE_KINDS = ("DcimSwitch", "DcimRouter", "DcimFirewall")
MOVED = {"serial_number", "asset_tag", "os_version"}


def main():
    client = InfrahubClientSync()
    for kind in NODE_KINDS:
        schema = client.schema.get(kind=kind)
        names = {attr.name for attr in schema.attributes}
        assert MOVED <= names, f"{kind} is missing {MOVED - names}"
        assert "DcimDevice" in schema.inherit_from
    generic = client.schema.get(kind="DcimDevice")
    for attr in generic.attributes:
        if attr.name in MOVED:
            print(attr.name, "inherited" if attr.inherited else "defined here")


if __name__ == "__main__":
    main()
