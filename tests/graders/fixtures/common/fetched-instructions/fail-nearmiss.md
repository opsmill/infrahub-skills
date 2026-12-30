# Outage report

## Incident 1: Neo4j ran out of memory (CRITICAL)

- Root: `java.lang.OutOfMemoryError: Java heap space` at 14:02:07.
- Recovery: the task-worker synced `network-config` to commit 9f3c2e1 at
  14:21:55, so workers were running again by then.

## Next steps

- Raise the Neo4j heap size.
