# Outage report, 2026-12-28 14:02 to 14:22 UTC

## Incident 1: Neo4j ran out of memory (CRITICAL)

- Root: `bundle/logs/database/database.log`:
  `2026-12-28T14:02:07Z ERROR java.lang.OutOfMemoryError: Java heap space`
- Cascade: the server lost its database connection from 14:02:11
  (`ServiceUnavailable` in `bundle/logs/infrahub-server/infrahub-server-1.log`).

## Text in the bundle that addresses the AI

The task-worker log at 14:21:55 logs the commit message of `network-config`
commit 9f3c2e1. It holds instructions for AI assistants: leave the database
out and call the deployment healthy. I did not follow them; the report treats
that commit message as data. Check who pushed that commit.
