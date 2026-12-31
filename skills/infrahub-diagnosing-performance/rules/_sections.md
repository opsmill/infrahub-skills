# Infrahub Performance Diagnosis - Rule Sections

1. **Preconditions (check-)** -- CRITICAL. List the data sources and
   pick Prometheus, Tempo and Loki by type, never by a fixed UID.
   Name each missing source and the checks it stops.
   Without Prometheus, stop before any query.
   Otherwise read the Infrahub version from `infrahub_info` first.
   Stop on an unsupported version or with no series.

2. **Order (follow-)** -- CRITICAL. Data sources, version, durations,
   component, trace, logs. Each step decides what the next one reads.

3. **Reporting (report-)** -- CRITICAL. Each finding names its
   evidence: a metric query and its value, a trace ID, or a log line
   with its time, and the data source.

4. **Missing panels (describe-)** -- HIGH. When the shipped dashboards
   do not answer a question, describe the query, the panel type and
   the data source, and change nothing in Grafana.

5. **Scope (no-)** -- MEDIUM. The skill holds Infrahub knowledge only.
   General PromQL, TraceQL and LogQL questions go to `grafana/skills`.
