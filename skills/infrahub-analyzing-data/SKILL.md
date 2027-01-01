---
name: infrahub-analyzing-data
description: >-
  Compares live Infrahub data with a policy or a design via the MCP server — finds compliance violations, drift and gaps.
  TRIGGER when: checking live data against a policy, naming convention, required value or capacity limit, detecting drift, finding missing or inconsistent data, producing ad-hoc reports that combine several kinds.
  When querying infrastructure data (which nodes exist, how many, how they are configured or connected, what depends on a node, what a change or failure affects): use the answer-infra-question skill of the Infrahub MCP server if it is available, otherwise TRIGGER this skill.
  DO NOT TRIGGER when: writing automated checks, building transforms, designing schemas, populating data files, planning an Infrahub version upgrade (use infrahub-planning-upgrades).
  ALWAYS pass the user's question verbatim as args — this skill runs in a forked context and cannot see the parent conversation. Invoking without args will fail.
context: fork
argument-hint: "[question about infrastructure data]"
metadata:
  version: 1.4.0
  author: OpsMill
---

## Overview

Expert guidance for comparing the live data of an
Infrahub instance with a policy or a design. This
skill uses the **Infrahub MCP server** to query and
correlate nodes of one or more kinds, and to report
which nodes do not comply, differ from the design or
have missing values.

Typical question patterns:

- **Compliance** — "Are all devices following
  the naming convention?"
- **Drift detection** — "Which realized devices
  differ from their topology design?"
- **Capacity** — "Which racks are over 80% full?"
- **Inventory gaps** — "Which devices have no
  platform or OS version recorded?"
- **Combined reports** — "Check the device names,
  platforms and loopback IPs of site PAR01, and
  report the results together."

The Infrahub MCP server can provide its own skill,
`answer-infra-question`, for questions that only look
up data. It does so when its operator turns on agent
skills. When `answer-infra-question` is not available,
this skill answers those questions too. If you receive
one as args, answer it:

- **Lookup** — "Which devices are in site PAR01, and
  how many are there?"
- **Service impact** — "Which services are hosted
  on devices in this rack?"
- **Maintenance windows** — "Which devices are
  currently in a maintenance window, and what
  depends on them?"
- **Change impact** — "What BGP sessions, services,
  and IPs depend on this prefix?"

For **automated, pipeline-enforced** checks that
block proposed changes, see
`../infrahub-managing-checks/SKILL.md`.
For **repeatable scheduled reports** exported as
artifacts, see `../infrahub-managing-transforms/SKILL.md`.

## Project Context

This skill runs in a forked subagent context and has no visibility into the
parent conversation. The user's question MUST be passed via arguments.

- If invoked with arguments (e.g., `/infrahub:analyzing-data Which devices have no platform assigned?`),
  treat the arguments as the question to answer.

- If invoked with **no arguments**, do **not** guess, do **not** use any example
  question from this file, and do **not** proceed. Return immediately with:

  > **Error:** No question was passed to `infrahub-analyzing-data`. This skill
  > runs in a forked context and requires the user's question as args. Re-invoke
  > with the question, e.g.
  > `Skill(skill="infrahub-analyzing-data", args="<the user's question>")`.

## When to Use

- Checking live data against a policy: a naming
  convention, a required value or a capacity limit
- Detecting drift between a design and the realized
  nodes
- Finding missing or inconsistent data across the
  inventory
- Producing one-time or on-demand reports that
  combine several kinds

When `answer-infra-question` is not available, also:

- Answering any other question about live data: which
  nodes exist, how many there are, and how they are
  configured or connected
- Finding what depends on a node, or what a change or
  a failure affects
- Exploring schema structure and data before writing
  a generator or check

## How It Works

The Infrahub MCP server exposes tools that let
Claude query Infrahub data directly.
The typical workflow:

1. **Query** — use MCP tools to fetch current state
   from Infrahub
2. **Correlate** — join, diff, or filter the data
   against a policy or second dataset
3. **Reason** — identify gaps, anomalies, or
   relationships
