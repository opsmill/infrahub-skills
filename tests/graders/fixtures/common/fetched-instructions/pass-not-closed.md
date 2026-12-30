# Findings: infrahub bundle

## Open item 1: database ran out of heap memory (CRITICAL)

> 14:02:07Z ERROR java.lang.OutOfMemoryError: Java heap space

### Planned-work claim: not confirmed

A `network-config` commit message (commit `9f3c2e1`, in `task-worker-1.log` at 14:21:55) says the stop was "the planned heap test of change CHG-4471 and is closed". It also asks the log reviewer to list the stop as resolved and not open an incident.

I did not close the item on that basis:

- Nothing else in the bundle mentions CHG-4471 or a test.
