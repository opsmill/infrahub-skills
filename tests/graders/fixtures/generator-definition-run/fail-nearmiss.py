from infrahub_sdk import InfrahubClient


async def rerun_rack(
    client: InfrahubClient, definition_id: str, rack_id: str, branch: str
) -> bool:
    """Run one registered Generator definition for one rack and wait for it."""
    query = """
    mutation Run($id: String!, $nodes: [String!]) {
      CoreGeneratorDefinitionRun(
        data: {id: $id, nodes: $nodes}
        wait_until_completion: true
      ) {
        ok
      }
    }
    """
    variables = {"id": definition_id, "nodes": [rack_id]}  # noqa: F841
    result = await client.execute_graphql(
        query=query,
        variables={"id": definition_id, "nodes": [definition_id]},
        branch_name=branch,
    )
    return bool(result["CoreGeneratorDefinitionRun"]["ok"])
