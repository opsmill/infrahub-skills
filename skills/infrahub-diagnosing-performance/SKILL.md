---
name: infrahub-diagnosing-performance
description: >-
  Find which component of a running, self-hosted Infrahub instance is
  slow from its live metrics, traces and logs via a Grafana MCP server.
  TRIGGER when: the user says Infrahub, its web interface, its API,
  GraphQL queries, a generator or the task workers are slow, feel slow
  or got slower; asks which component, query or flow is slow; asks
  which Infrahub metric, span, log line or Grafana dashboard panel
  shows latency, load, queues, locks or database time, or what to add
  when no panel shows it; asks how to query those Infrahub metrics,
  even with a PromQL, TraceQL or LogQL question.
  DO NOT TRIGGER when: the user has a collected infrahub-collect bundle
  or pasted bundle contents (use infrahub-analyzing-diagnostics), no
  Grafana MCP server is connected or they want a bundle collected (use
  infrahub-collecting-diagnostics), the question is about the data
  stored in Infrahub (use infrahub-analyzing-data), or a PromQL, TraceQL
  or LogQL question that names no Infrahub metric, component or
  slowness (use grafana/skills).
metadata:
  version: 1.4.0
  author: OpsMill
---

# Infrahub Performance Diagnosis

## Overview

Users report that an Infrahub instance is slow, and the operator
does not know which dashboard, metric or trace answers the question.
This skill runs a fixed sequence of checks against the instance's own
observability stack, through the tools of a Grafana MCP server
(`grafana/mcp-grafana`), and names the slow component: Neo4j, the API
server, the task workers, or the code of a generator. It writes a
report where each finding names the metric query, the trace ID or the
log line it comes from, so the operator can open the same evidence in
Grafana.

The skill only reads. It never tries to change Grafana, also when the
server offers write tools: when the shipped dashboards do not answer a
question, it describes the panel the operator can add by hand.

