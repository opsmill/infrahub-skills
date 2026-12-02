# Infrahub Performance Diagnosis Examples

Three reports in the format of
[reference.md](reference.md#report-format). The values are
illustrations; copy the structure, not the numbers.

## 1. One slow GraphQL query

The user asks: "Which component of Infrahub is slow?"

```text
Instance
- Infrahub version: 1.12.4 (infrahub_info, 5 processes)
- Window read: 2026-12-01 14:00 to 15:00 UTC

Data sources
- Prometheus: "Prometheus (Local)", type prometheus
- Tempo: "Tempo (Local)", type tempo
- Loki: "Loki (Local)", type loki

Slow component
- Neo4j (findings 1 to 3)

Findings
1. The GraphQL operation DeviceInventory is the slowest request.
   Evidence: histogram_quantile(0.95, sum by (le, operation, type,
   branch) (rate(infrahub_graphql_duration_seconds_bucket[1h]))) =
   8.4 s for operation="DeviceInventory", type="query",
   branch="main". Every other operation is below 0.3 s.
   Data source: Prometheus (Local).
2. One database query takes most of that time.
   Evidence: histogram_quantile(0.95, sum by (le, query)
   (rate(infrahub_db_query_execution_seconds_bucket[1h]))) = 7.9 s
   for query="NodeGetListQuery". Connection wait p95 = 0.002 s, so
   queries do not wait for a connection.
   Data source: Prometheus (Local).
3. In one slow request, the database query is 7.6 s of 8.1 s.
   Evidence: trace 4bf92f3577b34da6a3ce929d0e0e4736, span
   execute_graphql (operation DeviceInventory, 8.1 s), child span
   execute_db_query_with_metadata (query_name NodeGetListQuery,
   rows 48210, 7.6 s).
   Data source: Tempo (Local).
4. The task workers are not saturated.
   Evidence: histogram_quantile(0.95, sum by (le, queue)
   (rate(infrahub_task_flow_run_start_delay_seconds_bucket[1h]))) =
   0 s on queue="high", "medium" and "low".
   Data source: Prometheus (Local).

Not checked
- Log lines of trace 4bf92f3577b34da6a3ce929d0e0e4736: Loki has no
  Infrahub line with that trace ID; the API server does not write a
  log line for each GraphQL request.

Missing panels
- None. Findings 1 and 2 are on the "Details DB Query/GraphQL" row of
  the Infrahub Monitoring dashboard.
```

## 2. A version before 1.12

```text
Instance
- Infrahub version: 1.11.14 (infrahub_info, 6 processes)
- This skill supports Infrahub 1.12 and later, because the metrics it
  reads were added in 1.12. Upgrade to 1.12 or later, then ask again.
  No other check ran.
```

## 3. No Tempo data source, and a question without a panel

The user asks: "Why are generator runs slow? And show me the late
flow runs per work queue."

```text
Instance
- Infrahub version: 1.12.3 (infrahub_info, 4 processes)
- Window read: last hour, 2026-12-01 09:00 to 10:00 UTC

Data sources
- Prometheus: "Mimir (prod)", type prometheus
- Loki: "Loki (prod)", type loki
- Tempo: not found. The trace check and the log check did not run.

Slow component
- The task workers (findings 1 and 2)

Findings
1. Flow runs of the high queue wait about two minutes before a task
   worker starts them.
   Evidence: histogram_quantile(0.95, sum by (le, queue)
   (rate(infrahub_task_flow_run_start_delay_seconds_bucket[1h]))) =
   118 s for queue="high".
   Data source: Mimir (prod).
2. The task workers do not start more flow runs while the delay is
   high.
   Evidence: max_over_time(sum by (queue)
   (infrahub_task_flow_runs_in_progress)[1h:1m]) = 4 on
   queue="high", and max_over_time(prefect_work_queues_late_runs_count[1h])
   = 14.
   Data source: Mimir (prod).
3. The database is not the limit.
   Evidence: histogram_quantile(0.95, sum by (le, query)
   (rate(infrahub_db_query_execution_seconds_bucket[1h]))) = 0.04 s at
   most, and histogram_quantile(0.95, sum by (le)
   (rate(infrahub_db_connection_wait_seconds_bucket[1h]))) = 0.001 s.
   Data source: Mimir (prod).

Not checked
- Trace and logs of a slow generator run: no Tempo data source. Next
  step: add the Tempo data source of the stack to this Grafana, then
  ask again.

Missing panels
- Question: how many flow runs are late in each work queue?
  Query: sum by (work_queue_name) (prefect_work_queues_late_runs_count)
  Panel: time series, unit none, one line per work queue.
  Data source: Mimir (prod), type prometheus.
  No shipped dashboard charts this metric.
```
