---
title: Follow the order of the checks
impact: CRITICAL
tags: workflow, order, metrics, traces, logs
---

## Follow the order of the checks

Impact: CRITICAL

Run the checks in this order: data sources, version, durations,
component, trace, logs. Do not open a trace before the metrics have
named what is slow.

### Why it matters

Each step decides what the next one reads. The data source list gives
the UID that every query needs, and the version says whether the
metrics exist at all. The durations say whether
users wait on API requests or on flow runs, and which operation or
flow is slow. The component metrics say whether the time is in Neo4j,
the API server, the task workers or the code of a generator. Only then
does a trace explain one slow case. A trace opened first is one request
among thousands: it can be an outlier, and a report built on it names
the wrong component. The logs need the trace ID, so they come last.

### What to do

| Step | Reads | Stops the run when |
| ---- | ----- | ------------------ |
| 1. Data sources | `list_datasources`, by type | No Prometheus data source |
| 2. Version | `infrahub_info`, on the Prometheus data source of step 1 | A version that [check-version-first.md](check-version-first.md) does not support, or no `infrahub_info` series |
| 3. Durations | Request, GraphQL and flow run start delay durations | Never |
| 4. Component | Database, lock, connection pool, admission and task worker metrics | Never |
| 5. Trace | A slow trace in Tempo for what steps 3 and 4 found | Never; "Not checked" when no trace is found |
| 6. Logs | Loki lines with the trace ID of step 5 | Never; "Not checked" when no line is found |

The queries for each step are in
[reference.md](../reference.md#step-3-durations). Search the trace
with the operation, query name or flow that steps 3 and 4 found, not
with a generic "slowest trace" search.

### Compliant

```text
3. Durations: p95 of infrahub_graphql_duration_seconds by operation
   -> DeviceInventory at 8.4 s; all others below 0.3 s.
4. Component: p95 of infrahub_db_query_execution_seconds by query
   -> NodeGetListQuery at 7.9 s; connection wait 0.002 s -> Neo4j.
5. Trace: execute_graphql with span.operation = "DeviceInventory"
   and duration > 5s -> trace 4bf92f3577b34da6a3ce929d0e0e4736.
6. Logs: lines with that trace ID.
```

### Non-compliant

```text
1. Searched Tempo for the slowest trace of the last hour.
2. It spends 3 s in a lock, so the task workers are slow.
```

### Common mistakes

- Opening the slowest trace first and reasoning backwards from it.
- Skipping the durations because the user named a slow page; the
  metrics confirm which operation behind that page is slow.
- Searching Loki before a trace ID exists, with a free-text search
  that returns unrelated lines.

Reference: [reference.md](../reference.md)