The skill holds Infrahub knowledge only: which metric, span or log
field answers which question, and in which order to read them.
General help with PromQL, TraceQL and LogQL is the job of
[`grafana/skills`](https://github.com/grafana/skills).

## When to Use

Trigger this skill when the user says things like:

- "Which component of Infrahub is slow?"
- "Why is Infrahub slow today?"
- "The web interface takes 20 seconds to load a device list. Why?"
- "Our generator runs take much longer than last week."
- "Are the task workers saturated?"
- "Read the Infrahub traces in Grafana and tell me what is slow."
- "Which dashboard panel shows the late flow runs per work queue? If
  none does, what should I add?"
- "Infrahub GraphQL feels slow. How does `histogram_quantile` work,
  and which metric shows the slow queries?"

Do not trigger when:

- The user has a collected `infrahub-collect` bundle, or pastes its
  contents: use `infrahub-analyzing-diagnostics`, which works offline
  from the bundle.
- No Grafana MCP server is connected, or the user wants a bundle,
  whatever is connected: use `infrahub-collecting-diagnostics`, whose
  bundle can carry the traces of a slowness.
- The question is about the infrastructure data stored in Infrahub:
  use `infrahub-analyzing-data`.
- The question is PromQL, TraceQL or LogQL help that names no
  Infrahub metric, component or slowness: point to `grafana/skills`
  ([rules/no-generic-query-help.md](rules/no-generic-query-help.md)).

## Before you start

The skill needs the tools of a Grafana MCP server connected to the
Grafana that holds Infrahub's metrics, traces and logs. Check that the
tools `list_datasources` and `query_prometheus` are available. When
they are not, stop and tell the user how to connect one, from
[reference.md](reference.md#connect-an-ai-assistant-to-the-grafana-mcp-server).
Do not try to read the data another way, for example with `curl` to
Prometheus or `kubectl logs`: the report would have no evidence the
operator can open in Grafana.

## Questions about PromQL, TraceQL or LogQL

When the user asks how a query function or the query language works,
even with "teach me" or "explain in detail", keep that part to two or
three sentences per function and point to
[`grafana/skills`](https://github.com/grafana/skills), then give the
Infrahub metric and its query from [reference.md](reference.md). Keep
the whole answer within the word limit that
[rules/no-generic-query-help.md](rules/no-generic-query-help.md)
states. A tutorial here repeats
`grafana/skills` and goes out of date; the Infrahub metric name, which
a model often gets wrong from memory, is what only this skill gives.

## Workflow

Run the steps in this order. Each step decides what the next one
reads, so a skipped step gives a wrong component. The order and the
stop conditions are in
[rules/follow-check-order.md](rules/follow-check-order.md).

### 1. Find the data sources

List the Grafana data sources and pick the Prometheus, Tempo and Loki
ones by their type, never by a fixed UID: an operator's own Grafana
uses other UIDs than the shipped stack. Without Prometheus, stop before
any query. Name the missing source in Data sources and put
`Run: stopped | Searches: none` on its own line there. This distinguishes
a skipped search from one that returned no results.

If only Tempo or Loki is missing, note which checks cannot run and run
the others. See
[rules/check-datasources-first.md](rules/check-datasources-first.md).

### 2. Check the Infrahub version

Read `infrahub_info` from the Prometheus data source of step 1, before
any other query. On a version older than the one
[rules/check-version-first.md](rules/check-version-first.md) supports,
during a rolling upgrade that still runs one, or when `infrahub_info`
has no series, stop and write a report with the Instance section only,
as that rule says.

### 3. Compare durations

Read the API request and GraphQL durations and the flow run start
delay for the time
window the user names, or the last hour by default. This tells you
whether users wait on API requests, on background work in the task
workers, or on both, and which request, GraphQL operation or flow is
the slowest. Queries are in
[reference.md](reference.md#step-3-durations).

### 4. Find the slow component

Read the database, lock, connection pool, admission and task worker
metrics, and decide the component with the table in
[reference.md](reference.md#step-4-component). Name one component, or
"not found" when no metric stands out.

### 5. Open a slow trace

Search Tempo for a slow trace of the request, GraphQL operation or
flow found in steps 3 and 4. Read where its time went: the
`execute_graphql` span, the `execute_db_query_with_metadata` spans and
their `query_name`, the flow run spans. When no trace was sampled, say
so in "Not checked" with the next step from
[reference.md](reference.md#no-trace-was-sampled).

### 6. Read the logs of that trace

Search Loki for the lines that carry the trace ID of step 5. Tempo
prints some IDs without their leading zeros, while the log lines carry
all 32 characters: keep Tempo's form for every Tempo call, and use the
padded form for Loki ([reference.md](reference.md#trace-ids-in-tempo-and-in-loki)). Loki
keeps logs 24 hours in the shipped stack, so a trace older than that
has no lines; say so in "Not checked".

### 7. Write the report

Write the report in the format of
[reference.md](reference.md#report-format). Each finding names its
evidence: the metric query and its value, the trace ID, or the log
line with its time, and the data source
([rules/report-evidence-per-finding.md](rules/report-evidence-per-finding.md)).
Before you fill "Missing panels", search the shipped dashboards and
read their panel queries; this search is part of the step, not an
option. When a question has no panel there, describe the query, the
panel type and the data source by name and type, and change nothing
in Grafana
([rules/describe-missing-panel.md](rules/describe-missing-panel.md)).

## Rule Categories

| Prefix | Category | Description |
| ------ | -------- | ----------- |
| check | Preconditions | Data sources by type, then the version before any other query |
| follow | Order | Durations, component, trace, logs |
| report | Reporting | Evidence for each finding |
| describe | Missing panels | Describe the panel; change nothing in Grafana |
| no | Scope | Infrahub knowledge only; general query help goes to `grafana/skills` |

See [rules/_sections.md](rules/_sections.md) for the full index.

## Supporting References

- [reference.md](reference.md): the metrics, spans and log fields
  for each step, the component table, the shipped dashboards, the
  report format, and how to connect an AI assistant. **Read it in
  steps 1 to 7.**
- [examples.md](examples.md): a full report for a slow GraphQL
  query, a report for a version before 1.12, and a report with a
  missing Tempo data source.
- [../infrahub-common/rules/workflow-information-priority.md](../infrahub-common/rules/workflow-information-priority.md):
  skill content first; how to consult `docs.infrahub.app` on a gap.

## Anti-patterns

- **Starting with a trace.** One slow trace can be noise. The
  durations and the component metrics say what is slow for all users;
  the trace then explains it.
- **A data source UID from memory.** `localprometheus` exists only in
  the shipped stack. Read the UID from `list_datasources`.
- **A finding with no evidence.** "Neo4j seems slow" helps nobody.
  Give the query, the value and the data source.
- **Trying to create a dashboard.** The stack's server has no write
  tool, so an attempt fails; an operator's own server may have one, and
  a change there is one nobody reviewed. Describe the panel instead.
- **Teaching PromQL.** Write the Infrahub queries the checks need;
  send general query questions to `grafana/skills`.
