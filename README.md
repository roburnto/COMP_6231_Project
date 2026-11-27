# Keeping BIXI Moving

A fault-tolerant distributed system that warns BIXI Montréal's rebalancing crews which stations are about to run out of bikes or docks. Live station status streams into a replicated Cassandra cluster. Ray trains a shared demand model across the nodes, and a dispatch board ranks the stations at risk, staying up while nodes fail. Everything runs in Docker, on one machine or across four laptop VMs. Built for COMP 6231 (Distributed Systems), Fall 2026, Team 7.

```mermaid
flowchart LR
  feed[BIXI GBFS feed<br/>every 10 s] --> collector[Collector<br/>and live writer]
  trips[Trip history<br/>23.7 M trips, 4.7 GB] --> pipeline[Ray pipeline<br/>map and reduce]
  collector -->|QUORUM writes| cassandra[(Cassandra<br/>4 nodes, RF 3)]
  pipeline --> cassandra
  cassandra --> training[Ray LightGBM<br/>distributed training]
  training -->|forecasts| cassandra
  cassandra -->|QUORUM, falls back to ONE| board[Dispatch board]
  cassandra <-->|leases, plans, tenders| agents[Agent containers<br/>leases and contract net]
  agents -.-> llm[Local open model]
```

## Distributed Features

|Feature|How it is built|How to see it|
|-|-|-|
|Sharding|Cassandra's consistent-hashing ring places each station-day partition on 3 of the nodes|`nodetool getendpoints` gives different replica sets for different keys|
|Replication with quorum|Replication factor 3, with writes and reads at `QUORUM` (2 of 3)|`TRACING ON` shows a `QUORUM` read contacting 2 replicas|
|Fault tolerance|The board falls back from `QUORUM` to `ONE` with a stale marker, and Ray retries a lost training worker from a checkpoint|Stop Cassandra nodes or a Ray worker while the board and training run|
|Horizontal scaling|A fifth Cassandra and Ray node joins a running cluster (configured, not yet timed)|`nodetool status` shows token ownership before and after|
|Lease failover|Agent containers claim zones with Cassandra lightweight transactions, which use Paxos|Kill an agent container, and another claims its zones|

## Measured Results

All of these were measured on the one-device cluster (four Cassandra and four Ray nodes in Docker on one machine), not yet on laptops.

|Experiment|Result|
|-|-|
|Trip pipeline|23,753,414 rows reconciled into loaded, skipped and unmatched counts in 197 s, writing 8,256,838 station-pair flow rows. A rerun gave an identical report|
|Live writer replay|One recorded hour written at about 1,590 writes per second with no failures. Replaying it again left row counts unchanged|
|Consistency levels|`QUORUM` write p50 17 ms and read p50 22 ms|
|Demand model (August 2026)|LightGBM MAE 1.466 against 1.550 for the weekday-and-hour average on departures, and 1.439 against 1.534 on arrivals|
|Worker killed in training|Ray retried the lost worker, and accuracy was identical|
|Two of four nodes down|1,117 of 2,227 `QUORUM` reads failed, and the board switched to `ONE` with a stale marker. It returned to `QUORUM` once the nodes came back|
|Agent container killed|Of three agents holding nine zones, the other two claimed the killed agent's three zones 29.8 s after its last renewal, within the 30 s lease. With two Cassandra nodes down, the agents planned at `ONE` with a stale marker|
|Contract net|In about 2.5 minutes, three agents posted 283 calls, made 187 bids and awarded 105 calls. A query partway through found about two plan rows per award, one in the poster's zone and one in the winner's|

## Components

You only need Docker with Compose.

|Path|What's in it|Status|
|-|-|-|
|`collector/`|GBFS feed collector, live Cassandra writer, replay and consistency benchmark|Built|
|`cassandra/`|Keyspace and table definitions|Built|
|`common/`|Shared Cassandra connection, request logging and settings parsing|Built|
|`cluster/`|Cassandra and Ray nodes, for one device or several laptops|One device built, laptops not tested|
|`pipeline/`|Ray jobs that clean the trip CSVs and load Cassandra|Built|
|`forecasting/`|Distributed LightGBM training on Ray|Built|
|`dispatch-board/`|Page that ranks stations about to run out of bikes or docks|Built|
|`dispatch-agents/`|Agent containers that lease zones, plan truck moves and trade moves between zones|Zone agents and contract net built. The local model not built|
|`results/`|JSON reports from every run|Built|
|`data/`|Raw data, not tracked by git ([format](data/README.md))|Not tracked|
|`proposal/`|Project proposal (LaTeX)|Built|

