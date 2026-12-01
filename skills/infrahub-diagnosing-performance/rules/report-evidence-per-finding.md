---
title: Give the evidence of each finding
impact: CRITICAL
tags: report, evidence
---

## Give the evidence of each finding

Impact: CRITICAL

Each finding in the report names its evidence: the metric query and
its value, the trace ID, or the log line with its time. It also names
the data source the evidence came from.

### Why it matters

The operator acts on the report: adds task workers, raises a pool
size, rewrites a GraphQL query, or sends the report to OpsMill
support. Each of these needs proof they can open again in Grafana. A
finding without a query or a trace ID cannot be checked, and an
agent's guess reads exactly like a measured fact. The query also lets
the operator run it again after a fix, to see whether it worked.

### What to do

For each entry under Findings, write:

- what was found, in one sentence;
- the evidence, one of:
  - the exact metric query and the value it returned, with the time
    window;
  - the trace ID, and the span and duration that matter in it;
  - the log line, quoted, with its time;
- the data source, by name.

What you could not measure goes under "Not checked", not under
Findings. A conclusion drawn from several findings, such as the slow
component, points back to the findings it rests on.

### Compliant

```text
Findings
- The GraphQL operation DeviceInventory is the slowest request.
  Evidence: histogram_quantile(0.95, sum by (le, operation)
  (rate(infrahub_graphql_duration_seconds_bucket[5m]))) = 8.4 s for
  operation="DeviceInventory", 14:00-15:00 UTC.
  Data source: Prometheus (Local).
- 7.6 s of one DeviceInventory request is one database query.
  Evidence: trace 4bf92f3577b34da6a3ce929d0e0e4736, span
  execute_db_query_with_metadata, query_name NodeGetListQuery,
  7.6 s of 8.1 s. Data source: Tempo (Local).
```

### Non-compliant

```text
Findings
- DeviceInventory is slow, probably because of Neo4j.
- The database looks overloaded.
```

### Common mistakes

- A value without the query that produced it.
- "Probably" or "seems" with no measurement behind it.
- A trace described without its trace ID.
- A finding that names no data source, so the operator cannot tell
  which Grafana it came from.

Reference: [reference.md](../reference.md#report-format)
