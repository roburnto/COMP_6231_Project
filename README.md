# Keeping BIXI Moving

COMP 6231 project, Team 7. This repository currently records raw BIXI data and builds the project proposal. Everything runs in Docker, so the only requirement is Docker with Compose.

## Record the Live GBFS Feeds

Run from the repository root:

```bash
docker compose up -d --build gbfs-feed-collector
docker compose logs -f gbfs-feed-collector
docker compose stop gbfs-feed-collector
```

The collector restarts with Docker and records only while Docker is running. Snapshots are saved in `data/raw/gbfs/`. See [data/README.md](data/README.md) for the file format.

## Share the Recordings

Recordings are stored in a private Backblaze B2 bucket, so the team can reach them without the recording PC. Only finished hourly files are uploaded, and nothing is ever deleted.

Only one machine should run the collector at a time, so the same data is never recorded twice. The first time the collector starts on a machine, it pulls any archive files that machine is missing. Local files are never replaced, and a restart does not store unchanged feeds again.

### Set Up the Bucket (Once)

1. Create a free Backblaze account. Confirm that no payment card is required, because this project must stay free.
2. Create a private bucket.
3. Create two application keys limited to that bucket: one with read and write access, and one read-only for teammates.
4. Copy `.env.example` to `.env` and fill it in with the read and write key. Never commit `.env` or share keys in chat.

### Start the Uploader

```bash
docker compose up -d gbfs-archive-uploader
docker compose logs -f gbfs-archive-uploader
```

### Download the Recordings

Create a `.env` from `.env.example` using the read-only key, then run the command below. The free tier allows about 1 GB of downloads per day, so fetch only what you need and avoid downloading on the same day as teammates. This example fetches 10 to 16 November 2026, which is about 1 GB:

```bash
docker compose run --rm -e GBFS_DOWNLOAD_INCLUDE="*/date=2026-11-1[0-6]/**" gbfs-archive-downloader
```

## Add the Trip History

Download the 2026 archive from the [BIXI open data page](https://bixi.com/en/open-data/) and place the zip, unmodified, in `data/raw/trip_history/`.

## Run the Cluster

Each node is one Cassandra container and one Ray worker. Your code reads only `CASSANDRA_CONTACT_POINTS`, `RAY_ADDRESS` and `TRIP_DATA_DIR`, so it works unchanged on one device or on laptops.

### On One Device

Four nodes can use up to about 18 GB of memory, and used about 9 GB when idle. The first start takes a few minutes, because each node waits for the previous one.

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env up -d --build
docker exec comp6231-bixi-cassandra-1 nodetool status
docker exec comp6231-bixi-ray-head ray status --address 127.0.0.1:6379
```

To simulate a failure and recovery, or add the fifth node:

```bash
docker stop comp6231-bixi-cassandra-4
docker start comp6231-bixi-cassandra-4
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env --profile scale up -d cassandra-5 ray-worker-5
```

With less memory, start three nodes, the minimum for replication factor 3:

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env up -d cassandra-1 cassandra-2 cassandra-3 cassandra-init ray-head ray-worker-1 ray-worker-2 ray-worker-3
```

To stop the cluster, run the command below. Add `-v` to also delete its data.

```bash
docker compose -f cluster/docker-compose.local.yml --env-file cluster/local.env --profile scale down
```

### On Laptops

This setup has only been validated as a configuration, and has not yet been run across real laptops.

On each VM, copy `cluster/lan.env.example` to `cluster/lan.env`, set that VM's `NODE_NUMBER` and `NODE_IP`, and copy the trip CSVs to `data/raw/trip_history/`. Allow all traffic between VMs on the router's subnet, because Cassandra and Ray both use several ports.

Start the first VM with the Ray head, then start the other VMs one at a time:

```bash
docker compose -f cluster/docker-compose.lan.yml --env-file cluster/lan.env --profile head up -d --build
docker compose -f cluster/docker-compose.lan.yml --env-file cluster/lan.env up -d --build
```

Once three nodes show `UN`, apply the schema from any one VM:

```bash
docker compose -f cluster/docker-compose.lan.yml --env-file cluster/lan.env --profile init up cassandra-init
```

## Test the Collector

The tests run while the image builds, so a failing test fails this command:

```bash
docker build -f collector/Dockerfile --target test .
```

## Format and Lint the Collector

Ruff runs from its own container, and its settings are in `collector/pyproject.toml`. Docstrings follow the Google style. Format the code, then lint it:

```bash
docker run --rm -v "${PWD}/collector:/io" ghcr.io/astral-sh/ruff:0.17.2 format
docker run --rm -v "${PWD}/collector:/io" ghcr.io/astral-sh/ruff:0.17.2 check
```

## Build the Proposal

The proposal has its own Compose file and does not depend on the collector:

```bash
docker compose -f proposal/docker-compose.yml run --rm --name comp6231-bixi-proposal-latex-builder proposal-latex-builder
```

The PDF is written to `proposal/build/proposal.pdf`.
