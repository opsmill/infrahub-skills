from infrahub_sdk.transforms import InfrahubTransform


class Descriptions(InfrahubTransform):
    query = "device_interface_descriptions"

    async def transform(self, data):
        lines = []
        for edge in data["InfrahubDevice"]["edges"][0]["node"]["interfaces"]["edges"]:
            iface = edge["node"]
            peer = iface["connected_interface"]["node"]
            if peer:
                device = peer["device"]["node"]["name"]["value"]
                lines.append(
                    f"{iface['name']['value']} to {device} {peer['name']['value']}"
                )
        return "\n".join(lines)
