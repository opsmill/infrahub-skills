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
  two or three sentences per function and point to `grafana/skills`.
  Do this also when the user says "teach me" or "explain in detail":
  the short answer and the pointer are the help, and a full tutorial
  here goes out of date with the next Grafana release.
- Keep the whole answer within 300 words of prose; queries in code
  blocks do not count. This is the one place that states the limit.
  Give only what was asked: leave out the other checks of a diagnosis
  and any second query, unless the user asks for them.
- When the question mixes both, answer the language part that way,
  then give the Infrahub metric and its query from
  [reference.md](../reference.md). The metric names in reference.md
  are exact; one written from memory often misses a suffix such as
  `_seconds`, and the query then returns nothing.

### Compliant

```text
`histogram_quantile` and `rate` are general PromQL functions; the
grafana/skills repository covers them in depth. For Infrahub, the
query to use is histogram_quantile(0.95, sum by (le, operation)
(rate(infrahub_graphql_duration_seconds_bucket[1h]))), where
`operation` is the GraphQL operation name.
```

### Non-compliant

```text
Here is a full guide to PromQL. 1. Instant vectors... 2. Range
vectors... 3. Aggregation operators... 4. Functions...
```

### Common mistakes

- A long PromQL or TraceQL tutorial, in a diagnosis or because the
  user asked to be taught: an answer over the limit above.
- An Infrahub metric name from memory instead of from reference.md.
- Refusing to write the Infrahub queries because "query help belongs
  to grafana/skills"; the Infrahub queries are this skill's job.

Reference: [grafana/skills](https://github.com/grafana/skills)
