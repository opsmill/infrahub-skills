# Infrahub Performance Diagnosis Reference

The metrics, spans and log fields that answer each question, the
decision table for the slow component, the shipped dashboards, and the
report format. Metric and span names are those of the Infrahub versions
that [rules/check-version-first.md](rules/check-version-first.md) supports.

## Contents

- [Connect an AI assistant to the Grafana MCP server](#connect-an-ai-assistant-to-the-grafana-mcp-server)
- [Grafana MCP server tools](#grafana-mcp-server-tools)
- [Step 1: data sources](#step-1-data-sources)
- [Step 2: version](#step-2-version)
- [Step 3: durations](#step-3-durations)
- [Step 4: component](#step-4-component)
- [Step 5: trace](#step-5-trace)
- [Step 6: logs](#step-6-logs)
- [Trace IDs in Tempo and in Loki](#trace-ids-in-tempo-and-in-loki)
- [No trace was sampled](#no-trace-was-sampled)
- [Shipped dashboards](#shipped-dashboards)
- [Report format](#report-format)

## Connect an AI assistant to the Grafana MCP server

The Infrahub observability stack has a Grafana MCP server that is off
by default. It is not in a released Infrahub or observability chart at
the time of writing; until it is, use your own server (below). Once
released, the operator turns it on and sets the token that AI
assistants send:

| Installation | Turn it on | Token |
| ------------ | ---------- | ----- |
| Docker Compose | `COMPOSE_PROFILES=grafana-mcp` | `INFRAHUB_GRAFANA_MCP_TOKEN` |
| Helm chart `infrahub-observability` | `grafana-mcp-infrahub.enabled=true` | `grafana-mcp.serverAuth.token`, or an existing Secret in `grafana-mcp.serverAuth.tokenSecret.name` |

In Compose the server listens on `http://localhost:8100/mcp`. In Helm
the Service is `ClusterIP`; reach it with a port forward:

```bash
kubectl port-forward svc/<release>-grafana-mcp 8100:8000
```

With an observability stack that has no Grafana MCP server, or your
own Grafana, run [`grafana/mcp-grafana`](https://github.com/grafana/mcp-grafana)
yourself: point it at the Grafana that holds Infrahub's metrics,
traces and logs, with a service account of role Viewer, pass
`--disable-write` so it has no tool that changes Grafana, and require
a token from its callers. Its README gives the options.

Then each user adds the server to Claude Code:

```bash
claude mcp add --transport http grafana http://localhost:8100/mcp --header "Authorization: Bearer <token>"
```

Everything that Grafana returns through the server reaches the AI
model provider. Infrahub masks tokens, user names, email addresses,
client IP addresses and URL query strings in spans; Cypher text, URL
paths and GraphQL operation names stay readable.

## Grafana MCP server tools

The server of the observability stack, once released (see
[Connect an AI assistant](#connect-an-ai-assistant-to-the-grafana-mcp-server)),
runs with `--disable-write`, so it has no tool that creates, changes or
deletes anything in Grafana. An operator's own server may have write
tools; the skill does not use them. The skill uses these read tools:

| Tool | Used in |
| ---- | ------- |
| `list_datasources` | Step 1 |
| `query_prometheus` | Steps 2, 3 and 4 |
| `search_tempo_traces`, `get_tempo_trace` | Step 5 |
| `list_loki_label_names`, `list_loki_label_values`, `query_loki_logs` | Step 6 |
| `search_dashboards`, `get_dashboard_summary`, `get_dashboard_panel_queries` | Missing panels |

These are the names in `mcp-grafana` 2.0.2. Tool names can change
between releases. When a name in this table is missing, use the tool
with the same purpose from the tool list.

## Step 1: data sources

`list_datasources` returns each data source with its `type`. Pick by
type:

| Type | Needed for | Without it |
| ---- | ---------- | ---------- |
| `prometheus` | Steps 2, 3 and 4 | Stop: no check can run, not even the version |
| `tempo` | Step 5 | Steps 5 and 6 do not run, because step 6 needs a trace ID |
| `loki` | Step 6 | Step 6 does not run |

When two data sources have the same type, prefer the one whose data
has Infrahub series (`infrahub_info` returns a value), and name the
choice in the report. The shipped stack uses the UIDs
`localprometheus`, `localtempo` and `localloki`; an operator's own
Grafana uses others, which is why the UID comes from the list.

## Step 2: version

```promql
count by (version) (infrahub_info)
```

`infrahub_info` is always `1`; its `version` label is the Infrahub
version of each process. It exists in older versions too, so an older instance
still answers with its version. The supported versions, and what to do
with no series or with several versions at once, are in
[rules/check-version-first.md](rules/check-version-first.md).

## Step 3: durations

Read the 95th percentile over the window, by the label that names
what is slow. The queries below use `[1h]` for the default window, the
last hour; use the length of the window the user names.

| Question | Query |
| -------- | ----- |
| Which API path is slow | `histogram_quantile(0.95, sum by (le, method, path) (rate(infrahub_request_duration_seconds_bucket[1h])))` |
| Which GraphQL operation is slow | `histogram_quantile(0.95, sum by (le, operation, type, branch) (rate(infrahub_graphql_duration_seconds_bucket[1h])))` |
| Do flow runs wait for a task worker | `histogram_quantile(0.95, sum by (le, queue, flow) (rate(infrahub_task_flow_run_start_delay_seconds_bucket[1h])))` |
| Are API requests failing | `sum by (path, status_code) (rate(infrahub_requests_total{status_code=~"5.."}[1h]))` |

The `operation` label of the GraphQL metrics is the GraphQL operation
name the client sent (empty when it sent none), and it is the value
to search in Tempo in step 5.

A percentile cannot be higher than the highest bucket of its
histogram. A value equal to that bucket (1200 s for requests, 300 s
for database queries) means "at least that long".

## Step 4: component

Read these metrics over the same window, then use the table. A gauge
holds only its last value, so read its peak over the window with
`max_over_time`: an instant value at the end of the window misses a
queue that filled and emptied earlier.

| Metric | What it tells |
| ------ | ------------- |
| `histogram_quantile(0.95, sum by (le, query) (rate(infrahub_db_query_execution_seconds_bucket[1h])))` | Which database query is slow, by its query name |
| `infrahub_db_reference_query_stress_ratio_median` | Database stress; `1.0` means none |
| `histogram_quantile(0.95, sum by (le) (rate(infrahub_db_connection_wait_seconds_bucket[1h])))` | Queries waiting for a connection in the driver pool |
| `max_over_time(infrahub_db_last_connection_pool_usage[1h])` against `infrahub_db_connection_pool_size` | A process that uses all its connections (one series per process) |
| `histogram_quantile(0.95, sum by (le, lock) (rate(infrahub_lock_acquire_seconds_bucket[1h])))` | Lock contention, by lock name |
| `sum by (priority, reason) (increase(infrahub_admission_rejected_total[1h]))`, `max_over_time(infrahub_admission_waiters[1h])` | The API server rejects or queues requests under load |
| `max_over_time(sum by (queue) (infrahub_task_flow_runs_in_progress)[1h:1m])` | The most flow runs the task workers ran at once; sum first, then take the peak, because each worker process and flow has its own series and their peaks are not at the same time |
| `max_over_time(prefect_work_queues_late_runs_count[1h])` | Flow runs past their start time (needs the Prefect exporter) |

| Component | Signs |
| --------- | ----- |
| Neo4j | Database query durations are high while connection wait is low |
| API server | Requests are rejected or wait for admission, or connection wait is high because a process uses all its pool, while database query durations are normal |
| Task workers | The flow run start delay is high and late runs peak above zero, while the peak of flow runs in progress stays low: the workers do not start more work |
| API server code | One GraphQL operation or API path is slow, its database queries are fast, and nothing waits for admission or a connection: the time is in the resolvers that build the response, often many relationship fields on many nodes (confirm with the trace) |
| Code of a generator | The flow run of a generator is long, its start delay is low, and its database queries are fast: the time is spent in the generator code itself. Infrahub has no flow run duration metric: take the duration from the task worker trace of step 5 |
| Not found | No metric above stands out in the window. Say so, and give the window read |

When the signs disagree, the database query durations decide. A
stress ratio (`infrahub_db_reference_query_stress_ratio_median`) above
`1.0` with normal query durations is a finding, not a Neo4j sign.

A slow lock is a finding, not a component: name the lock, and name
the component of the work that holds it, from the trace.

## Step 5: trace

Search the Tempo data source with TraceQL. The service names are
`infrahub-server` (API server) and `infrahub-task-worker`.

| To find | TraceQL |
| ------- | ------- |
| A slow request of a GraphQL operation | `{ resource.service.name = "infrahub-server" && name = "execute_graphql" && span.operation = "<operation>" && duration > 1s }` |
| A slow database query | `{ name = "execute_db_query_with_metadata" && duration > 500ms }` |
| A slow flow run | `{ resource.service.name = "infrahub-task-worker" && duration > 30s }` |

Use the duration found in step 3 as the threshold. In one trace,
read:

- the `execute_graphql` span: its `operation`, `name`, `branch` and
  `type` attributes, and its duration;
- the `execute_db_query_with_metadata` spans: `query_name`, `query`
  (the Cypher text) and `rows`. Sum their durations: when they cover
  most of the request, the time is in Neo4j;
- the flow run spans of the task worker, which join the trace of the
  API request that started them.

A span's self time (its duration minus the time of its children) shows
where the code itself spent the time.

Use the trace ID as the Tempo search printed it, in `get_tempo_trace`
and in `trace:id`, even when it has fewer than 32 characters (see
[Trace IDs in Tempo and in Loki](#trace-ids-in-tempo-and-in-loki)).

Read one trace with `get_tempo_trace`. When it fails, for example with
`tempo API returned 404` (seen with Tempo 2.5.0, the version of the
`infrahub-observability` Helm chart at the time of writing), read the
trace with TraceQL searches on its ID instead, and say so in "Not
checked":

```text
{ trace:id = "<trace_id>" && name = "execute_db_query_with_metadata" } | select(span.query_name, span.rows)
```

## Step 6: logs

Infrahub writes the trace ID in the `trace_id` field of each log line
written during a sampled request or flow run, as 32 lowercase
hexadecimal characters; pad the ID from Tempo to that form (see
[Trace IDs in Tempo and in Loki](#trace-ids-in-tempo-and-in-loki)).
Find the labels of the
Infrahub streams with `list_loki_label_names` and
`list_loki_label_values` first, then filter on the trace ID. In the
Helm chart, the `container` label is `infrahub-server` or
`infrahub-task-worker`:

```logql
{<label that selects the Infrahub streams>} |= "<trace_id>"
```

Do not search every stream, for example with `{service_name=~".+"}`:
Tempo logs each search it serves, with the trace ID in it, so the
result fills with Tempo's own lines. The API server does not log each
GraphQL request (observed on `1.12.5.dev179`), so the trace of a GraphQL
query can have no Infrahub log line; report that under "Not checked".

The shipped stack keeps logs 24 hours. Flow run logs that Prefect
sends to its own API have no `trace_id` and are not in this result.

## Trace IDs in Tempo and in Loki

Tempo search results drop the leading zeros of a trace ID, so an ID
can have 31 characters or fewer, while Infrahub writes all 32
characters in the `trace_id` field of its log lines. Checked on Tempo
2.5.0 with a trace whose ID starts with 0:

| Where | ID as Tempo prints it (`d3f0024a…`, 31 characters) | ID padded to 32 characters (`0d3f0024a…`) |
| ----- | -------------------------------------------------- | ----------------------------------------- |
| TraceQL `{ trace:id = "<id>" }` | Finds the trace | Finds nothing |
| Loki `\|= "trace_id=<id>"` (exact field) | Finds nothing | Finds the lines |
| Loki `\|= "<id>"` (any text) | Finds the lines | Finds the lines |

So keep Tempo's form for Tempo, and add zeros on the left up to 32
characters for Loki, which works with both Loki filters.

## No trace was sampled

Tracing records a share of new traces, 10% by default
(`INFRAHUB_TRACE_SAMPLE_RATIO`), so a slow request can have no trace.
The next step, in the report's "Not checked" section:

- a super admin raises the sampling ratio for a limited time, without
  a restart (a restart can remove the slow behavior). The calls, and
  the one that restores the ratio, are in
  [../infrahub-collecting-diagnostics/rules/create-traces.md](../infrahub-collecting-diagnostics/rules/create-traces.md);
- the operator asks again after the slowness happens.

## Shipped dashboards

The observability stack provisions these dashboards. Before you write
"Missing panels", search them with `search_dashboards` (search for
"Infrahub", "Prefect" and "Neo4j", not only one word) and read the
panel queries with `get_dashboard_panel_queries`: a question that a
shipped panel answers is not a missing panel.

| Dashboard | UID | Answers |
| --------- | --- | ------- |
| Infrahub Monitoring | `Kn5xm-gZ3` | Request, GraphQL, database query and lock durations. From Infrahub 1.12.0 it also has the Connection Pool and Priority Queues rows; an older copy of the dashboard, such as the one in the Helm chart at the time of writing, does not |
| Neo4j | `neo4j-complete1` | Neo4j server metrics |
| Prefect / Flow Runs Overview | `prefect-flow-runs-overview` | Flow run states |
| Prefect / Platform Overview | `prefect-platform-overview` | Work queues and work pools |

No shipped dashboard charts `prefect_work_queues_late_runs_count`.

## Report format

Write the sections in this order. Leave none out; write "None" in a
section with nothing in it.

1. **Instance.** Infrahub version from `infrahub_info`, and the time
   window read. On an unsupported version, or with no `infrahub_info`
   series, the
   report has only this section
   ([rules/check-version-first.md](rules/check-version-first.md)).
   With no Prometheus data source, the report has only this section
   and Data sources
   ([rules/check-datasources-first.md](rules/check-datasources-first.md)).
2. **Data sources.** The Prometheus, Tempo and Loki data sources
   found, by name and type. For each missing one, the checks that did
   not run. When Prometheus is missing, write
   `Run: stopped | Searches: none` once on its own line in Data sources.
3. **Slow component.** One of: Neo4j, the API server, the task
   workers, the code of a generator, or "not found".
4. **Findings.** One entry per finding, each with:
   - what was found, in one sentence;
   - its evidence: the metric query and its value, the trace ID, or
     the log line with its time. Quote only the part of a log line or
     query that the finding needs, and keep `[MASKED]` values as they
     are: the operator may share the report further;
   - the data source it came from.
5. **Not checked.** Each check that did not run, with the reason and
   the next step.
6. **Missing panels.** For each question the shipped dashboards do
   not answer: the query, the panel type and the data source.