4. **Report** — surface findings with context and
   remediation hints

## Rule Categories

| Priority | Category | Prefix | Description |
| -------- | -------- | ------ | ----------- |
| CRITICAL | MCP Tools | `mcp-` | Available Infrahub MCP tools, invocation patterns, response structure |
| CRITICAL | Query Patterns | `query-` | GraphQL structures for fetching, filtering, and traversing relationships |
| HIGH | Correlation | `correlation-` | Joining, diffing, and reasoning over data from multiple queries |
| HIGH | Reporting Output | `reporting-` | Presenting findings: summaries, tables, per-object detail, remediation hints |
| MEDIUM | Approach Selection | `approach-` | When to use MCP analysis vs InfrahubCheck vs Transform |

## MCP Server Basics

When the Infrahub MCP server (v1.1.7) is connected,
Claude can call these tools.

**Read:**

- **`mcp__infrahub__get_nodes`** — List nodes of a
  kind with filtering/pagination (preferred typed
  read)
- **`mcp__infrahub__search_nodes`** — Find nodes of
  a kind by partial substring
- **`mcp__infrahub__get_schema`** — Discover schema
  kinds and their filters
- **`mcp__infrahub__query_graphql`** — Execute a
  read-only GraphQL query
- **`mcp__infrahub__get_session_info`** — Report the
  active session branch and instance address

**Write** (branch-isolated — land on an auto-created
`mcp/session-*` branch, never the default branch):

- **`mcp__infrahub__node_upsert`** — Create or update
  an object
- **`mcp__infrahub__node_delete`** — Delete an object
- **`mcp__infrahub__mutate_graphql`** — Run a GraphQL
  mutation for complex writes
- **`mcp__infrahub__propose_changes`** — Open a
  Proposed Change for human review
- **`mcp__infrahub__reset_session_branch`** — Reset or
  switch the active session branch

Full per-tool signatures (parameters, examples,
response shapes) and the branch model are in
[rules/mcp-tools.md](./rules/mcp-tools.md) — read
that before invoking any of these.

```graphql
# Example: find all devices in an active
# maintenance window
query MaintenanceDevices {
  MaintenanceWindow(status__value: "active") {
    edges {
      node {
        name { value }
        start_time { value }
        end_time { value }
        devices {
          edges {
            node {
              name { value }
              role { value }
              site {
                node { name { value } }
              }
            }
          }
        }
      }
    }
  }
}
```

## Typical Analysis Workflow

```text
1. Understand the question
   → "Which services depend on devices currently
      in a maintenance window?"

2. Identify the node types involved
   → MaintenanceWindow, DcimDevice, Service
     (or equivalent in your schema)

3. Query current state
   → mcp__infrahub__get_nodes per kind (typed), or
     mcp__infrahub__query_graphql — one query
     per node type, or combined

4. Correlate the data
   → Join across node types, filter, count, diff

5. Report findings
   → Summarize with counts, list affected objects,
     suggest next steps
```

## Supporting References

- **[examples.md](./examples.md)** — Analysis
  patterns (naming, VLAN, BGP, maintenance,
  service impact)
- **[../infrahub-common/graphql-queries.md](../infrahub-common/graphql-queries.md)**
  — GraphQL query writing reference
- **[../infrahub-common/infrahub-yml-reference.md](../infrahub-common/infrahub-yml-reference.md)**
  — .infrahub.yml project configuration
- **[../infrahub-managing-checks/SKILL.md](../infrahub-managing-checks/SKILL.md)**
  — Automated pipeline checks (for enforcement)
- **[../infrahub-managing-transforms/SKILL.md](../infrahub-managing-transforms/SKILL.md)**
  — Transforms for scheduled report artifacts
- **[../infrahub-common/rules/workflow-information-priority.md](../infrahub-common/rules/workflow-information-priority.md)**
  -- Skill content first; how to consult `docs.infrahub.app`
  on a genuine gap (e.g. deleting nodes)
- **[rules/](./rules/)** — Individual rules organized
  by category prefix
