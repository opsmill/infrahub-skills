---
title: Check the Infrahub version first
impact: CRITICAL
tags: version, preconditions, infrahub_info
---

## Check the Infrahub version first

Impact: CRITICAL

Read `infrahub_info` right after you find the Prometheus data source,
before any other query. When the instance runs a version before 1.13,
stop and say that the operator must upgrade to 1.13 or later.

### Why it matters

Infrahub 1.13 added and changed the metrics the checks read: the flow
run start delay, the flow runs in progress, the connection wait and
correct durations when the API server runs several processes. On an
earlier version, these queries return nothing or wrong values. A
report built on them names a wrong component, or says "not found" when
the real cause is the version. `infrahub_info` exists in earlier
versions too, so the version is always readable.

### What to do

1. Run `count by (version) (infrahub_info)` on the Prometheus data
   source found by `list_datasources`. The query needs its UID, which
   is why the data sources come first.
2. Compare the major and minor numbers with 1.13. A pre-release of
   1.13 counts as 1.13.
3. Before 1.13: write the report with the Instance section only. Give
   the version found, and say that the skill supports 1.13 and later
   and that the operator must upgrade. Run no other query.
4. 1.13 or later: put the version in the Instance section and go on.
5. No `infrahub_info` series at all: the Prometheus data source does
   not scrape Infrahub. Say so; do not guess a version.

### Compliant

```text
Instance
- Infrahub version: 1.12.4 (infrahub_info, 6 processes)
- This skill supports Infrahub 1.13 and later, because the metrics it
  reads were added or changed in 1.13. Upgrade to 1.13 or later, then
  ask again.
```

### Non-compliant

```text
Instance
- Infrahub version: 1.12.4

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
- Reading "no data" for a 1.13 metric as "no problem".
- Comparing versions as text: `1.9` is earlier than `1.13`.

Reference: [reference.md](../reference.md#step-2-version)
