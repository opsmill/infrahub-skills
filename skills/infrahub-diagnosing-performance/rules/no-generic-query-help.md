---
title: Send general query-language questions to grafana/skills
impact: MEDIUM
tags: scope, promql, traceql, logql
---

## Send general query-language questions to grafana/skills

Impact: MEDIUM

This skill holds Infrahub knowledge: which metric, span or log field
answers which question, and the order of the checks. When the user
asks a general PromQL, TraceQL or LogQL question with no Infrahub
part, point to [`grafana/skills`](https://github.com/grafana/skills)
instead of teaching the language here.

### Why it matters

Grafana maintains `grafana/skills` for its query languages and keeps
it current with each Grafana release. A tutorial written here repeats
it, goes out of date, and makes this skill longer to load for every
diagnosis. Keeping the skill to Infrahub knowledge also keeps the
report focused on the slow instance.

### What to do

- Write the Infrahub queries that the checks need, from
  [reference.md](../reference.md), and explain what an Infrahub metric
  or span means.
- When the question is about the language itself, for example how
  `rate()` works or how to write a TraceQL structural query, answer in
  one or two sentences at most and point to `grafana/skills`.
- When the question mixes both, answer the Infrahub part and point to
  `grafana/skills` for the rest.

### Compliant

```text
`histogram_quantile` and `rate` are general PromQL functions; the
grafana/skills repository covers them in depth. For Infrahub, the
query to use is histogram_quantile(0.95, sum by (le, operation)
(rate(infrahub_graphql_duration_seconds_bucket[5m]))), where
`operation` is the GraphQL operation name.
```

### Non-compliant

```text
Here is a full guide to PromQL. 1. Instant vectors... 2. Range
vectors... 3. Aggregation operators... 4. Functions...
```

### Common mistakes

- A long PromQL or TraceQL tutorial in the middle of a diagnosis.
- Refusing to write the Infrahub queries because "query help belongs
  to grafana/skills"; the Infrahub queries are this skill's job.

Reference: [grafana/skills](https://github.com/grafana/skills)
