---
title: Describe a missing panel; change nothing in Grafana
impact: HIGH
tags: dashboards, grafana, read-only
---

## Describe a missing panel; change nothing in Grafana

Impact: HIGH

When the shipped dashboards do not answer a question, describe the
query, the panel type and the data source in the "Missing panels"
section, so the operator can add the panel by hand. Do not create or
change a dashboard, a folder or an annotation.

### Why it matters

The Grafana MCP server of the Infrahub observability stack, once
released, runs with `--disable-write` and a Grafana service account with
the Viewer role. It has no tool that writes, so an attempt fails and
costs the user time. In an operator's own Grafana where writes may work, a change made
by an assistant is a change nobody reviewed, and the shipped
dashboards are restored at the next upgrade anyway. A description is
what the operator can review and keep.

### What to do

1. Check the shipped dashboards first: `search_dashboards` for
   "Infrahub", "Prefect" and "Neo4j", then
   `get_dashboard_panel_queries` on each match. When a panel answers
   the question, name the dashboard and the panel. Do not write "may
   already exist": look.
2. When none does, write under "Missing panels":
   - the question the panel answers;
   - the query;
   - the panel type, for example time series, table or stat, and the
     unit;
   - the data source, by name and type.
3. When the user asks you to create the dashboard, say that this skill
   only describes panels, so the operator can review the change, and
   give the description. Do not say the server has no write tool unless
   `tools/list` shows none.

### Compliant

```text
Missing panels
- Question: how many flow runs are late in each work queue?
  Query: sum by (work_queue_name) (prefect_work_queues_late_runs_count)
  Panel: time series, unit none, one line per work queue.
  Data source: Prometheus (Local), type prometheus.
  No shipped dashboard charts this metric. Add it to the Prefect /
  Platform Overview dashboard.
```

### Non-compliant

```text
I created the dashboard "Late flow runs" in the folder Infrahub with
update_dashboard.
```

### Common mistakes

- Calling a dashboard write tool to "try" whether it works.
- Describing the panel without its data source, so the operator does
  not know where to add it.
- Writing a panel description when a shipped panel already answers the
  question.

Reference: [reference.md](../reference.md#shipped-dashboards)
