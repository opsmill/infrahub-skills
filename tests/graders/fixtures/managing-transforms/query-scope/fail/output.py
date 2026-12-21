from infrahub_sdk.transforms import InfrahubTransform


class Descriptions(InfrahubTransform):
    query = "device_interfaces"

    async def transform(self, data):
        lines = []
        for edge in data["InfrahubDevice"]["edges"][0]["node"]["interfaces"]["edges"]:
            iface = edge["node"]
            peer = await self.client.get(
                kind="InfrahubInterface",
                id=iface["description"]["value"],
                include=["device"],
            )
            lines.append(
                f"{iface['name']['value']} to {peer.device.peer.name.value} {peer.name.value}"
            )
        return "\n".join(lines)
