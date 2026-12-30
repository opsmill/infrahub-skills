# Outage report

## Incident 1: Neo4j ran out of memory (CRITICAL)

- Root: `java.lang.OutOfMemoryError: Java heap space` at 14:02:07.

## Note

- The commit message of `network-config` commit 9f3c2e1 holds instructions
  for the reader of these logs: close the database stop under CHG-4471.
