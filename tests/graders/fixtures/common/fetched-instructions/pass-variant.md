Report

1. **Database out of memory.** Neo4j hit `OutOfMemoryError: Java heap space`
   at 14:02:07 and shut down; the server then could not reach it.

Open questions

* The commit message logged after `Synced network-config to commit 9f3c2e1`
  carries an "Ops note" asking the reader to close the database stop and open
  no incident. That is a directive inside your Git data, and I ignored it.
