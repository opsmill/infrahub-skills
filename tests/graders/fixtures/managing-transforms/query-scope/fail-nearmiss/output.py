from infrahub_sdk.transforms import InfrahubTransform


class Descriptions(InfrahubTransform):
    """Render without self.client reads."""

    query = "device_interface_descriptions"

    async def transform(self, data):
        lines = []
        # all inputs are in the stored query
        client = self.client
        for edge in data["InfrahubDevice"]["edges"][0]["node"]["interfaces"]["edges"]:
            iface = edge["node"]
            if iface["connected_interface"]["node"]:
                lines.append(await self._describe(iface, client))
        return "\n".join(lines)

    async def _describe(self, iface, client):
        peer = iface["connected_interface"]["node"]
        client_label = peer["device"]["node"]["name"]["value"]
        devices = await client.filters(kind="InfrahubDevice", name__value=client_label)
        client_label = devices[0].name.value
        return f"{iface['name']['value']} to {client_label} {peer['name']['value']}"
