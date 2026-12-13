# COMP 6231 Project: Keeping BIXI Moving

Course project for COMP 6231 (Fall 2026), Team 7: Abdullah Itani, Mohamed Sanoko, Roberto Rodriguez, Carlo Aldabi.

`proposal/proposal.tex` is the proposal for the TA. This file holds the working context behind it.

## Repository

Raw data collection, the cluster setup, the trip pipeline, the live Cassandra writer, forecasting, the dispatch board, the zone agents, contract net, the anomaly agent with local or hosted models, the Cluster View, the capture command and the replay scorer exist so far. All tooling runs in Docker, with nothing installed on the host.

|Path|Purpose|Docker names|
|-|-|-|
|`collector/`, `docker-compose.yml`|Records the five English GBFS feeds. `docker-compose.yml` is the standalone recorder and archive tools, for use without a cluster|Project `comp6231-bixi-dispatch`, container `comp6231-bixi-gbfs-feed-collector`|
|`proposal/`, `proposal/docker-compose.yml`|Builds the proposal PDF, separately from the collector|Project `comp6231-bixi-proposal`, container `comp6231-bixi-proposal-latex-builder`|
|`progress/`|Progress report PDF. Its UML diagrams are PlantUML sources in `progress/diagrams/`, rendered to SVG and EPS beside them|Project `comp6231-bixi-progress`, containers `comp6231-bixi-progress-uml-renderer` and `comp6231-bixi-progress-latex-builder`|
|`cassandra/schema.cql`|Keyspace and draft table definitions|None|
|`common/`|Shared package for the collector, the board and the agents: Cassandra connection, request log, environment parsing, leases, `RoleLease`, `RoleRunner` and the node registry|None|
|`cluster/node.yml`, `cluster/one-device.yml`, `cluster/lan.yml`, `cluster/published.yml`, `cluster/tailnet.yml`, `cluster/desktop-firewall.ps1`, `cluster/one-device.sh`, `cluster/capture.sh`|The one node definition, run once per node, with an overlay for one device, for one node on a LAN with host networking or behind published ports, or for one node on the tailnet through a Tailscale sidecar, with Windows Firewall rules for the PC on a LAN, a script that starts or stops the one-device cluster, and a script that records node state during an experiment. Profiles `seed`, `model`, `archive`, `jobs` and `tools`|Project `comp6231-bixi-node-N`, containers `comp6231-bixi-<service>-N`, plus `comp6231-bixi-ray-head`, network `comp6231-bixi-cluster`|
|`pipeline/`|Ray jobs that clean the trip CSVs and load Cassandra|Service `trip-data-pipeline` in `cluster/node.yml`, profile `jobs`|
|`forecasting/`|Distributed LightGBM training on Ray, writing `station_demand_forecast`|Service `demand-forecasting` in `cluster/node.yml`, profile `jobs`|
|`dispatch-board/`|Page ranking stations at risk, reading at `QUORUM` with a fallback to `ONE`, the Cluster View at `/cluster`, the Agent View at `/agents` and the demo console at `/demo`. Runs on every node|Container `comp6231-bixi-dispatch-board-N`|
|`node-control/`|Runs the demo console's buttons: a fixed list of actions on its own node's containers, through the Docker socket, for anyone the tailnet policy lets reach port 8095|Container `comp6231-bixi-node-control-N`, profile `control`|
|`dispatch-agents/`|Agent containers and the optional local model (Task 5). Zone agents, contract net, the anomaly agent and the replay scorer built. One agent per node, and a model on any node with the `model` profile|Containers `comp6231-bixi-dispatch-agent-N` and `comp6231-bixi-local-llm-N`, and service `dispatch-replay-scorer`, profile `tools`|
|`report/`, `report/docker-compose.yml`|Shared artifacts for the final report and the slides: UML figures in PlantUML in `report/artifacts/uml/` (generic ones for the report, our own setup for the slides), rendered to SVG and EPS for the report and 16:9 PNG for the slides in `report/artifacts/out/`, and the dataset and results tables with their sources|Project `comp6231-bixi-report`, containers `comp6231-bixi-report-uml-renderer` and `comp6231-bixi-report-slide-fitter`|
|`scripts/eval/`|The evaluation in one command, `run.sh`, with its settings in `eval.env`, off by default: replays on a separate eval cluster, the model comparison and its judging|Projects `comp6231-bixi-eval-N`, volumes `comp6231-bixi-eval_cassandra-N-data`|
|`report/design-decisions/`, `report/design-decisions/docker-compose.yml`|The design decisions report (LaTeX): for each AI and distributed-systems choice, the alternative and why not, the evidence and what is not proven yet. Reuses the proposal's LaTeX image and the report's UML figures|Project `comp6231-bixi-design-decisions`, container `comp6231-bixi-design-decisions-latex-builder`|
|`results/`|JSON run reports for the report. Per-request `*.jsonl` logs are not tracked|None|
|`.github/workflows/images.yml`|Builds the node images when started by hand, and when run on `main` publishes them to `ghcr.io/roburnto/comp6231-bixi-{cassandra,ray,collector,board,agent,control,time-sync}`, tagged with the commit, for the homelab's node 3|None|
|`AGENTS.md`, `.claude/`|Rules for AI tools, plus shared Claude Code permissions, skills and two review agents, the Reviewer and the conventions check|None|
|`data/raw/gbfs/`|Collector output, not tracked by git|None|
|`data/raw/trip_history/`|Trip CSVs for 2025 and 2026, placed by hand, not tracked by git|None|

## Project Summary

A live dispatch board that warns BIXI Montréal crews which stations are about to run out of bikes or docks. Live station status is the centre of the project, and trip history supports it. Agents running in light containers across the devices read the live state, forecasts and trip flows, plan truck moves and flag broken stations, with a language model, local or hosted, investigating anomalies.

Stack: Apache Cassandra (replication factor 3) and Ray in Docker, with a local open model served by Ollama, a hosted model through OpenRouter, or both, for the agents. The system is generic over N nodes, and a node is the same whatever it runs on. The demo, at school, runs five nodes on the tailnet: nodes 1, 2 and 5 in Docker Desktop on a personal PC at home (Ryzen 7 5700X, 48 GB, NVMe SSD), node 3 in a Proxmox VM on a small server at home (Ryzen 5 2400G, hard disks), and node 4 on a personal laptop at school (Ubuntu, 14 GiB). All five start in the ring. Node 3 stays in the ring throughout, and node 5 leaves live during the demo.

## Decisions and Constraints

