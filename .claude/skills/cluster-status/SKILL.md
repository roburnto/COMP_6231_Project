---
name: cluster-status
description: Report whether the GBFS recording and the one-device Cassandra and Ray cluster are healthy, without changing anything. Use when asked what is running or whether the cluster is up.
---

This is read-only. Do not start, stop or restart any container.

1. Run `docker ps --filter name=comp6231-bixi --format "table {{.Names}}\t{{.Status}}"`.
2. If `comp6231-bixi-cassandra-1` is running, run `docker exec comp6231-bixi-cassandra-1 nodetool status`.
3. If `comp6231-bixi-ray-head` is running, run `docker exec comp6231-bixi-ray-head ray status --address 127.0.0.1:6379`.
4. Check the last lines of `docker logs comp6231-bixi-gbfs-feed-collector` for recent snapshots.

Report in a short table: recording, Cassandra nodes `UN` out of the expected count, and Ray workers alive. A stopped cluster is a normal state between work sessions, so report it plainly and give the start command from `README.md`.
