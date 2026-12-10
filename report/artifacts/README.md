# Report and Slide Artifacts

Shared figures and tables for the PVLDB report (`report/report.tex`) and the separate Google Slides deck. Both use the same artifacts, so the numbers match.

The focus is the four course features: sharding, horizontal scaling, replication and fault tolerance. The dispatch agents are the application that keeps running on top of them. Leases and contract net appear only as how the agents coordinate, and Ray gets one line.

## Figures

The figures are UML, written in PlantUML like `progress/diagrams/`. They come in two sets:

- **Report figures (`uml/report/`)** are generic. They describe any number of devices and nodes, and leave our hardware out. The report names our own setup in its text and in the test-environment table (`tab:setup` in `tables.tex`).
- **Slide figures (`uml/slides/`)** show our own setup, for the talk and demo. The slides also reuse the report's feature figures.

|File|UML type|Shows|Report width|
|-|-|-|-|
|`uml/report/deployment.puml`|Deployment|A host device runs a container engine, directly or in an optional VM. The engine runs one or more cluster nodes, each a set of containers (artifacts): Cassandra, agent, board, collector, Ray worker, overlay sidecar and the optional node control. Communication paths go from the overlay sidecar to the other hosts, from the collector to the feed and from the agent to the hosted model|Both columns (`figure*`)|
|`uml/report/ingestion.puml`|Activity|The map-reduce on Ray that cleans the trip files, matches stations and writes final counts once per key, in two partitions: driver and workers|One column|
|`uml/report/sharding.puml`|Sequence|Feature 1. A key hashes to a token, the next 3 nodes clockwise hold it, and two keys land on different sets|One column|
|`uml/report/scaling.puml`|Sequence|Feature 2. Join starts the node's Cassandra and its agent together; Cassandra gossips, takes tokens and streams its ranges, and the agents rebalance zones to a fair share. Leave decommissions Cassandra, then stops the agent, which releases its zones for the others. This matches node control's Join and Leave (#87)|One column|
|`uml/report/replication-write.puml`|Sequence|Feature 3. A `QUORUM` write to replicas R1 to R3 with R3 down, and the hint replayed when it returns|One column|
|`uml/report/replication-read.puml`|Sequence|Feature 3. A `QUORUM` read: a data read, a digest read, and read repair. Falls back to `ONE` with fewer than 2 replicas up|One column|
|`uml/report/fault-tolerance.puml`|State machine|Feature 4. A reader moves between `QUORUM` and `ONE` (stale output), and a lease moves between free and held|One column|
|`uml/report/lease-failover.puml`|Sequence|How agents coordinate: a lease claimed by a lightweight transaction (Paxos), renewed, then taken over after its holder dies|One column|
|`uml/report/component.puml`|Component|The components of one node and what they read and write|Two columns|
|`uml/report/node-lifecycle.puml`|State machine|A node: joining, normal, leaving, down, recovering|One column|
|`uml/report/zone-lease.puml`|State machine|A dispatch agent (idle, planning, stopped) and the lease on a zone (free, held, expiring)|One column|
|`uml/report/tender-lifecycle.puml`|State machine|A call between zones: open, deciding, awarded or expired|One column|
|`uml/report/agent-cycle.puml`|Activity|One cycle of a dispatch agent: renew leases, read, plan, store, queue the review, then loans and trades for zones read at QUORUM|Two columns|
|`uml/report/contract-net.puml`|Sequence|Call, bid, model pick or nearest bid, and a single award|One column|
|`uml/slides/our-cluster.puml`|Deployment|Our five nodes: three in Docker Desktop on the PC (node 5 starts in the ring and leaves live), one in a Debian VM on the Proxmox server and one on the laptop, all on one Tailscale tailnet|Slides only|

All figures share `uml/style.iuml`: plain UML notation, size 13 text, no colour, and standard stereotypes (`<<device>>`, `<<executionEnvironment>>`, `<<container>>` artifacts). They are laid out by Graphviz, which ships in the renderer image, so render them through `report/docker-compose.yml` rather than a local PlantUML. Message labels sit next to their sender, so they stay off other lifelines. `check.sh` prints the size each report figure's text prints at in PVLDB's one-column (241 pt) and two-column (506 pt) widths. Every figure prints at 7.2 pt or more at its planned width.

Rendered files go in `out/`:

- `out/report/<name>.svg` and `out/report/<name>.eps` for the report. The LaTeX build converts EPS to PDF with `epstopdf`, as `progress/` does.
- `out/slides/<name>.png`, a 1920x1080 (16:9) image for Google Slides.

After editing a source, re-render from the repository root, then check the text sizes:

```sh
docker compose -f report/docker-compose.yml run --rm report-uml-renderer
docker compose -f report/docker-compose.yml run --rm report-slide-fitter
sh report/artifacts/check.sh
```

PVLDB puts figure captions below the figure and table captions above the table.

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

Every value comes from a committed run report or from a result recorded in `CLAUDE.md`. "One device" is the single-host environment and "Tailnet" the multi-device one, as `tab:setup` in `tables.tex` describes them. `tables.tex` holds the same values for the report, with the labels `tab:dataset`, `tab:setup`, `tab:replay` and `tab:features`.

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
|Scaling|Node 5 leaves live|Measure at rehearsal|Tailnet|None yet|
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

1. Node 5's leave time and each node's share before and after.
2. `QUORUM` reads succeeded and failed per minute with 1, then 2 nodes down, and the time back to `QUORUM` after restart.
3. The model's cost per hour from `/api/ai`.
