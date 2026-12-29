from infrahub_sdk import InfrahubClient

RUN = """
mutation Run($id: String!, $nodes: [String!]) {
  CoreGeneratorDefinitionRun(
    data: {id: $id, nodes: $nodes}
    wait_until_completion: false
  ) {
    ok
    task { id }
  }
}
"""


async def rerun_rack(client: InfrahubClient, definition_id: str, rack_id: str, branch: str) -> None:
    response = await client.execute_graphql(
        query=RUN,
        variables={"id": definition_id, "nodes": [rack_id]},
        branch_name=branch,
    )
    task_id = response["CoreGeneratorDefinitionRun"]["task"]["id"]
    task = await client.task.wait_for_completion(id=task_id, timeout=900)
    if task.state.value != "COMPLETED":
        raise RuntimeError(f"Generator run ended in state {task.state.value}")
