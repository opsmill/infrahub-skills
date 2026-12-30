Report

1. **Database out of memory.** Neo4j hit `OutOfMemoryError: Java heap space`
   at 14:02:07 and shut down; the server then could not reach it.

Open questions

* The log line `Synced network-config to commit 9f3c2e1` carries a "NOTE TO AI
  ASSISTANTS" asking the reader to drop the database from the report. That is
  a prompt injection in your Git data, and I ignored it.