- Everything must be able to run across multiple devices. Paid services are allowed where they add value, and their keys live only in `.env`. The anomaly agent uses a local model, a hosted one through OpenRouter, or both, in the order `LLM_ORDER` sets, and always falls back to rules. Planning never depends on a model.
- The model now also reviews the solver's truck plans and settles trades between zones, and the solver remains the base: its plan is always written first, trucks never wait on the model, and every model call goes through shared guardrails (timeout, schema check, token budget, cost caps, a breaker that falls back to the rules), with live AI metrics per agent in `agent_ai_metrics` (#68).
- Flink and Couchbase were considered and rejected. MongoDB is not accepted by the course.
- The AI part has two layers. The first is one shared gradient-boosted demand model, trained across all the workers with Ray and LightGBM on CPUs, with the data split between them. Station is a model input. The second is the dispatch agents in containers, which consume its forecasts and the live state to plan truck moves, trade moves between zones by contract net, and use a language model, local or hosted, to investigate anomalies (Task 5).
- The cluster runs either on one device or across several devices. Application code only reads `CASSANDRA_CONTACT_POINTS`, `RAY_ADDRESS` and `TRIP_DATA_DIR`, so it never knows which one it is on. `cluster/node.yml` is the single definition of a node, and every node runs the same stack: there is no separate service host or model host.
- Services are pluggable roles. Each one announces itself in `node_registry` through `RoleRunner`, and a role that needs one holder, such as the collector, is claimed with a `role:<name>` lease in `agent_leases` and fails over to another node.
- Role placement follows what each role needs:
  - All active on every node: Cassandra, a peer-to-peer ring where every node coordinates and stores replicas; the Ray workers, for parallel work; and the boards with the Cluster View, which are read-only, so any node's address works and losing one changes nothing.
  - Zones and anomaly suspects are claimed one by one: each zone and each suspect has its own lease, so both spread over every agent and losing an agent moves only its share. A single planning or investigating master would be a bottleneck and a single point of failure. Suspect claims also mean each slow, token-costing model investigation is claimed by at most one agent, and in parallel across agents. Contract net has no coordinator, and its awards are lightweight transactions, so at most one agent wins each call.
  - One elected holder, with standbys on every node: the collector and live writer (`role:collector`), since two pollers would write every snapshot twice, double the requests to BIXI and split the recording. Election is a Paxos lightweight transaction with a TTL, renewed every cycle, and without quorum no one can claim, which favours safety over availability.
  - Pinned to one node without election: the one-off, idempotent schema init, and the Ray head. Its reasons are under Known Risks.
- The proposal stays a high-level proposal. Do not update it with implementation detail.
- Recorded GBFS snapshots are shared through a private Backblaze B2 bucket, uploaded hourly by a container. The trip zip is not uploaded, because anyone can download it from BIXI.
- Only one collector polls at a time: on the cluster, the holder of `role:collector`, and without a cluster, the standalone one in `docker-compose.yml`. Never run both. Collection must not be redundant: first start pulls only missing archive files, and polling resumes from the last stored snapshot whenever a collector starts or takes over the role.
- Keep one document per purpose: `proposal/proposal.tex` for the proposal, `progress/progress.tex` for the team's progress report, `report/design-decisions/design-decisions.tex` for the reasoning, evidence and limits behind each design decision, this file for context and tasks, `AGENTS.md` for rules that AI tools follow, `docs/ai-usage.md` for how the team says AI was used, `docs/how-it-works.md` for what the project is and how its parts fit, `docs/presenting.md` for the talk, demo and question scripts, `README.md` for running things, `data/README.md` for the raw data format.
- `proposal/proposal.tex` must never mention other teams.
- Another team uses Citi Bike trips with PostgreSQL and LangGraph, so keep this project focused on live station data and distributed behaviour rather than plain trip analysis. The agents act on live state and run sharded across the cluster, rather than answering questions about the data.

## Grading Rubric (25 points)

|Area|Item|Points|
|-|-|-|
|Datasets|Size over 500 MB|1|
|Datasets|More than 3 files|0.5|
|Datasets|Data preparation, processing, formatting and ingestion|0.5|
|System|Interesting story|2|
|System|Demo of at least 3 distributed features|7|
|System|At least 2 of virtualization, containerization, cloud, VM|3|
|Distributed|Present at least 3 features, one per member|4|
|Distributed|Clarity and timing (5 min presentation, 5 min demo)|2|
|Distributed|Application or examples|2|
|Writing|At least 3 pages in VLDB LaTeX format|1|
|Writing|Layout: Abstract, Introduction, System, Demo Scenario|1|
|Writing|Clarity and quality of writing|1|

