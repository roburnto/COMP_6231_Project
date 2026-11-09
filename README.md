# Keeping BIXI Moving

A live dispatch board that warns BIXI Montréal crews when stations are about to run out of bikes or docks. Built on Cassandra and Ray for COMP 6231 (Fall 2026), Team 7.

Work in progress. The GBFS collector, the cluster setup and the trip pipeline are done. The live Cassandra writer, forecasting and the board itself are not built yet.

You only need Docker with Compose.

|Path|What's in it|
|-|-|
|`collector/`|GBFS feed collector|
|`cassandra/`|Keyspace and table definitions|
|`cluster/`|Cassandra and Ray nodes, for one device or several laptops|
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

Download the 2026 archive from [BIXI open data](https://bixi.com/en/open-data/) and put the zip, unmodified, in `data/raw/trip_history/`.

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

It finishes by printing a report, and fails if any input row is unaccounted for. It's safe to run again.

|Setting (pass with `-e`)|Default|Purpose|
|-|-|-|
|`PIPELINE_TRIP_WRITE_YEARS`|`2026`|Years that write individual trip rows. Leave empty to write none|
|`PIPELINE_MAX_CHUNKS_PER_FILE`|None|Process only part of each file. Samples never change hourly counts or demand|
|`PIPELINE_CHUNK_BYTES`|`67108864`|Size of each piece of a CSV|
|`PIPELINE_PARTITIONS`|`16`|Number of reduce tasks|

The pipeline's tests need the cluster's worker image to be built first: `docker build --target test pipeline`. Its Ruff config is in `pipeline/pyproject.toml`.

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
