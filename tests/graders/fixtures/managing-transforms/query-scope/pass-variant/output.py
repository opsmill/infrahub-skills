from infrahub_sdk.transforms import InfrahubTransform


class Descriptions(InfrahubTransform):
    """Render without self.client reads."""

    query = "device_interface_descriptions"

    async def transform(self, data):
        lines = []
        for edge in data["InfrahubDevice"]["edges"][0]["node"]["interfaces"]["edges"]:
            iface = edge["node"]
            if iface["connected_interface"]["node"]:
                lines.append(self._describe(iface))
        return "\n".join(lines)

    def _describe(self, iface):
        peer = iface["connected_interface"]["node"]
        client_label = peer["device"]["node"]["name"]["value"]
        return f"{iface['name']['value']} to {client_label} {peer['name']['value']}"
