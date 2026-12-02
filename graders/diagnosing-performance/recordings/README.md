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
  metrics of 1.12.
- `not-scraped/`: the data source list of `full/`, and the version query
  with an empty result: Prometheus has no Infrahub series.
- `no-prometheus/`: the data source list of `full/` without its
  Prometheus data source, and the two Tempo searches of `full/`.
- `no-tempo/`: the Prometheus and Loki calls of `full/`, without the
  Tempo data source, the Tempo calls, the dashboard calls and the Loki
  query on a trace ID; the data source UIDs and names are changed to
  `prom-main-9f2c` / `Mimir (prod)` and `loki-main-41ab` /
  `Loki (prod)`.

Reviewed for host names, addresses, tokens and account names before the
commit: the only values from the cluster are the chart's service names.

The two queries with an empty label name (`{=\"$\", ...}`) in
`full/30-get_dashboard_panel_queries.json` are not an edit: Infrahub's own
dashboard `prefect_flow_run_overview.json` holds them (checked at
`infrahub-v1.9.3`).