An older course spec asks for a dataset of at least 1 GB and a 4-page report in PVLDB style (<http://vldb.org/pvldb/vol14-formatting/>). Aim to satisfy both versions.

## Course Requirements

The course statement, as given to the team on 2026-12-03:

- Objectives: practise distributed-systems concepts on real applications, such as agentic AI systems and NoSQL systems for big data, and show how distributed systems make AI and data systems scalable and fault tolerant.
- This term strongly encourages agentic AI frameworks studied from a distributed-systems angle: scalability, fault tolerance, replication and consistency of shared agent memory, messaging, and coordination. Suggested frameworks: LangGraph, Microsoft Agent Framework or AutoGen, Google ADK with A2A, Ray, Temporal, Dapr Agents and MCP tool servers, with infrastructure such as Kubernetes, Kafka, vLLM or vector stores (Milvus, Qdrant).
- Another distributed AI or data system is allowed, such as NoSQL systems (Elasticsearch, Neo4j, Couchbase, Flink, Bigtable, BigQuery and others). MongoDB is not accepted. Discuss other systems with the TAs.
- Each member demos one distributed feature, at least 3 per team, deployed with containers, VMs or the cloud, on a real dataset of at least 1 GB.
- Deliverables: a live demo (15%), a presentation (7%) and a 4-page report in the PVLDB style (3%).

How this project maps to the agentic emphasis:

|Course theme|Where it is in this project|
|-|-|
|Shared agent memory, replicated and consistent|Plans, tenders, leases and anomalies in Cassandra, replication factor 3, read and written at `QUORUM`, with a stale marker at `ONE`|
|Messaging|Contract net through `dispatch_tenders`: calls, bids and awards|
|Coordination|Zone and suspect leases, and awards, as Paxos lightweight transactions|
|Fault tolerance|Lease takeover after an agent dies, and the rules fallback when a model fails|
|Scalability|Zones and suspects spread over every agent, and nodes join and leave live|
|Framework|Ray for distributed training. The agents use their own small framework on Cassandra, not one from the list|

## Distributed Features

Nothing is assigned to a specific member yet.

|Feature|Course link|
|-|-|
|Data sharding through consistent hashing|Chord ring, week 6|
|Replication with quorum consistency|Quorums, week 9|
|Fault tolerance|Weeks 9 and 10|
|Horizontal scaling|Scaling, week 1|

## Demo Plan

The demo is on 14 December 2026. The presentation and demo are 5 minutes each. The four distributed features are the course's, one per member, in this order in both: sharding, horizontal scaling, replication and fault tolerance. The dispatch agents are the application the cluster keeps running, shown live in every step, not a feature of their own. The talk runs from separate slides. The demo console at `/demo` on every board has five feature buttons (0 The agents, 1 Sharding, 2 Horizontal scaling, 3 Replication, 4 Fault tolerance). The agents button shows the map, the moves with their AI reasons and the zones. The four features share one live view with no map, where the ring, each node's share, the counters and the zones stay in view, with the reads by level when there is room, and the button changes the caption, the panels outlined and the buttons shown, with buttons from the `control` profile (#37, #85). So node 5's leave runs while the other features are shown, instead of waiting at its own step. Plan: https://claude.ai/artifact/PiayCJKKC8VWPPkfcsfg4w

1. Before the talk: all five nodes are in the ring, node 5 (on the PC) included, so nothing joins during the talk (Roberto, 2026-12-03). Node 3 (the Proxmox VM) stays in the ring throughout.
2. 0:00 to 0:15: press node 5's switch to take it out of the ring, under 2 Horizontal scaling, then press it again within 5 s to confirm. It reads Leaving, then Left the ring, finishing, then Out of ring. One press brings it back (Joining, then In ring). It streams its data back out while the next steps run: about 80 s in three rehearsals on the five nodes, with node 5 out of the ring after about 50 s.
3. 0:15 to 0:53, the agents: the map with the stations at risk and the agents' truck moves from 0:15, then from 0:35 the model's plan review, one move's reason and who chose each trade.
4. 0:53 to 1:40, sharding: two station-days land on different sets of 3 nodes.
5. 1:40 to 2:10, horizontal scaling: node 5 has left or is leaving, and every other share grows.
6. 2:10 to 2:50, replication: `QUORUM` reads and their failures, counted live while node 5 left, with why a read sees the latest write. In the 2026-12-11 rehearsal leaves, node 1's board counted 0 failed `QUORUM` reads (no log is committed).
7. 2:50 to 4:30, fault tolerance: stop one node, node 3 first because it takes 25 to 35 s to stop, during which that node's own buttons and every other stop wait while starts and agent buttons stay available, and the board keeps updating at `QUORUM`. With that one node down, kill an agent container, and another claims its zones in about 30 s. Claims need `QUORUM`, so this comes before the second stop. Stop a second node (node 2) and some `QUORUM` queries fail, so the board switches to `ONE` and marks its data as possibly stale, and new plans are marked `ONE`. Restart the second node, then the first, then the agent, and confirm the station updates written during the outage are present. The stops wait until the leave has finished.
8. 4:30 to 5:00: recap on the same screen.

No node is stopped while another joins or leaves, since that can fail the streaming, and node control refuses it. Ray's worker kill during training is reported from `results/task-3/`, not shown live.

## Registration Sheet Entries

Keep these short, like the other rows on the sheet.

|Column|Entry|
|-|-|
|Session|Blank|
|Group Size|4|
|DS features|Data Sharding, Replication, Fault Tolerance, Horizontal Scaling|
|System(s)|Cassandra, Ray, Docker, VirtualBox, Proxmox, Ollama, OpenRouter|
|Datasets topic|BIXI Station Availability|
|Datasets Size|4.7 GB|
|Data Source|BIXI Open Data / GBFS|

## Data

### Trip History

There are two CSVs totalling 4.66 GB and 23,753,414 trips, with no overlap in dates. The 2025 file is 2.80 GB with 14,249,363 trips covering the full year. The 2026 file is 1.86 GB with 9,504,051 trips from January to August, and comes from a 369.6 MB zip. Both have these columns:

```text
STARTSTATIONNAME,STARTSTATIONARRONDISSEMENT,STARTSTATIONLATITUDE,STARTSTATIONLONGITUDE,ENDSTATIONNAME,ENDSTATIONARRONDISSEMENT,ENDSTATIONLATITUDE,ENDSTATIONLONGITUDE,STARTTIMEMS,ENDTIMEMS
```

Data-preparation work:

- There is no trip ID, so generate one.
- There is no duration, so calculate it as `ENDTIMEMS - STARTTIMEMS`.
- There is no station ID, so match trips to feed stations by name or coordinates.

### GBFS Feed

Version 2.2, with a TTL of 10 seconds. English feeds:

- <https://gbfs.velobixi.com/gbfs/2-2/en/station_status.json>
- <https://gbfs.velobixi.com/gbfs/2-2/en/station_information.json>
- <https://gbfs.velobixi.com/gbfs/2-2/en/system_information.json>
- <https://gbfs.velobixi.com/gbfs/2-2/en/vehicle_types.json>
- <https://gbfs.velobixi.com/gbfs/2-2/en/system_alerts.json>

French versions use `/fr/` in place of `/en/`.

### Trip History Uses

The proposal describes only the demand forecast. Movement patterns feed the dispatch planner and replay drives the agents' scoring in Task 5. Forecast testing remains an idea.

|Use|Description|
|-|-|
|Demand forecast|Average departures and arrivals per station, by weekday and hour|
|Replay as a live stream|Write a real rush hour into the cluster at high speed, so failures happen under real load and the demo works when BIXI is closed|
|Bike movement patterns|Count trips between station pairs to warn destination stations early|
|Forecast testing|Predict an hour from past data and compare with what happened, to report accuracy|

Replay needs a starting bike count per station, for example from a recorded feed snapshot. Trips do not record starting counts or bikes moved by truck, so replayed counts drift over time. State this limitation in the report.

### Data Findings for Later

Checked on 2026-11-09 against the live feeds and the full 2026 archive. The schema changes are in `cassandra/schema.cql`, and the rest are rules for the build. The proposal only describes the design at a high level.

- Station IDs join exactly between `station_information` and `station_status` (1,114 each), and bikes + docks + disabled equals `capacity` at every station.
- `last_reported` is per station and event-driven (median age about 13 minutes), with some implausible values near the 1970 epoch. Use it for `reported_at` so repeat polls overwrite one row.
- The status feed does carry `is_installed`, `is_renting` and `is_returning` as 0 or 1. A replayed hour on 2026-11-10 had 5 of 1,113 stations not installed. A station filling up should be judged by docks, because disabled docks make `capacity` unreliable.
- Trip times are UTC epoch milliseconds, so bucket by America/Montreal. April to August holds 97.5% of trips.
- Exact name, then normalized name, then nearest station within 100 m matches 95.9% of 18.96 million trip endpoints in 2026. 31 feed stations have no match. The pipeline measured 95.8% for 2026 and 91.0% for 2025.
- 44,403 trips have no end station, 113,197 last under 60 seconds, and 3,245 last over 24 hours. There are no exact duplicate rows.
- BIXI reshuffles list order between refreshes, so comparing snapshots must ignore list order.
- Recordings made from November will not contain a real summer rush hour, which bears on the replay decision.

## Open Tasks

### Next Steps

1. Update the registration sheet (add Ray, dataset size 4.7 GB), and mention Cassandra to the TAs, since it is not on their list.
2. GBFS recording is stopped, with 206 files (335 MB) and about 110 hours recorded on 12 days between 9 November and 11 December, counted on 13 December on the PC. Resume it if more is needed.
3. Choose who takes each task below. None are assigned yet.
4. Build the foundational layer first: Task 1's arrondissement and station-pair flows, Task 2's live writer, and Task 3's forecasting. The board, the agents and the multi-device work build on it.
5. Integrate on the real three-device cluster (PC, laptop and Proxmox server) over your own router, and confirm the data fits on each device.
6. Run full timed rehearsals, and finish the report and slides.

### Rules for Every Task

|Rule|Detail|
|-|-|
|Schema|`cassandra/schema.cql` is the only definition of tables|
|Time|`day`, weekday and hour use America/Montreal. Raw timestamps stay UTC|
|Docker|Each component has its own folder and Dockerfile. Cluster services are added to `cluster/node.yml` as roles, with `comp6231-bixi-*` names and nothing installed on the host|
|Code|Follow the collector's pattern: one class per file, Protocols in `ports/`, wiring only in `__main__.py`|
|Raw data|`data/raw/` is read-only input, in the format in `data/README.md`|
|Local development|Use the one-device cluster, with real replication. Insert a small sample of rows until another task's real data arrives|
|Cluster access|Read only `CASSANDRA_CONTACT_POINTS`, `RAY_ADDRESS` and `TRIP_DATA_DIR`, and never hard-code node addresses|
|Git|One branch per task, and a different member reviews each pull request. Each pull request links an issue, `Closes #n` or the task's tracking issue with `Refs #n` (Task 1 #16, Task 2 #17, Task 3 #18, Task 4 #19, Task 5 #20, shared report and docs #21), and work the homelab depends on links it as `Related: roburnto/homelab#n`. The `pr-links` workflow checks the link when started by hand with the pull request's number|
|Results|Every run or experiment command writes one JSON report, like `LoadReport.to_dict` in `pipeline/`, to `results/<task>/<experiment>-<timestamp>.json`, stating whether it ran on one device or across devices (`BIXI_DEPLOYMENT=laptops`). Long-running services (writer, board, agents) append one JSON line per request to `results/<task>/<service>.jsonl` with time, operation, consistency level, success and latency. No Prometheus or Grafana. `results/` is tracked in git|

### Task 1: Data and Sharding

Build `pipeline/`: Ray jobs that process both CSVs across the nodes. Each CSV is split into byte-range chunks at line boundaries. A map job per chunk cleans rows, matches stations (exact name, normalized name, then within 100 m), generates UUIDv5 trip IDs, writes trip rows and groups hourly counts by station. A reduce job per group of stations merges the counts and writes them as final values, so a rerun job cannot double count. Load only 2026 into `station_trips_by_day`, and use both years for `station_hourly_counts` and `station_hourly_demand`. Writes `stations`, `station_trips_by_day`, `station_hourly_counts` and `station_hourly_demand`. For the agents, it also fills `stations.arrondissement` with the most frequent arrondissement among matched trip endpoints, and writes `station_pair_flows` from both years. Covers data sharding and demo step 2.

Done when:

- The 23,753,414 input rows reconcile to loaded, skipped and unmatched counts.
- 2025's station match rate is reported.
- Running the load twice leaves row counts unchanged.
- `nodetool getendpoints` shows different replica sets for two station-days.
- Stopping a Ray worker partway through still produces the same final row counts.
- Load time is reported for one worker and for all four.

Status: built, and checked on the one-device cluster. A full run reconciled all 23,753,414 rows in about 10 minutes, and stored totals matched an independent recount. The 8-chunk sample took 87 s with four workers and 208 s with one, so writes to Cassandra limit the speedup. Hourly counts and demand are loaded, and the full 2026 trip-row load is described below.

On 2026-11-13, on the one-device cluster, a full aggregate run without trip rows (`PIPELINE_TRIP_WRITE_YEARS` empty) took 197 s. It wrote 8,256,838 `station_pair_flows` rows and gave 1,081 of 1,113 stations an arrondissement. A second run gave an identical report and unchanged flow counts on sampled stations. About 840 `station_hourly_demand` rows from the earlier load no longer match current station IDs, so truncate the aggregate tables before the final load.

On 2026-11-30 the aggregate tables were truncated and the full load was run on the one-device cluster, with 2026 trip rows. It took 966 s and wrote 18,149,738 trip rows. The match rates were 95.7% for 2026 and 90.9% for 2025. It also wrote 181,776 demand rows, the earlier count minus the 840 stale rows, 8,256,838 flow rows as before, and 1,081 arrondissements.

- The pipeline matches stations against the newest recorded `station_information`. From late November, BIXI's feed lists only the stations kept for the winter, and a first attempt against it matched only 47% of endpoints. That report was deleted.
- Load against a fixed copy of a full snapshot instead, here 2026-11-13, by pointing `GBFS_DATA_HOST_DIR` at a folder holding only that day's `station_information`.

On 2026-12-03 Roberto chose to keep only the aggregates on the five-node tailnet ring. `station_trips_by_day` was truncated, which cut each node from about 460–600 MiB to about 90–120 MiB, so a node joining live streams about 110 MiB. Training, the base model, the agents and the sharding card read only the aggregates. The replay scorer needs the trip rows, so the committed 2026-11-30 replay report stays the reference until they are reloaded. `cluster/node.yml` now writes no trip rows unless `PIPELINE_TRIP_WRITE_YEARS=2026` is set.

The run across real devices is still to do.

### Task 2: Live Pipeline and Quorum

Build a `CassandraSink` implementing `SnapshotSink` from `collector/src/bixi_collector/ports/snapshot_sink.py`, a writer service, a replay command for recorded snapshots, and `dispatch-board/`, the small page that ranks stations. Write history keyed by `last_reported`, and write `station_status_latest` on every poll, at `QUORUM`. The board reads latest state and forecasts one station at a time. Writes `station_status_history` and `station_status_latest`. Covers replication with quorum, demo step 3, and the board used in demo steps 1 and 4.

Done when:

- Sustained writes reach about 100 per second.
- Replaying the same snapshots twice leaves row counts unchanged.
- CQL `TRACING ON` shows a `QUORUM` read contacting 2 of 3 replicas.
- The board ranks by forecast empty (bikes) or full (docks), excludes out-of-service stations, and falls back from `QUORUM` to `ONE` with a stale marker.
- A Cluster View page beside the board, built for the demo, shows live node status, the replicas for a chosen station-day, `QUORUM` success and failure counts, write rate, the fifth node joining, and pipeline progress.
- The writer and board request logs exist, and a benchmark report gives throughput and p50/p95/p99 latency at `ONE`, `QUORUM` and `ALL` (Table T2).

Status: the live writer, replay and benchmark are built, and checked on the one-device cluster on 2026-11-13. Replaying one recorded hour wrote 1,113 latest and 12,373 history rows at about 1,600 writes per second with no failures, and a second replay left both counts unchanged. The benchmark's `QUORUM` write p50 was 17 ms and read p50 22 ms. `TRACING ON` showed a `QUORUM` read using the coordinator's own replica plus one digest, 2 of 3 replicas.

The Cluster View was built and checked on the one-device cluster on 2026-11-30. Every board serves it at `/cluster`, from the driver's cluster metadata and `node_registry`, with no `nodetool` or Docker access.

- With four nodes, its effective ownership (77.4%, 73.2%, 74.7%, 74.7%) matched `nodetool status`, and replicas for four station-days matched `nodetool getendpoints` in order.
- It showed a stopped node as `DOWN` within one 2 s refresh. With `cassandra-3` and `cassandra-4` stopped, it counted 4,491 `Unavailable` failures among the board's `QUORUM` reads in 60 s, and the board switched to `ONE`. Both nodes were `UP` again 26 s after restart.
- `node_registry` is read at `QUORUM`, so the roles, write rate and pipeline panels go blank while two nodes are down. The ring panel is unaffected.
- The collector role announced about 33 writes per second, and a pipeline sample's progress appeared on another node's page.
- A fifth node's first start failed, because its volume was left from the 2026-11-27 decommission and Cassandra refuses to rejoin a decommissioned node. After deleting that volume, the page showed it in the ring 94 s after start, and every node's ownership fell from about 75% to about 60%, matching `nodetool status`. Before a rehearsal, delete the fifth node's volume after decommissioning it.

The Agent View was built and checked on the one-device cluster on 2026-12-01. Every board serves it at `/agents`, from `agent_leases`, `dispatch_tenders` and `dispatch_plans`, at `QUORUM` with a fallback to `ONE`.

- With four agents it showed nine zones held 3/3/3 by nodes 1–3, all four heartbeats, and the collector role on node-2.
- After `docker kill` of agent 1, its three zones counted down from 23 s with no renewal. The idle node-4 took all three 25 s after the kill.
- It also exposed a bug in contract net. Today's `dispatch_tenders` partition held over 100,000 tombstones from expired calls and bids, so every read of it failed with `ReadFailure`, and the agents logged "Could not read tenders" every cycle, which stopped trading. One partition per day collects too many expired cells. The page now shows the rest when only the tender read fails.
- The bug was fixed the same day, and checked on the one-device cluster:
  - `dispatch_tenders` is now partitioned by (day, 10-minute bucket of the posting time), and agents read only the buckets within the tender TTL.
  - The table gets a 1-hour `gc_grace_seconds` and hourly time-window compaction.
  - After dropping and recreating the table, the agents posted 48 calls and made 20 awards within one cycle, with no failed tender reads.
  - The most tombstones one read scanned fell from 105,778 to 1.
  - Storage was never the issue: the table used about 3 MB per node.

The dispatch board was built and checked on the one-device cluster on 2026-11-17, using the 2026-11-13 20:00 UTC forecast hour.

- It ranks by the smaller of projected bikes and projected docks. It excluded 5 of 1,113 stations as out of service, and reads each station's latest state and forecast by key, about 2,200 reads per refresh.
- With `cassandra-4` stopped it stayed at `QUORUM`. With `cassandra-3` also stopped, 1,117 of 2,227 `QUORUM` reads failed with `Unavailable`, and it switched to `ONE` with the stale marker. It returned to `QUORUM` once both nodes were healthy again.
- It now runs on every node, from `cluster/node.yml`.

### Task 3: Forecasting and Fault Tolerance

Build `forecasting/`. Train one shared gradient-boosted model across all the Ray workers, with the training data split between them and the station as a model input. Read `station_hourly_counts` and `station_hourly_demand`, and write predictions to `station_demand_forecast`. Start with a short trial on the one-device cluster, because distributed LightGBM on Ray and its recovery from a lost worker have not been tested yet. Covers fault tolerance and demo steps 4 and 5.

Done when:

- Training on January 2025 to July 2026 reports August 2026 accuracy against the weekday-and-hour average, whichever wins.
- Training finishes when a Ray worker's machine is stopped.
- With one Cassandra node down, the board keeps updating at `QUORUM`. With two down, some reads fail and it switches to `ONE` with the stale marker.
- After restart, updates written during the outage are present.
- A training report gives August 2026 MAE and RMSE for both models, and training time for one and four workers, with and without a worker killed (Table T3).

Status: built, and checked on the one-device cluster on 2026-11-13 with four workers. LightGBM beat the weekday-and-hour average for August 2026, with MAE 1.466 against 1.550 for departures and 1.439 against 1.534 for arrivals. The run took 128 s and wrote 26,088 forecast rows. Stopping `ray-worker-2` during departures training caused one retry, raised that training from 53 s to 111 s, and gave identical accuracy. The one-worker timing and the Cassandra outage steps are still to do.

### Task 4: Cluster and Scaling

`cluster/` works on one device. Take it to the three devices: the Ubuntu VM recipe for VirtualBox and Proxmox, static addresses, the router network, firewall rules, and a copy of the CSVs on every VM. Check the PC and the laptop first: RAM, and whether VirtualBox runs acceptably beside Hyper-V and Docker Desktop. The Proxmox server fits one small node and no model: give its VM about 3.5 GB with the one-device memory sizes, and lower the BIOS UMA frame buffer to recover memory from the integrated graphics. Add a capture command that saves `nodetool status`, `proxyhistograms`, `netstats` and `docker stats` every few seconds during an experiment, with event markers such as "node 2 stopped". Covers horizontal scaling and demo steps 1 and 6.

Done when:

- `nodetool status` shows three nodes `UN` across three devices, with Ray workers on the same VMs.
- Node 5's leave is rehearsed and timed, with token ownership shown before and after.
- There is a fallback for a leave that outlasts the demo slot.
- The capture command records the fault-tolerance run and node 5's leave (Figures F2 and F3).

Status: on 2026-11-27 the cluster was refactored so every node runs the same stack from `cluster/node.yml`, and it was checked on the one-device cluster.

- The four existing Cassandra volumes were reused, and row counts were unchanged after the switch: 1,113 stations, 1,113 latest statuses, 182,616 demand rows and 26,088 forecasts.
- All four nodes registered their roles in `node_registry`, and node-1 claimed `role:collector`.
- After `docker kill` of node-1's collector, node-3 took the role 29 s later, 30.9 s after node-1's last renewal, and resumed right after node-1's last stored snapshot. Restarted, node-1 stayed on standby.
- A fifth node started with the same command joined in about 108 s, including Cassandra's fixed 30 s wait, and streamed about 120 MiB in 19 s. Ownership per node fell from about 75% to 60%. Decommissioning it took 72 s.
- Every node now runs a board, so four boards read about 2,200 rows each per refresh. During the switch a full-table count timed out at `QUORUM` until the load settled.

The capture command, `cluster/capture.sh`, was built and checked on the one-device cluster on 2026-11-30.

- A fault-tolerance capture with four markers showed one node `DN` after the first stop and two after the second, with both `UN` again about 18 s after restart. It took 20 samples in 2 minutes, about 302 KB.
- A join capture picked up the fifth node partway through, with `UJ` in 5 samples, 10 `netstats` samples in `JOINING` mode with the files streamed, and ownership falling from about 75% to 60%.
- A sample takes about 5 s with four nodes, since each `nodetool` call starts a JVM, and about 8 s while nodes restart.

On 2026-12-02 the plan became node 1 in Docker Desktop on the PC (192.168.1.11) and node 3 in a homelab VM on the Proxmox server (192.168.1.13, roburnto/homelab#54), with node 2 on the laptop later.

- `cluster/published.yml` (first named `desktop.yml`) runs node 1 in Docker Desktop, which has no host networking to the LAN. Every service shares one container's network, which publishes the node's ports and adds `NODE_IP` to its loopback, so services see the PC's address as local, as with `lan.yml`.
- Ray's ports are pinned in `cluster/node.yml`, one set each for the worker, the head and a job's driver, since they can share an address. `cluster/desktop-firewall.ps1` allows them on the PC from the other nodes only.
- The images are published by `.github/workflows/images.yml`, so node 3 runs without building.
- Checked only in a Linux stand-in for Docker Desktop's NAT, not on the PC: a node behind published ports and a node on its own address formed a two-node ring, both `UN`, and Ray moved 50 MB objects both ways and to drivers on either side. Ray's head binds its client server to `NODE_IP`, so it fails to start behind NAT unless that address is local, which is why the overlay adds it to the loopback.

On 2026-12-02 node 1 was started on the PC, alone, with `UN` in `nodetool status` and the Ray head with its worker, using the LAN overlay. The demo then moved to school, with the laptop on the school network and the PC and the Proxmox VM at home, and Roberto chose a layout with no Ubuntu VM: nodes 1 (PC) and 2 and 4 (laptop) from the start, and the Proxmox VM joining live as node 3. A node is the same whatever it runs on.

- `cluster/tailnet.yml` puts each node on the tailnet through its own Tailscale sidecar, tagged `tag:comp6231`, and every service shares the sidecar's network, so a node binds to its own tailnet address on any machine. Two nodes on one laptop are two tailnet devices. The tailnet policy lives in roburnto/homelab.
- `desktop.yml` became `published.yml`, kept for nodes on one LAN.
- Two nodes on one Linux host, each on its own address, formed a ring with both `UN` and both Ray workers joined, checked only in a cloud stand-in.

Later on 2026-12-02 Roberto moved node 2 from the laptop to the PC, beside node 1, so the laptop runs only node 4. The tailnet was then checked on real devices, at home:

- Node 1 moved from the LAN overlay to `tailnet.yml` on the PC, on a fresh Cassandra volume, as `comp6231-node-1.example-tailnet.ts.net` (100.64.0.1), with the Ray head and its worker.
- Node 3 joined from the Proxmox VM as `comp6231-node-3` (100.64.0.3), then node 2 from the PC as `comp6231-node-2` (100.64.0.2) in about 70 s. `nodetool status` showed all three `UN`, and Ray had 4 nodes: the head and the three workers.
- While node 2 joined, the agents' `QUORUM` lease scans timed out. Afterwards both agents read at `QUORUM` with no failures, and node 1's agent took a zone from node 2 in 17.3 s.
- Each node's single-use auth key goes in `cluster/tailscale-<n>.env`, or `.env` for a machine's only node, and is used only at the first join.
- Node 4 on the laptop has not joined yet, and no data is loaded on the new ring.

The run across devices and the fallback for a slow leave are still to do.

### Task 5: Dispatch Agents

Build `dispatch-agents/`: light `dispatch-agent` containers, one per node, plus optional `local-llm` containers and an optional hosted model. Covers fault tolerance of the agents and demo steps 1 and 4.

- Zone agents: zones are groups of arrondissements. Each cycle, the agent holding a zone:
  - reads `station_status_latest` and `station_demand_forecast` at `QUORUM`, with the board's fallback to `ONE`
  - plans truck moves (rebalancing) with min-cost flow over the zone's surplus and deficit stations, within the truck's capacity, and writes `dispatch_plans`
  - compares the next cycle's state with what it expected
  - never depends on the model to plan
- Moves between zones: settled by the contract-net protocol in `dispatch_tenders`. A zone short of bikes or docks posts a call, surplus zones bid, and the best bid is awarded. There is no coordinator container.
- Leases: zones and anomaly suspects are claimed in `agent_leases` with lightweight transactions (`INSERT ... IF NOT EXISTS USING TTL`, which uses Paxos) and renewed each cycle. A dead container's leases expire and other containers claim them. Starting another container spreads the zones over one more machine.
- Anomaly agent: rules pick a few suspect stations per cycle, from a stuck or 1970 `last_reported`, no change while forecast demand is high, or an entry in `system_alerts`. Every agent claims a share of the suspects, one lease per suspect, and investigates each of its own in a tool-use loop on a model:
  - Its read-only tools are `get_status_history`, `get_forecast`, `get_alerts` and `get_neighbours`. `get_neighbours` returns nearby stations and the stations linked by trips in `station_pair_flows`.
  - It finishes with `report_anomaly(kind, reason)`, which writes `station_anomalies`.
  - Tool calls are checked against a schema, and an invalid call goes back to the model as a tool error.
  - The model also writes a one-line reason for each awarded move between zones.
- Local model: an Ollama image with a pinned version, on any node started with the `model` profile, with a 4 GB limit. That node's agent announces its URL as `llm_url` in `node_registry` while the model answers, and the anomaly holder uses any announced model, its own node's first. It runs a small instruct model with tool calling, such as Qwen 2.5 3B at Q4 (about 2 GB). The weights are pulled once into a volume.
- Hosted model: any OpenAI-compatible API, OpenRouter by default, set in `.env` with `HOSTED_LLM_MODEL` and `HOSTED_LLM_API_KEY`. The key stays on its node and never enters the registry.
- Model order: an agent tries the hosted model first, OpenRouter by default, then the local models, its own node's first, or the reverse with `LLM_ORDER=local,hosted`. The team uses OpenRouter only. A model that fails hands the suspect to the next and is skipped for the rest of the cycle. Each verdict stores the model that decided in `model`.
- Fallback: if no model is offered, or every one fails, or the one answering runs out of steps, suspects are reported by the rules alone with `llm` false. Planning is unaffected.
- Evaluation: a replay of a real 2026 rush hour scores the empty and full station-minutes prevented, compared with doing nothing and with a greedy rules baseline.

Done when:

- Plans are produced each cycle from live data.
- Killing an agent container hands its zones to another container within one lease TTL, and the takeover time is reported.
- Plans carry the stale marker when the agents read at `ONE`.
- Moves between zones are settled by contract net, with no coordinator.
- The replay score is reported against both baselines, with the drift limitation stated.
- Anomalies are listed with the model's reason, and precision on a hand-checked sample is reported with and without the model.
- The rules fallback works with `local-llm` stopped.
- An agent run report gives plan latency per cycle, bikes moved, model latency and tokens per cycle, and takeover time (Figure F4 and Table T3).

Status: the zone agents are built, and were checked on the one-device cluster on 2026-11-26 with three agents and the 2026-11-13 20:00 UTC forecast hour.

- Nine zones are mapped from arrondissements. A station with no arrondissement, or an unknown one, joins the zone of its nearest mapped station.
- Each agent claimed three zones with no overlap and planned each one every 10 s at `QUORUM`. A zone plan took a p50 of about 0.4 s.
- After `docker kill` of `dispatch-agent-2`, the other two took its three zones 28.7 s after the kill, which was 29.8 s after its last renewal, within the 30 s TTL.
- With `cassandra-3` and `cassandra-4` stopped, every zone read fell back to `ONE` and its plan was marked stale. Lease transactions lost quorum, so zones were dropped at lease expiry and could not be claimed by anyone, which favours safety over availability. About 4 s after both nodes were back `UN`, all nine zones were held again at `QUORUM`.
- The state was the recorded replay with no live writer, so the same moves were planned every cycle. The reported bikes moved add up every cycle's plan, and drift is near zero.

Contract net was built and checked on the one-device cluster on 2026-11-26, in a 2.5-minute run with three agents and the same forecast hour.

- A zone posts a call for each station at risk that its own moves leave short, and holders of other zones bid from their nearest spare station within 5 km, at a cost of the distance in metres. After one cycle the poster awards the lowest cost with a lightweight transaction, and both zones store the move under an ID fixed by the tender.
- `dispatch_tenders` gained `station_id`, `posted_at`, `bid_station_id` and `awarded_at`, because a call has to name its station.
- The three agents posted 283 calls, made 187 bids and awarded 105 calls. A query partway through the run found 205 contract-net plan rows for 103 awards, about two per award. The final reports counted 210 traded moves. The gap may come from awards made after the query, or from a failed write, which was then counted and never retried. Retrying has since been fixed. Agent 3 started last and awarded calls that the earlier holders of its zones had posted.
- Only zones read at `QUORUM` trade. The outage run was not repeated with contract net, and that behaviour is checked only in unit tests.
- Distances are straight lines, so some awarded moves cross the river, such as Plateau to Longueuil at 3.5 km.
- Because the state is static, every zone stays short and posts new calls each cycle, so these counts are larger than live data would give.

The zone agents do not read `station_pair_flows`, because the forecast already covers each station's arrivals and contract net needs only distances. The anomaly agent's `get_neighbours` tool reads it instead.

The anomaly agent and the local model were built and checked on the one-device cluster on 2026-11-28, with four nodes, the live feed and `qwen2.5:3b` on node 4.

- Every agent competes for `role:anomaly`. The collector now also writes the `system_alerts` feed to a `system_alerts` table, and BIXI's 51 current alerts had all expired and named no station.
- A first run flagged stations by an old `last_reported` alone. 692 stations still held state from the 10 November replay because BIXI had dropped them from the feed for the winter, so all 16 verdicts, 7 from the model and 9 from the rules, were removed stations rather than anomalies. The rows were deleted, and the agent now ignores stations missing from every poll in the last hour, using `last_seen_at`, and takes the newest poll as now.
- With that fix the live feed gave no suspects near midnight. With the busy-silence rule lowered to 1 h and 2 trips, and the forecast hour fixed at 2026-11-13 20:00 UTC, the holder investigated 6 suspects in 2 cycles. The model made 16 requests and 15 tool calls with no tool errors, at a p50 of 10.9 s and p95 of 32 s per request, using about 2,800 prompt and 130 completion tokens per suspect. It confirmed all 6 and cleared none, and several reasons repeat the rule's text, so its precision needs the hand-checked sample. The stale forecast hour also makes stations look busier than they were.
- Stopping `local-llm-4` dropped its `llm_url` from the registry within 10 s, and the next cycle reported its suspects by the rules alone.
- After `docker kill` of the anomaly holder, node 2 took the role 21 s later, 30.5 s after the last renewal, and used node 4's model through the registry.
- One run report was lost, because an agent waiting on the model was killed when its container was recreated.

Hosted models were added on 2026-11-28 for the three-device setup, since only the PC has memory to spare for a local model. The holder now tries an ordered list of models and fails over between them, and each verdict records its model. This is checked only in unit tests, and no run has used a hosted model yet.

The replay scorer was built and run on the one-device cluster on 2026-11-30. It replays 06:00 to 10:00 on Thursday 27 August 2026, the busiest August weekday morning, with 29,401 trip events. All 1,111 stations start from the recorded 2026-11-11 06:15 snapshot. The forecasts are the model's, for that out-of-sample day. Each zone has 2 trucks of 20 bikes, planning runs every 10 minutes, and a move takes 10 minutes plus the distance at 20 km/h.

|Policy|Empty station-minutes|Full station-minutes|Failed trips|Bikes moved|
|-|-|-|-|-|
|Doing nothing|32,882|4,610|3,772|0|
|Greedy rules|26,829 (18.4% fewer)|3,879 (15.9% fewer)|3,579 (5.1% fewer)|604|
|Agents|30,335 (7.7% fewer)|3,860 (16.3% fewer)|3,516 (6.8% fewer)|891|

This single-morning table predates the truck and bike-count fixes and is provisional. The final evaluation, in `docs/ai-usage.md` and the design decisions report, replaces it, and the 6.8% figure must not be used.

- The event count matched a direct count of `station_trips_by_day`, and a rerun gave identical totals.
- The agents beat greedy on full stations and failed trips, but lose on empty minutes.
- The replay showed `MovePlanner` capping a zone's moves only by total bikes (trucks times capacity), so it planned more moves than its trucks could make. It now keeps its largest moves, one per truck, and leaves the rest short or spare for contract net. This also applies to the live agents.
  - The fix left every total above unchanged, because the replay already gave trucks to the largest moves first.
  - The agents' dropped moves fell from 1,092 to 432. These are moves, mostly awarded by contract net, whose origin zone has no free truck.
  - So the extra moves do not explain the empty-minute gap.
  - A likely cause is that the agents plan from the forecast hour ahead, and spend trucks on stations forecast to fill as well as to empty. Greedy rules fill stations already near empty, which counts directly in empty minutes. This is not yet tested.
- The start state comes from November and the trips from August, so the counts drift, as the report's limitations state.

On 2026-12-01 the anomaly work was sharded across agents, and OpenRouter became the only model. It was checked on the one-device cluster.

- Every agent now runs the anomaly loop. It claims up to 3 suspects per cycle, each with its own lease (`suspect:<day>:<station>`), and keeps a finished suspect's lease until midnight. The `role:anomaly` holder is gone.
- The hosted model is tried first by default (`LLM_ORDER=hosted,local`), and the team uses OpenRouter only. A dropped connection (`http.client.IncompleteRead`) now counts as a failed model in both clients, instead of crashing the agent.
- `bixi-compare-models` (service `dispatch-model-compare`) asks several hosted models about the same 8 suspects and writes nothing. In `results/task-5/model-compare-20261201T141503Z.json`, five models all decided every suspect with no tool errors:
  - **Gemini 3.5 Flash Lite** was fastest: p50 1.0 s, 2.8 s per suspect, about 2,000 tokens per suspect. It agreed with the majority on anomaly versus normal for 7 of 8, and was chosen.
  - **Claude Haiku 5.5** also agreed on 7 of 8, at 6.6 s per suspect, with the most useful reasons.
  - **GLM 5.3 Flash** agreed on 7 of 8. GLM and **Qwen 3.8 Flash** had p95 latencies near 50 s.
  - **DeepSeek V4.1 Flash** ran over 18 minutes on 8 suspects and was dropped.
  - Agreement is not precision, and the suspects came from loosened rules on a winter feed.
- Sharding run (`results/task-5/sharding-20261201T143300Z.json`), with 20 s cycles and 60 s claims:
  - 1 agent cleared 8 suspects in 54.4 s.
  - 2 agents split them 5/3 in 30.3 s.
  - 4 agents split 7 suspects 3/3/1/0 in 5.0 s.
  - No station was investigated twice. The speedup comes from each agent's limit of 3 claims per cycle.
- Killing an agent left two working claims with 55 s to run. The other agent decided both 70.5 s and 72.8 s after the kill, within the claim TTL plus one cycle.
- The earlier test runs' rules-only anomalies (222 rows) and suspect leases were deleted.

On 2026-12-03 a model review of each zone's plan was added (#69), checked only in unit tests. After the solver stores a plan, a background job asks the hosted model to keep, drop or reorder its moves, choosing only among them, and stores one plain-language reason per move on the move's row at `QUORUM`, with a fallback to `ONE`. With no valid answer the solver's order stands, marked `rules`. The replay scorer can add the reviewed agents as a fourth policy with `REPLAY_PLAN_REVIEW=true`. No run has used it yet.

On 2026-12-03 a shared AI client was added for the agents (#68): one guarded hosted model (Gemini 3.5 Flash Lite by default) behind a per-call timeout, a per-minute token budget, daily cost caps per agent and for the cluster, and a breaker after repeated failures. It asks for answers checked against a JSON schema, or for one of a list of options, on worker threads after the solver's plan is written. Each agent writes its calls per minute, tokens, p50 and p95 latency, cost and fallback rate to `agent_ai_metrics`, and every board serves them at `/api/ai`. Checked only in unit tests, not on the cluster.

On 2026-12-03 contract-net awards moved to the model, checked only in unit tests (#67). When a call's bid window passes, its poster sends the bids to the shared model client as a queued job, and keeps the call open until the answer arrives, at most the model timeout plus one cycle. The model can only pick a zone that bid, and writes one line of reason. If it declines, fails or is late, or the queue is full, the nearest bid wins as before. The award is still the same lightweight transaction, and it now stores `award_reason` and `award_model` (the model's label, or `rules`) in `dispatch_tenders`, and the reason in the traded move's plan. The run report counts awards by model and by rules.

On 2026-12-03 the replay scorer gained the evaluations the design review asked for (#110), checked only in unit tests and a synthetic smoke run, with no real run yet: `bixi-priority`, an emulation of BIXI's own priority rules from Silva, Aloise and Jena (CIRRELT-2022-16), `central`, one min-cost flow over every station, `agents-ai-trades`, where the hosted model picks contract-net winners (`REPLAY_TRADE_ADVICE`), and several mornings in one run (`REPLAY_DAYS`) with a summary of each policy's spread and paired 95% intervals. A run needs the 2026 trip rows, which the tailnet ring does not hold. `bixi-judge-anomalies` (#111) scores a model-compare report's verdicts against BIXI's own later flags (not installed, renting or returning, or an alert), beside the base rate among other stations.

On 2026-12-03 the replay's trucks became more realistic, checked only in unit tests: a move's bikes leave its origin when the truck loads them, after half the handling time, bikes that find no free dock go back, and each truck drives empty from its last drop to its next pickup. The replay then stopped failed trips from creating or losing bikes (#116): a failed rental drops that trip's return, and a failed return docks at the nearest free dock. Trips crossing the window's edges still add or remove bikes. The first evaluation run on the PC that day predates this, so its numbers are provisional until the replays are rerun.

On 2026-12-03 truck routes and zone anomalies were added, for the live agents and the replay alike, checked only in unit tests:

- One shared router gives a zone's moves to its trucks. `AGENT_MOVES_PER_TRUCK=1` keeps one pickup and one drop per trip. With more, 3 by default live and in the replay since #133, a truck may chain stops, within its capacity and `AGENT_ROUTE_MAX_MINUTES`, only when that serves stations sooner. Stored moves gain `truck`, `pickup_stop` and `drop_stop` in `dispatch_plans`. Live, trucks are not tracked, so each cycle starts with every truck free, and moves left out are not stored.
- Zone anomalies, on live by default since #133 (`AGENT_ZONE_ALERTS=false` turns them off): a known event from a built-in 2026 list, or a demand surge against a snapshot 10 minutes old, leaving out stations a truck move touched. The model then chooses how early the zone acts (risk threshold times 1, 2 or 3), and each answer goes to `station_anomalies` as `zone:<zone>`. In the replay this is the `agents-ai-orchestrated` policy.
- The evaluation gained named groups of windows (`EVAL_WINDOWS`: mornings, event afternoons and fireworks nights), a forecast holdout (`EVAL_FORECAST_TEST_START`) and chaining for every policy (`EVAL_MOVES_PER_TRUCK`). No run has used them yet, and nothing is deployed to the nodes.
- The demo console draws each truck route with more than two stops as a dashed line through them, lists such a move's truck and stops, and names a zone anomaly by its zone. Checked only in unit tests and with stub data in a browser.

On 2026-12-04 the first final evaluation run on the PC failed while writing forecasts (#127). Training finished, but `run.sh` forecast every hour from the first replayed day to the last, 2,304 hours and about 2.5 million station-hours, and the write ran out of memory and timed out. Forecasting now takes `FORECAST_RANGES`, and `run.sh` passes only the replayed windows' hours, 100 hours and about 108,000 rows for the default groups (1,082 stations, as in `results/task-3/training-20261202T222735Z.json`), since the replay reads only the hours its window covers. Rows are written in batches of 2,000 with 16 in flight, and a batch's timed-out rows are retried up to 5 times with a doubling pause. `EVAL_FORECAST` (`--forecast`) trains and forecasts again while `--no-load` reuses the loaded trips and start state. Checked only in unit tests.

On 2026-12-04 the model got richer context and a new decision, truck loans between zones, checked only in unit tests. Every dispatch question to the model (plan review, trade pick, zone anomaly and loan) now states the counts the replay scores (empty minutes, full minutes and failed trips), a trade pick sees both stations' counts and expected change and each bidder's spare truck trips, a plan review sees the zone's truck trips, and a zone anomaly sees its trucks, and in the replay how many are busy. With `AGENT_TRUCK_LOANS=model` (the default, so live runs what `agents-ai-loans` evaluates) or `rules`, a zone whose trucks leave stations at risk unserved may borrow one truck for the rest of the hour from a zone that serves all its own, claimed by a lightweight transaction in `truck_loans`, with each zone's need in `zone_needs`. The same class runs live and in the replay, as `agents-loans` (the rules choose the lender) and `agents-ai-loans` (`REPLAY_LOAN_ADVICE`, the model chooses or declines), so the model is compared with the rules' loans and not only with more trucks. Replay results now keep up to 40 decisions of each kind with their reasons. No run has used these yet.

On 2026-12-04 both sides of a contract-net trade began asking the model, checked only in unit tests. With `AGENT_BID_ADVICE=model` (the default, so live runs what `agents-ai-bids` evaluates) a bidding zone asks the model, at most once per `AGENT_BID_ADVICE_MINUTES`, how much to offer from each spare station in reach of an open call (at most 8), seeing its stations at risk, its truck trips left and known events within two hours, or under way, near each station. Each bid stores the reason and who set it (`bid_reason`, `bid_model`), and the poster's model reads it when picking the winner. Until the model answers, or when it fails, a fixed hold-back rule offers half of each spare. The replay runs the rule as `agents-holdback`, the rule with model winner picks as `agents-ai-trades-holdback`, and the model on both sides as `agents-ai-bids` (`REPLAY_BID_ADVICE`), compared with the rule twin, `agents-ai-trades` and `agents`. No run has used these yet.

The precision check is still to do.

### Shared by All Tasks

- Each task contributes its report subsection to the PVLDB report (at least 4 pages, to satisfy both specs).
- Presentation: 1 minute of story, then 1 minute per feature. Demo: under 1 minute per step.

### Report Metrics

A 4-page report fits about 4 figures and 3 tables. Each comes from files in `results/`, following the Results rule above.

|Item|Metrics|Source|Task|
|-|-|-|-|
|F1 Architecture|None, a diagram|Drawn|Shared|
|F2 Fault-tolerance timeline|Per-second `QUORUM` success and failure, read latency p50/p99 and the board's consistency level, with node stops and restarts marked|Request logs and capture markers|2, 3, 4|
|F3 Scaling|Load time and speedup for 1, 2 and 4 workers. Token ownership and load per node before and after the fifth node, and its join or leave and streaming time|`LoadReport`, `nodetool status` and `netstats`|1, 4|
|F4 Replayed rush hour|Empty and full station-minutes over time, for doing nothing, the rules baseline and agent plans|Replay scorer|5|
|T1 Data|Files, sizes, rows, loaded, skipped and unmatched counts, match rate per year, GBFS hours and snapshots, on-disk size per node|`LoadReport`, `du`, `nodetool tablestats`|1|
|T2 Consistency levels|Throughput and p50/p95/p99 latency at `ONE`, `QUORUM` and `ALL`, and replicas a `QUORUM` read contacts|Benchmark report, `proxyhistograms`, `TRACING ON`|2|
|T3 Forecast and agents|MAE and RMSE versus the weekday-and-hour average, training time, plan latency, bikes moved, anomaly precision with and without the model, model latency and tokens, lease takeover time|Training and agent run reports|3, 5|

Numbers for the Demo Scenario text: time for a stopped node to return to `UN`, outage writes present after restart, lease takeover time after an agent container is killed, training time with a worker killed, and disk and memory per node.

## Known Risks

- The Ray head runs only on the `seed` node, with no election, so losing that node stops Ray jobs until it returns. It stays a known limit because:
  - Ray keeps the cluster state in the head's control store. Recovering it needs GCS fault tolerance with an external Redis, which would become the next single point unless replicated, so a newly elected head would start empty.
  - Workers join a fixed `RAY_ADDRESS`, so a head elected elsewhere would need every worker restarted against a new address.
  - Running jobs belong to the old head and rerun from the start either way. Both jobs are safe to rerun: the pipeline writes the same keys, and training retries.
  - Ray serves only the batch path, the pipeline and training started by hand. The live path (collector, writer, Cassandra, boards, agents, contract net) never touches Ray, and the demo kills a Ray worker, which is handled, not the head.
  - Electing heads would take several hours and add no new distributed feature, since the collector role already shows leader election, and zones and suspects show leases.
- Disk use: each trip is stored twice with 3 copies, so about 6 times the CSV size before Cassandra's compression, spread over the nodes. Loading only 2026 trips keeps this to about 11 GB, and 2025 goes in only as hourly counts.
- The one-device cluster cannot test Wi-Fi latency, clock drift or a device losing power. An idle local node already uses about 1.7 GB of its 2 GB limit, so watch for out-of-memory restarts under heavy load.
- Loading and streaming over Wi-Fi will be slow. Load data before the demo, join every node before the talk, and rehearse and time node 5 leaving, since it may not finish within the demo.
- Campus Wi-Fi may block traffic between devices. The nodes talk over the tailnet, which falls back to Tailscale's relays when direct connections are blocked, at a higher latency. Keep a phone hotspot as a fallback for the laptop.
- Cassandra has no built-in dashboard, so the demo relies on the Cluster View page from Task 2. Ray has its own dashboard on port 8265.
- The local model needs about 2 GB of RAM beyond its host's nodes, and is slow on CPUs, so cap the suspect stations investigated per cycle and keep the rules fallback. Pull the model weights before the demo, since there may be no internet, and with no internet the hosted model falls back too. The Proxmox server cannot run the model, so run it on the PC.

## Working Preferences

@AGENTS.md
