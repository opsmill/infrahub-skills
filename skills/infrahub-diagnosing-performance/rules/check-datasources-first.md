---
title: Find the data sources by type, before any query
impact: CRITICAL
tags: datasources, preconditions, prometheus, tempo, loki
---

## Find the data sources by type, before any query

Impact: CRITICAL

List the Grafana data sources and pick the Prometheus, Tempo and Loki
ones by their `type`, never by a fixed UID. This is the first step:
every later query, the version check included, needs a UID from this
list. Name each missing source and the checks it stops. Without
Prometheus, stop here.

### Why it matters

The shipped stack uses the UIDs `localprometheus`, `localtempo` and
`localloki`. An operator who reads Infrahub's data from their own
Grafana has other UIDs. A query sent to a UID from memory fails, and
the failure looks like "no data", which reads as "no problem". A
missing Tempo or Loki is normal in some setups: the report must say
which checks did not run, so the operator does not take a partial
diagnosis for a complete one.

### What to do

1. Call `list_datasources`.
2. Pick one data source of each type: `prometheus`, `tempo`, `loki`.
   When two have the same type, prefer the one with Infrahub series
   and name the choice.
3. Use the UID from the list in every later query.
4. In the Data sources section of the report, list each one found by
   name and type.
5. For each missing type, write which checks did not run:
   - no Prometheus: stop before the version check or any trace or log
     search. Record the stop in Data sources using the
     [report format](../reference.md#report-format).
   - no Tempo: the trace and log checks do not run, because the log
     check needs a trace ID;
   - no Loki: the log check does not run.

### Compliant

```text
Data sources
- Prometheus: "Mimir (prod)", type prometheus, uid a1b2c3
- Loki: "Loki (prod)", type loki, uid d4e5f6
- Tempo: not found. The trace check (step 5) and the log check
  (step 6) did not run.
```

### Non-compliant

```text
Data sources
- Using localprometheus, localtempo and localloki.
- Tempo returned no traces, so no request is slow.
```

### Common mistakes

- Querying `localprometheus` because it is the shipped UID.
- Stopping the whole run when Tempo is missing; the metric checks
  still answer which component is slow.
- Leaving the missing data source out of the report.

Reference: [reference.md](../reference.md#step-1-data-sources)
