"""Report whether the moved attributes are inherited from DcimDevice on production."""

from infrahub_sdk import InfrahubClientSync

NODE_KINDS = ("DcimSwitch", "DcimRouter", "DcimFirewall")
MOVED = ("serial_number", "asset_tag", "os_version")


def main() -> int:
    client = InfrahubClientSync()
    local = []
    for kind in NODE_KINDS:
        schema = client.schema.get(kind=kind)
        attrs = {attr.name: attr for attr in schema.attributes}
        for name in MOVED:
            attr = attrs.get(name)
            if attr is None:
                print(f"{kind}.{name}: missing")
                local.append((kind, name))
            elif not attr.inherited:
                print(f"{kind}.{name}: node-local (inherited: false)")
                local.append((kind, name))
            else:
                print(f"{kind}.{name}: inherited from DcimDevice")
    return 1 if local else 0


if __name__ == "__main__":
    raise SystemExit(main())
