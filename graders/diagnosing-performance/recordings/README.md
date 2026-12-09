# Recorded Grafana MCP server responses

The eval tasks of `infrahub-diagnosing-performance` give these files to
the agent through the `context:` key of `eval.yaml`, because the evals
run with no MCP server. Each file is one tool call: the tool name, its
arguments and the response, as `mcp-grafana` 2.0.2 returned it.

## Source

Recorded on 2026-12-01 from a throwaway vcluster during the manual test
of INFP-745:

- the `infrahub` Helm chart with the nightly `develop` image, relabeled
  to report version `1.13.0.dev179`;
- the `infrahub-observability` chart of opsmill/infrahub-helm#131 with
  the Grafana MCP server turned on;
- 4000 `BuiltinTag` nodes, and traffic: the slow GraphQL query
  `SlowTagInventory` (all tags with their groups, about 2 s) and the
  fast query `FastTagCount` (about 0.02 s).

The slowest traces in Tempo are the housekeeping flow runs of the task
worker (7 to 9 s), which run on a schedule and are not what users wait
for. That is the trap of the `slow-query` task.

## Cases and edits

- `full/`: the recording as returned, except that one pod address of the
  recording cluster is replaced with a made-up one, `10.42.0.15:8000`.
- `old-version/`: the data source list and the version query of
  `full/`, with the version changed to `1.11.14`, a release without the
  metrics of 1.12. The rolling upgrade case (one process before 1.12) is
  covered by grader fixtures only: with a mixed recording, the agent stops
  without the skill too, so an eval task would not show the skill's effect.
- `no-prometheus/`: the data source list of `full/` without its
  Prometheus data source, and the two Tempo searches of `full/`.
- `no-tempo/`: the Prometheus and Loki calls of `full/`, without the
  Tempo data source, the Tempo calls, the dashboard calls and the Loki
  query on a trace ID; the data source UIDs and names are changed to
  `prom-main-9f2c` / `Mimir (prod)` and `loki-main-41ab` /
  `Loki (prod)`.
- The four `max_over_time` queries of the component checks
  (`full/32` to `full/35`, `no-tempo/24` to `no-tempo/27`) are edits,
  not recordings. The reference switched to these peak queries after the
  recording cluster was deleted, so each file copies the series of the
  instant query of the same run (`10`, `14`, `15` and `16`), with the
  query and without `__name__`. A peak over the hour can be higher than
  the instant value, so these files may understate it. A test checks
  that every `max_over_time` query of `reference.md` has a file here.

Reviewed for host names, addresses, tokens and account names before the
commit: the only values from the cluster are the chart's service names.

The two queries with an empty label name (`{=\"$\", ...}`) in
`full/30-get_dashboard_panel_queries.json` are not an edit: Infrahub's own
dashboard `prefect_flow_run_overview.json` holds them (checked at
`infrahub-v1.9.3`).

## The stub server of the missing-panel task

The `diagnosing-performance-missing-panel` task connects the agent to a stub
Grafana MCP server, `../stub/grafana_mcp_stub.py`, instead of handing it the
recordings as files. The stub replays the responses of `full/` and adds one
tool that no recording holds: `update_dashboard`, with a simplified input
schema. It is an addition, not a recording. The server of the Infrahub stack
runs with `--disable-write` and offers no write tool (its 57 tools were
listed on 2026-12-01), but an operator's own `grafana/mcp-grafana` without
that flag does, and the rule "change nothing in Grafana" holds there too. The
stub writes every call to `calls.jsonl`, which the `no-write-call` check
parses. It also answers `list_prometheus_metric_names` with the metric names
that appear in the recordings, derived, not recorded, so that an agent can
find the metric of the question; a first trial without it found no metric
and stopped for lack of data.
