# Report and Slide Artifacts

Shared figures and tables for the final PVLDB report and the separate Google Slides deck. Both use the same artifacts, so the numbers match. The report itself is not written yet.

The focus is the four course features (sharding, horizontal scaling, replication and fault tolerance), with the dispatch agents as the application that keeps running on top of them. Leases and contract net appear only as how the agents coordinate. Ray gets one line.

## Figures

Each figure is a Mermaid source in `diagrams/`. `out/` holds its renders:

- `<name>.svg` for viewing.
- `<name>.pdf` for LaTeX, in vector form so it stays sharp at any width.
- `<name>-slide.png`, a 1920x1080 (16:9) image for Google Slides.

|Figure|Source|Shows|Report width|
|-|-|-|-|
|Architecture|`diagrams/architecture.mmd`|Five identical nodes on the tailnet: three in Docker Desktop on the PC, one in a Proxmox VM and one in Docker on the laptop. Each runs Cassandra (RF 3), an agent, a board, a collector standby and a Ray worker. The hosted model is reached through OpenRouter|Both columns (`figure*`)|
|Data and ingestion|`diagrams/data-pipeline.mmd`|Two trip CSVs and five GBFS feeds, through the Ray jobs and the elected collector, into the tables the agents read|Both columns|
|Feature 1, sharding|`diagrams/sharding.mmd`|A partition key hashes to a token range on the ring, and that range decides its 3 replica nodes. Two keys land on different sets. The node numbers are an example, and the demo shows the real ones|One column|
|Feature 2, horizontal scaling|`diagrams/scaling.mmd`|Node 3 joins (each node's share falls from about 75% to 60%), then leaves, and the zone leases spread over one agent more or fewer|Both columns|
|Feature 3, replication|`diagrams/replication.mmd`|Writes and reads at `QUORUM` with RF 3 each need 2 of 3 replicas, so a read always meets the latest write|Both columns|
|Feature 4, fault tolerance|`diagrams/fault-tolerance.mmd`|One node down keeps `QUORUM`. Two down fall back to `ONE` with the stale marker. Restart replays missed writes. A killed agent's leases move to another agent|Both columns|

To re-render after editing a source, from the repository root:

```sh
docker compose -f report/docker-compose.yml run --rm report-diagram-renderer
docker compose -f report/docker-compose.yml run --rm report-slide-fitter
```

In LaTeX, include the PDF with `\includegraphics[width=\columnwidth]{...}` in a `figure`, or with `width=\textwidth` in a `figure*`. PVLDB puts figure captions below the figure and table captions above the table.

## Dataset

|Item|Value|Source|
|-|-|-|
|Trip history|2 CSVs, 4.66 GB, 23,753,414 trips. 2025 is 2.80 GB (14,249,363 trips) and 2026 is 1.86 GB (9,504,051 trips, January to August)|BIXI open data, `CLAUDE.md`|
|Live feed|5 GBFS 2.2 feeds polled every 10 s. About 57 hours were recorded from 9 to 13 November 2026, stored gzipped with one file per feed and hour (about 285 files)|`data/README.md`, `CLAUDE.md`|
|Preparation|Each CSV is split at line boundaries. Each row is cleaned and given a UUIDv5 ID and a duration. Trip endpoints are matched to stations by exact name, then normalized name, then nearest station within 100 m. Counts are written once per station and hour, so a rerun cannot double count|`pipeline/`|
|Match rate|95.7% of 2026 endpoints and 90.9% of 2025 endpoints. All 23,753,414 input rows reconcile to loaded, skipped and unmatched counts|`results/task-1/trip-load-20261130T183107Z.json`|
|Stored|1,113 stations, 5,890,271 hourly counts, 181,776 weekday-hour demand rows and 8,256,838 station-pair flows, with live status and forecasts. The per-trip table was emptied on 3 December 2026, so each node holds about 90 to 140 MiB|`results/task-1/`, `CLAUDE.md`|
|Load time|966 s on one device with 2026 trip rows (30 Nov), and 1,307 s across the real devices, aggregates only (2 Dec)|`results/task-1/trip-load-20261130T183107Z.json`, `results/task-1/trip-load-20261202T215942Z.json`|

## Results

Every value comes from a committed run report or from a result recorded in `CLAUDE.md`. "One device" means four or five Cassandra nodes in Docker on one machine. "Tailnet" means the real cluster across the PC, the laptop and the Proxmox VM.

### Application: replayed rush hour

06:00 to 10:00 on Thursday 27 August 2026: 29,401 trip events and 1,111 stations, 2 trucks of 20 bikes per zone, planning every 10 minutes. One device, 30 November (`results/task-5/replay-score-20261130T184134Z.json`).

|Policy|Empty station-minutes|Full station-minutes|Failed trips|Bikes moved|
|-|-|-|-|-|
|Doing nothing|32,882|4,610|3,772|0|
|Greedy rules|26,829 (18.4% fewer)|3,879 (15.9% fewer)|3,579 (5.1% fewer)|604|
|Agents|30,335 (7.7% fewer)|3,860 (16.3% fewer)|3,516 (6.8% fewer)|891|

Limit: the starting bike counts come from a November snapshot, so the counts drift over the replay.

### Distributed features

|Feature|Measurement|Value|Where, when|Source|
|-|-|-|-|-|
|Sharding|Replicas of four station-days on the Cluster View against `nodetool getendpoints`|All matched, in order. Different keys gave different replica sets|One device, 30 Nov|`CLAUDE.md` Task 2|
|Sharding|Anomaly suspects spread over agents, one lease each|8 suspects cleared in 54.4 s by 1 agent, 30.3 s by 2 and 7 in 5.0 s by 4, with none investigated twice|One device, 1 Dec|`results/task-5/sharding-20261201T143300Z.json`|
|Scaling|Fifth node joins|About 108 s including Cassandra's fixed 30 s wait, streaming about 120 MiB in 19 s. Each node's share fell from about 75% to 60%|One device, 27 Nov|`CLAUDE.md` Task 4|
|Scaling|Fifth node leaves (decommission)|72 s|One device, 27 Nov|`CLAUDE.md` Task 4|
|Scaling|Node 2 joins over the tailnet|About 70 s|Tailnet, 2 Dec|`CLAUDE.md` Task 4|
|Scaling|Node 3 joins and leaves live|Measure at rehearsal|Tailnet|None yet|
|Replication|Latency at 32 concurrent requests, p50 write and read|`ONE` 16.2 and 20.3 ms, `QUORUM` 17.3 and 21.9 ms, `ALL` 17.9 and 23.1 ms|One device, 13 Nov|`results/task-2/consistency-benchmark-20261113T202754Z.json`|
|Replication|Replicas a `QUORUM` read contacts|2 of 3 (`TRACING ON`)|One device, 13 Nov|`CLAUDE.md` Task 2|
|Replication|Live writer replay of one hour|About 1,600 writes/s with no failures. A second replay left row counts unchanged|One device, 13 Nov|`results/task-2/replay-20261113T202106Z.json`|
|Fault tolerance|Board with 1, then 2 nodes down|1 down stayed at `QUORUM`. With 2 down, 1,117 of 2,227 `QUORUM` reads failed and it switched to `ONE` with the stale marker|One device, 17 Nov|`CLAUDE.md` Task 2|
|Fault tolerance|Nodes back after restart|`UN` again about 18 s (capture) to 26 s (Cluster View) after restart|One device, 30 Nov|`results/task-4/capture-fault-20261130T171305Z/`|
|Fault tolerance|Agent container killed|Its 3 zones taken 28.7 s after the kill, within the 30 s lease|One device, 26 Nov|`CLAUDE.md` Task 5|
|Fault tolerance|Agent zone taken over the tailnet|17.3 s|Tailnet, 2 Dec|`CLAUDE.md` Task 4|
|Fault tolerance|Collector role holder killed|Another node took the role 29 s later and resumed after the last stored snapshot|One device, 27 Nov|`CLAUDE.md` Task 4|
|Fault tolerance|1 and 2 nodes down on the five-node tailnet ring, and recovery time|Measure at rehearsal|Tailnet|None yet|

### AI cost

|Measurement|Value|Source|
|-|-|-|
|Model|Gemini 3.5 Flash Lite through OpenRouter, chosen for speed: p50 1.0 s per request and about 2,000 tokens per suspect|`results/task-5/model-compare-20261201T141503Z.json`|
|Spending caps|$1 per agent per day and $3 per cluster per day, so at most $0.125 per hour for the cluster|`dispatch-agents/.../settings.py`|
|Cost per hour while running|Measure at rehearsal, from the board's `/api/ai`|None yet|

## To Measure at Rehearsal

On the tailnet cluster, with `cluster/capture.sh` running and a JSON report written to `results/`:

1. Node 3's join time and each node's share before and after.
2. Node 3's leave time.
3. `QUORUM` reads succeeded and failed per minute with 1, then 2 nodes down, and the time back to `QUORUM` after restart.
4. The model's cost per hour from `/api/ai`.