## Collecting GBFS data

From the repo root:

```bash
docker compose up -d --build gbfs-feed-collector
docker compose logs -f gbfs-feed-collector
docker compose stop gbfs-feed-collector
```

Snapshots go to `data/raw/gbfs/`. The collector restarts with Docker and only records while Docker is running.

Only run the collector on one machine at a time. On first start it pulls any archive files the machine is missing, without replacing local ones, and restarts don't store unchanged feeds again.

## Shared recordings

Recordings live in a private Backblaze B2 bucket. Only finished hourly files are uploaded, and nothing is ever deleted.

To set up the bucket (only needed once):

1. Create a free Backblaze account. Make sure it doesn't ask for a payment card, since the project has to stay free.
2. Create a private bucket.
3. Create two application keys limited to that bucket: one read/write, and one read-only for teammates.
4. Copy `.env.example` to `.env` and add the read/write key. Don't commit `.env` or paste keys in chat.

Then start the uploader:

```bash
docker compose up -d gbfs-archive-uploader
docker compose logs -f gbfs-archive-uploader
```

To download recordings, make a `.env` with the read-only key and pick a date range. This one gets 10 to 16 November 2026, about 1 GB:

```bash
docker compose run --rm -e GBFS_DOWNLOAD_INCLUDE="*/date=2026-11-1[0-6]/**" gbfs-archive-downloader
```

The free tier allows about 1 GB of downloads per day across the team, so only fetch what you need.

## Trip history

