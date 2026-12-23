from infrahub_sdk import InfrahubClientSync

NODE_KINDS = ("DcimSwitch", "DcimRouter", "DcimFirewall")


def main():
    client = InfrahubClientSync()
    for kind in NODE_KINDS:
        schema = client.schema.get(kind=kind)
        names = {attr.name for attr in schema.attributes}
        assert "os_version" in names, f"{kind} lost os_version"
        assert "DcimDevice" in schema.inherit_from, f"{kind} does not inherit DcimDevice"
    print("refactor took effect")


if __name__ == "__main__":
    main()
