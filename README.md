# Keeping BIXI Moving

A live dispatch board that warns BIXI Montréal crews when stations are about to run out of bikes or docks. Built on Cassandra and Ray for COMP 6231 (Fall 2026), Team 7.

Work in progress. The GBFS collector, the cluster setup, the trip pipeline, the live Cassandra writer, forecasting and the dispatch board are built, and checked on one device only. The Cluster View and the dispatch agents are not built yet.

You only need Docker with Compose.

|Path|What's in it|
|-|-|
|`collector/`|GBFS feed collector|
|`cassandra/`|Keyspace and table definitions|
|`cluster/`|Cassandra and Ray nodes, for one device or several laptops|
|`dispatch-board/`|Page that ranks stations about to run out of bikes or docks|
|`data/`|Raw data, not tracked by git ([format](data/README.md))|
|`proposal/`|Project proposal (LaTeX)|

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