Task 1 needs the full 2025 CSV and the January–August 2026 CSV from [BIXI open data](https://bixi.com/en/open-data/). Put the original archives and their extracted, unmodified CSVs in `data/raw/trip_history/`. A zip alone is not read by the pipeline. The expected inputs contain 14,249,363 and 9,504,051 trips respectively.

## Cluster

Each node is one Cassandra container and one Ray worker. Application code only reads `CASSANDRA_CONTACT_POINTS`, `RAY_ADDRESS` and `TRIP_DATA_DIR`, so the same code runs on one device or on laptops.

### One device

Four nodes can use up to about 18 GB of memory (about 9 GB idle). The first start takes a few minutes because each node waits for the previous one.

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env up -d --build
docker exec comp6231-bixi-cassandra-1 nodetool status
docker exec comp6231-bixi-ray-head ray status --address 127.0.0.1:6379
```

The Ray Dashboard is at <http://127.0.0.1:8265>. It shows workers, jobs and task progress. On laptops, use the first VM's address instead.

Stop and restart a node to simulate a failure:

```bash
docker stop comp6231-bixi-cassandra-4
docker start comp6231-bixi-cassandra-4
```

Add the fifth node:

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env --profile scale up -d cassandra-5 ray-worker-5
```

Short on memory? Three nodes is the minimum for replication factor 3:

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env up -d cassandra-1 cassandra-2 cassandra-3 cassandra-init ray-head ray-worker-1 ray-worker-2 ray-worker-3
```

Shut it down (add `-v` to delete the data too):

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env --profile scale down
```

### Laptops

Not tested on real laptops yet. Only the configuration has been validated.

On each VM:

1. Copy `cluster/lan.env.example` to `cluster/lan.env` and set `NODE_NUMBER` and `NODE_IP`.
2. Copy the trip CSVs to `data/raw/trip_history/`.
3. Allow all traffic between VMs on the router's subnet. Cassandra and Ray both use several ports.

Start the first VM with the Ray head:

```bash
docker compose -f cluster/docker-compose.lan.yml --env-file cluster/lan.env --profile head up -d --build
```

Then start the other VMs, one at a time:

```bash
docker compose -f cluster/docker-compose.lan.yml --env-file cluster/lan.env up -d --build
```

Once three nodes show `UN`, apply the schema from any one VM:

```bash
docker compose -f cluster/docker-compose.lan.yml --env-file cluster/lan.env --profile init up cassandra-init
```

## Loading the trip data

With the cluster running, this cleans both CSVs across the Ray workers and loads Cassandra. It needs the trip CSVs in `data/raw/trip_history/` and at least one recorded `station_information` snapshot. Add `--build` after changing the pipeline.

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env --profile jobs run --rm --name comp6231-bixi-trip-data-pipeline trip-data-pipeline
```

It finishes by printing a report, and fails if any input row is unaccounted for. A complete Task 1 run must report 23,753,414 input rows across 2025 and 2026. The report distinguishes trip-event writes from input trips: each matched trip can write a departure and an arrival. Only 2026 writes trip events; both years contribute hourly counts. Average demand ends before August 2026 to preserve Task 3's evaluation month.

Reruns with the same CSVs, station reference and settings overwrite the same keys and aggregate values. For repeatability checks, use a fixed copy of the recorded GBFS directory: the pipeline selects its newest readable station snapshot, so new recordings can change station matching between runs.

Trip and aggregate inserts use batches of at most 32 rows sharing the same partition key. Transient timeouts on these idempotent writes retry through another coordinator, up to three times, at the original `QUORUM` consistency. Persistent failures still fail the task. The driver logs completed chunks as the load progresses.

|Setting (pass with `-e`)|Default|Purpose|
|-|-|-|
|`PIPELINE_TRIP_WRITE_YEARS`|`2026`|Years that write individual trip rows. Leave empty to write none|
|`PIPELINE_MAX_CHUNKS_PER_FILE`|None|Process only part of each file. Samples never change hourly counts or demand|
|`PIPELINE_CHUNK_BYTES`|`67108864`|Size of each piece of a CSV|
|`PIPELINE_PARTITIONS`|`16`|Number of reduce tasks|
|`PIPELINE_WRITE_CONCURRENCY`|`32`|Concurrent Cassandra requests per writer|

Build the worker image before running pipeline tests. Normal pipeline image builds also run the tests, and a failure prevents the runtime image from being built.

```bash
docker build -t comp6231-bixi/ray-node:0.1 cluster/ray-node
docker build --target test pipeline
docker run --rm -v "${PWD}/pipeline:/io" ghcr.io/astral-sh/ruff:0.17.2 check
docker run --rm -v "${PWD}/pipeline:/io" ghcr.io/astral-sh/ruff:0.17.2 format --check
```

## Forecasting

With the cluster running and the hourly counts loaded, this trains one shared LightGBM model across the Ray workers, with the training data split between them and the station as a model input. It reports August 2026 accuracy against the weekday-and-hour average, and writes 24 hours of forecasts to `station_demand_forecast`. If a worker is lost, Ray retries it from the last checkpoint.

```bash
docker compose -f forecasting/docker-compose.yml --env-file cluster/local.env run --rm --name comp6231-bixi-demand-forecasting demand-forecasting
```

Each run writes a report to `results/task-3/training-<time>.json`. Pass settings with `-e`, for example `-e FORECAST_WINDOW_START=2026-11-18T07:00` to forecast a chosen morning.

|Setting|Default|Purpose|
|-|-|-|
|`FORECAST_WINDOW_START`|Now|First forecast hour, as Montréal local time|
|`FORECAST_WINDOW_HOURS`|`24`|Hours forecast for each station|
|`FORECAST_TRAIN_WORKERS`|`4`|Ray workers that train the model|
|`FORECAST_TEST_START`, `FORECAST_TEST_END`|`2026-08-01`, `2026-09-01`|Held-out month for accuracy|
|`FORECAST_MAX_FAILURES`|`3`|Worker failures tolerated before training gives up|

## Writing station status to Cassandra

With the cluster running, the collector can also write every `station_status` snapshot to `station_status_history` and `station_status_latest` at `QUORUM`. It is the same single collector, so BIXI is still polled once. Cassandra writes run on their own thread and never delay or block the raw files: if the cluster is down the collector keeps recording and connects once it is back. Rebuild the image after changing the collector.

```bash
docker compose -f docker-compose.yml -f docker-compose.live.yml --env-file cluster/local.env up -d --build gbfs-feed-collector
```

Without `docker-compose.live.yml` the collector writes only the raw files, as before. A bad Cassandra setting only disables the writer and is logged.

Applying the overlay recreates the collector container, so recording stops for a few seconds. Only run it on the one machine that is recording, never on a second machine, since that would start a second collector.

Replay recorded snapshots into Cassandra. Times are UTC, and `REPLAY_SPEED=60` plays an hour in a minute (`0`, the default, is as fast as possible). Replaying the same snapshots again rewrites the same rows, and an older snapshot never overwrites a newer latest state.

```bash
docker compose -f docker-compose.yml -f docker-compose.live.yml --env-file cluster/local.env --profile tools run --rm -e REPLAY_START=2026-11-10T12:00 -e REPLAY_END=2026-11-10T13:00 -e REPLAY_SPEED=60 gbfs-snapshot-replay
```

Measure write and read throughput and latency at `ONE`, `QUORUM` and `ALL`. It writes synthetic rows for stations named `benchmark-0` to `benchmark-63`, which no real station uses.

```bash
docker compose -f docker-compose.yml -f docker-compose.live.yml --env-file cluster/local.env --profile tools run --rm cassandra-consistency-benchmark
```

Results go to `results/task-2/`. The live writer appends one summary line per minute to `live-writer.jsonl`, with successes, failures and p50/p99 latency for each table and consistency level, and the request rate. Replay and the benchmark append one line per request to `replay.jsonl` and `consistency-benchmark.jsonl`. These `.jsonl` logs are not tracked by git. Each run also writes a report, `replay-<time>.json` or `consistency-benchmark-<time>.json`, which is tracked. Reports say `one-device` unless `BIXI_DEPLOYMENT=laptops` is set. Benchmark rows expire after a day.

|Setting|Default|Purpose|
|-|-|-|
|`CASSANDRA_WRITE_CONCURRENCY`|`32`|Requests in flight|
|`CASSANDRA_REQUEST_TIMEOUT_SECONDS`|`10`|Client timeout per request|
|`BENCHMARK_REQUESTS`|`2000`|Writes, then reads, per consistency level|
|`BENCHMARK_WARMUP`|`200`|Untimed writes first|
|`CASSANDRA_NETWORK`|`comp6231-bixi-cluster_default`|Docker network the cluster runs on|

## Dispatch board

With the cluster running, the board ranks in-service stations by how close they are to running out of bikes or docks within the hour. It uses each station's latest state and its forecast for that hour. It reads at `QUORUM`. If any `QUORUM` read fails, it reads again at `ONE` and shows a "possibly stale" banner, and the next refresh tries `QUORUM` again.

```bash
docker compose -f dispatch-board/docker-compose.yml --env-file cluster/local.env up -d --build
```

The page is at <http://127.0.0.1:8080>, and its data at <http://127.0.0.1:8080/api/board>. Forecasts only exist for the hours the last forecasting run covered. To show one of them, set `BOARD_FORECAST_HOUR`; without a forecast, a station is ranked on its current counts alone.

```bash
BOARD_FORECAST_HOUR=2026-11-13T20:00:00Z docker compose -f dispatch-board/docker-compose.yml --env-file cluster/local.env up -d --build
```

Each read is logged to `results/task-2/dispatch-board.jsonl`, which is not tracked by git. That is about 2,200 reads per refresh, or about 2 MB per minute, so delete the file between experiments.

|Setting|Default|Purpose|
|-|-|-|
|`BOARD_REFRESH_SECONDS`|`10`|Time between refreshes, the feed's TTL|
|`BOARD_TOP`|`25`|Stations shown|
|`BOARD_READ_CONCURRENCY`|`64`|Reads in flight|
|`CASSANDRA_REQUEST_TIMEOUT_SECONDS`|`5`|Client timeout per read|

## Dispatch agents

Each agent container claims a share of the nine zones (groups of arrondissements) in `agent_leases`. It uses lightweight transactions: `IF NOT EXISTS` to claim, and `IF holder = ?` to renew or release, each with a TTL. There is no coordinator. Each cycle an agent:

- renews its zones
- gives up any beyond its fair share when more agents are alive
- claims free zones up to that share

A killed agent stops renewing, so its leases expire after one TTL and the others claim its zones.

For each zone it holds, the agent reads every station's latest state and forecast at `QUORUM`, or at `ONE` with a stale marker. It then plans truck moves as a min-cost flow:

- bikes go from stations above half full to stations below it, shortest distance first
- every move must help a station projected to have fewer than `AGENT_RISK_THRESHOLD` bikes or docks
- each move is at most one truckload, and each zone has `AGENT_TRUCKS_PER_ZONE` truckloads per cycle

Moves are written to `dispatch_plans` at the level the state was read at.

Stations a zone cannot fix by itself are traded with other zones by contract net, through `dispatch_tenders`, with no coordinator. Only zones read at `QUORUM` take part:

- **Call:** a zone posts a call for each station at risk that its own moves left short of bikes or docks, up to `AGENT_CALLS_PER_ZONE` each cycle.
- **Bid:** holders of other zones bid from their nearest station that can spare bikes or docks within `AGENT_MAX_MOVE_M`. The cost is the distance in metres, and bikes already offered in live bids are not offered again.
- **Award:** after one cycle, the posting zone awards the lowest-cost bid with a lightweight transaction (`IF awarded_to = null`), so a call is awarded once even if two agents briefly hold the zone.
- **Plans:** the poster and the winner both store the awarded move in their own zone's `dispatch_plans`, under an ID fixed by the tender, so an agent taking over a zone rewrites the same row.

Tenders expire after `AGENT_TENDER_TTL_SECONDS`, and a station is not called for again while a call for it is live.

```bash
AGENT_FORECAST_HOUR=2026-11-13T20:00:00Z docker compose -f dispatch-agents/docker-compose.yml --env-file cluster/local.env up -d --build
```

This starts three agents, `dispatch-agent-1` to `dispatch-agent-3`. To see the failover, run `docker kill comp6231-bixi-dispatch-agent-2`, and the others log `Took over` once its leases expire. `docker stop` instead releases the zones at once.

Each request is logged to `results/task-5/dispatch-agent-<id>.jsonl`, which is not tracked by git. On stop, each agent writes `results/task-5/agent-run-<id>-<time>.json` with:

- plan latency
- moves and bikes moved
- stale plans
- drift between expected and observed bikes
- each takeover, with the time from the previous holder's last renewal
- contract-net calls, bids, awards, and traded moves and bikes

If too few replicas of a zone's lease are up for a lightweight transaction, the agent keeps planning the zone until its lease would have expired, then stops. No other agent can claim the zone until the replicas return. Leases favour safety over availability.

|Setting|Default|Purpose|
|-|-|-|
|`AGENT_CYCLE_SECONDS`|`10`|Time between cycles|
|`AGENT_LEASE_TTL_SECONDS`|`30`|Lease lifetime without renewal, at least two cycles|
|`AGENT_TRUCK_CAPACITY`|`20`|Bikes per move|
|`AGENT_TRUCKS_PER_ZONE`|`2`|Truckloads per zone and cycle|
|`AGENT_RISK_THRESHOLD`|`3`|Projected bikes or docks below which a station is at risk|
|`AGENT_MAX_MOVE_M`|`5000`|Longest move, in metres|
|`AGENT_CALLS_PER_ZONE`|`3`|Contract-net calls a zone posts per cycle|
|`AGENT_TENDER_TTL_SECONDS`|`600`|Lifetime of calls, bids and awards, at least three cycles|
|`AGENT_FORECAST_HOUR`|Current hour|Fixed forecast hour, for hours a forecasting run covered|

## Development

Tests run during the image build, so a failing test fails the build:

```bash
docker build -f collector/Dockerfile --target test .
```

Format and lint with Ruff (config is in `collector/pyproject.toml`, docstrings are Google style):

```bash
docker run --rm -v "${PWD}/collector:/io" ghcr.io/astral-sh/ruff:0.17.2 format
docker run --rm -v "${PWD}/collector:/io" ghcr.io/astral-sh/ruff:0.17.2 check
```

## Building the proposal

```bash
docker compose -f proposal/docker-compose.yml run --rm --name comp6231-bixi-proposal-latex-builder proposal-latex-builder
```

Output is `proposal/build/proposal.pdf`.
