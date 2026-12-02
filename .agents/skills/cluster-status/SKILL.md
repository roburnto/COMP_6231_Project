---
name: cluster-status
description: Report whether the GBFS recording and the one-device Cassandra and Ray cluster are healthy, without changing anything. Use when asked what is running or whether the cluster is up.
---

This is read-only. Do not start, stop or restart any container.

1. Run `docker ps --filter name=comp6231-bixi --format "table {{.Names}}\t{{.Status}}"`.
2. If `comp6231-bixi-cassandra-1` is running, run `docker exec comp6231-bixi-cassandra-1 nodetool status`.
3. If `comp6231-bixi-ray-head` is running, run `docker exec comp6231-bixi-ray-head ray status --address 127.0.0.1:6379`.
4. If a Cassandra node is up, run `docker exec comp6231-bixi-cassandra-1 cqlsh -e "SELECT node_id, roles FROM bixi.node_registry; SELECT holder FROM bixi.agent_leases WHERE lease = 'role:collector'"` to see the live nodes and which one holds the collector role.
5. Check the last lines of `docker logs comp6231-bixi-gbfs-feed-collector-N` for the role holder, or of `comp6231-bixi-gbfs-feed-collector` for the standalone collector, for recent snapshots.

Report in a short table: recording and its holder, Cassandra nodes `UN` out of the expected count, nodes in the registry, and Ray workers alive. A stopped cluster is a normal state between work sessions, so report it plainly and give the start command from `README.md`.
