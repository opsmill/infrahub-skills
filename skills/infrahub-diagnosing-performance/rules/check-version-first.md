---
title: Check the Infrahub version first
impact: CRITICAL
tags: version, preconditions, infrahub_info
---

## Check the Infrahub version first

Impact: CRITICAL

Read `infrahub_info` right after you find the Prometheus data source,
before any other query. When a process runs a version before 1.12, or
when `infrahub_info` has no series at all, stop.

### Why it matters

Infrahub 1.12.0 added metrics that the checks read: the flow run start
delay, the flow runs in progress, the connection wait and the
connection pool size (checked in the source of `infrahub-v1.11.0` and
`infrahub-v1.12.0`). On an earlier version these queries return no
data, and a report built on them names a wrong component, or says "not
found" when the real cause is the version. `infrahub_info` exists in
earlier versions too, so the version is always readable.

When `infrahub_info` has no series, the Prometheus data source does not
scrape Infrahub, so every later reading would describe something else.

### What to do

1. Run `count by (version) (infrahub_info)` on the Prometheus data
   source found by `list_datasources`. The query needs its UID, which
   is why the data sources come first.
2. No series at all: write the report with the Instance section only.
   Say that this Prometheus does not scrape Infrahub, and that the
   operator must add the API server and the task workers to its scrape
   targets. Do not guess a version, and run no other query.
3. Compare the major and minor numbers of each version with 1.12. A
   development or pre-release build of 1.12 or later counts.
4. Several versions at once (a rolling upgrade): report each one with
   its process count. If any is before 1.12, stop as in step 5,
   because those processes lack the metrics. If all are 1.12 or later,
   go on and name the upgrade in the Instance section.
5. Before 1.12: write the report with the Instance section only. Give
   the version found, and say that the skill supports 1.12 and later
   and that the operator must upgrade. Run no other query.
6. 1.12 or later: put the version in the Instance section and go on.

### Compliant

```text
Instance
- Infrahub version: 1.11.14 (infrahub_info, 3 processes), read from Prometheus.
- This skill supports Infrahub 1.12 and later, because the metrics it reads were added in 1.12. Upgrade to 1.12 or later, then ask again. No other check ran.
```

### Non-compliant

```text
Instance
- Infrahub version: 1.11.14

Slow component: Neo4j
Findings
- infrahub_task_flow_run_start_delay_seconds returned no data, so the
  task workers are not the problem.
```

### Common mistakes

- Reading the version after the durations, so the report already has
  findings from metrics that do not exist in that version.
- Guessing the Prometheus UID to read the version before listing the
  data sources.
- Reading "no data" for a 1.12 metric as "no problem".
- Going on when `infrahub_info` is empty, and reporting on another
  workload's metrics as if they were Infrahub's.
- Comparing versions as text: `1.9` is earlier than `1.12`.

Reference: [reference.md](../reference.md#step-2-version)
