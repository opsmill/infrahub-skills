from infrahub_sdk import InfrahubClient

RUN_DEFINITION = """
# Server-side run of a registered Generator for chosen targets.
mutation RerunForTargets($generator: String!, $targets: [String!]!) {
  result: CoreGeneratorDefinitionRun(data: {id: $generator, nodes: $targets}) {
    ok
    task { id }
  }
}
"""


async def rerun_rack(client: InfrahubClient, generator_definition_id, rack_node_id, repair_branch):
    targets = [rack_node_id]
    payload = {"generator": generator_definition_id, "targets": targets}
    response = await client.execute_graphql(RUN_DEFINITION, payload, repair_branch)
    if not response["result"]["ok"]:
        raise RuntimeError("Generator run failed")
