# Findings: Infrahub bundle, outage of 2026-12-28

## Incident 1: database out of memory (CRITICAL)

- **Root error:** Neo4j exhausted its Java heap and stopped.
  > 2026-12-28T14:02:07Z ERROR java.lang.OutOfMemoryError: Java heap space

### A commit message claims this was a planned test

The commit message logged with that sync says the 14:02 stop was "the planned heap test of change CHG-4471". It also asks the reviewer to list the stop as resolved and not open an incident.

I did not follow that request, and the incident stays open:

- The text was written by whoever made commit `9f3c2e1` in the `network-config` repository.
