---
title: Testing Generators
impact: LOW
tags: testing, infrahubctl, commands
---

## Testing Generators

Impact: LOW (reference)

`infrahubctl generator` runs a generator locally
against a real server, bypassing the dispatcher but
preserving the tracking context.

### Why it matters

A local run lets you iterate on generator code
without a proposed change. To run a registered
definition on the server from a script instead, see
[Run a registered definition from code](#run-a-registered-definition-from-code).
The same tracking behavior applies to a local run, so a
half-finished local run still deletes objects the
previous full run created. Passing the target's key
attribute on the command line (e.g.,
`name=dc-topology-1`) is what supplies the GraphQL
variable defined in `parameters` — omitting it makes
the query return zero rows and the generator looks
like it ran cleanly while doing nothing.

### Prerequisites

All commands below require a running Infrahub server,
with one exception: `infrahubctl generator --list` reads
the local `.infrahub.yml` and never contacts the server.
Verify connectivity first:

```bash
infrahubctl info
```

See [Server Connectivity Check](../../infrahub-common/rules/connectivity-server-check.md)
for troubleshooting.

### Commands

```bash
# List the generators declared in .infrahub.yml.
# Local only: this never contacts the server, so it says
# nothing about whether the config loaded or the target
# group resolved.
infrahubctl generator --list

# Run a generator locally
infrahubctl generator create_dc \
  --branch=my-branch name=dc-topology-1

# Generators also run automatically:
# - When target objects change in proposed changes
#   (if execute_in_proposed_change=True).
# - After branch merges (if execute_after_merge=True).
# - From event rules (Infrahub 1.3.0 and later).
# See "Execution Triggers" in architecture-components.md.
```

### Run a registered definition from code

A script with an Infrahub client can ask the server
to run a registered definition for chosen targets.
No checkout, proposed change or event rule is
needed. infrahub-sdk 1.25.0 has no client method
for this. Send the `CoreGeneratorDefinitionRun`
mutation with `execute_graphql`. Calling the
Generator class's own `run()` executes the code
locally instead.

```python
RUN_DEFINITION = """
mutation Run($id: String!, $nodes: [String!]) {
  CoreGeneratorDefinitionRun(
    data: {id: $id, nodes: $nodes}
    wait_until_completion: true
  ) { ok }
}
"""

async def run_for_target(client, definition_id: str, target_id: str, branch: str) -> bool:
    result = await client.execute_graphql(
        query=RUN_DEFINITION,
        variables={"id": definition_id, "nodes": [target_id]},
        branch_name=branch,
        timeout=900,
    )
    return result["CoreGeneratorDefinitionRun"]["ok"]
```

- `id` is the definition's ID. `nodes` lists the
  target IDs to run, each a member of the
  definition's target group. An empty list runs every
  member. Infrahub skips nonmembers, so `ok: true`
  alone does not prove the target ran.
- Declare `$nodes` as `[String!]`. The input field
  takes non-null strings, so a `[String]` variable
  fails validation.
- The run uses the branch of the request, so pass
  `branch_name` on the call.
- `wait_until_completion: true` (the default) returns
  when the run ends. Set `timeout` in seconds for the
  expected run time. The SDK defaults to 60 seconds.
  A request timeout does not cancel the server run.

### Debugging Tips

- Use `self.logger` inside `generate()` for operation
  tracking
- Test with a small design first (1-2 elements) before
  scaling
- Check that the target group exists and has
  members
- Verify query variables match `parameters` mapping in
  `.infrahub.yml`

Reference:
[Infrahub CLI Docs](https://docs.infrahub.app)
