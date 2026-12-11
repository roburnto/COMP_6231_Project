# Keeping BIXI Moving

A fault-tolerant distributed system that warns BIXI Montréal's rebalancing crews which stations are about to run out of bikes or docks. Live station status streams into a replicated Cassandra cluster. Ray trains a shared demand model across the nodes, and a dispatch board ranks the stations at risk, staying up while nodes fail. Everything runs in Docker, on one machine or across VMs on several devices. Built for COMP 6231 (Distributed Systems), Fall 2026, Team 7.

```mermaid
flowchart LR
  feed[BIXI GBFS feed<br/>every 10 s] --> collector[Collector<br/>and live writer]
  trips[Trip history<br/>23.7 M trips, 4.7 GB] --> pipeline[Ray pipeline<br/>map and reduce]
  collector -->|QUORUM writes| cassandra[(Cassandra<br/>N nodes, RF 3)]
  pipeline --> cassandra
  cassandra --> training[Ray LightGBM<br/>distributed training]
  training -->|forecasts| cassandra
  cassandra -->|QUORUM, falls back to ONE| board[Dispatch board]
  cassandra <-->|leases, plans, tenders| agents[Agent containers<br/>leases and contract net]
  agents -.->|plan reviews, trade picks, anomalies| llm[Hosted model through OpenRouter<br/>or an optional local model]
```

## Distributed Features

|Feature|How it is built|How to see it|
|-|-|-|
|Sharding|Cassandra's consistent-hashing ring places each station-day partition on 3 of the nodes|`nodetool getendpoints` gives different replica sets for different keys|
|Replication with quorum|Replication factor 3, with writes and reads at `QUORUM` (2 of 3)|`TRACING ON` shows a `QUORUM` read contacting 2 replicas|
|Fault tolerance|The board falls back from `QUORUM` to `ONE` with a stale marker, and Ray retries a lost training worker from a checkpoint|Stop Cassandra nodes or a Ray worker while the board and training run|
|Horizontal scaling|Every node runs the same stack, so a node joins or leaves with one command and Cassandra streams its share of the data. In the demo all five start in the ring and node 5 leaves live|`nodetool status` shows token ownership before and after|
|Lease failover|Agents claim zones, and nodes claim single-holder roles such as the collector, with Cassandra lightweight transactions, which use Paxos|Kill an agent or the collector holding its role, and another node takes over|

## Measured Results

All of these were measured on the one-device cluster (four Cassandra and four Ray nodes in Docker on one machine), not yet across devices.

|Experiment|Result|
|-|-|
|Trip pipeline|23,753,414 rows reconciled into loaded, skipped and unmatched counts in 197 s, writing 8,256,838 station-pair flow rows. A rerun gave an identical report|
|Live writer replay|One recorded hour written at about 1,590 writes per second with no failures. Replaying it again left row counts unchanged|
|Consistency levels|`QUORUM` write p50 17 ms and read p50 22 ms|
|Demand model (August 2026)|LightGBM MAE 1.466 against 1.550 for the weekday-and-hour average on departures, and 1.439 against 1.534 on arrivals|
|Worker killed in training|Ray retried the lost worker, and accuracy was identical|
|Two of four nodes down|1,117 of 2,227 `QUORUM` reads failed, and the board switched to `ONE` with a stale marker. It returned to `QUORUM` once the nodes came back|
|Agent container killed|Of three agents holding nine zones, the other two claimed the killed agent's three zones 29.8 s after its last renewal, within the 30 s lease. With two Cassandra nodes down, the agents planned at `ONE` with a stale marker|
|Collector failover|After `docker kill` of the collector holding the role, node 3 took over 29 s later, 30.9 s after the last renewal, and resumed right after the last stored snapshot|
|Fifth node join|A fifth node started with the same command joined in about 108 s, streaming its share of about 120 MiB in 19 s. Ownership per node fell from about 75% to 60%, and the agents spread the zones over five nodes|
|Contract net|In about 2.5 minutes, three agents posted 283 calls, made 187 bids and awarded 105 calls. A query partway through found about two plan rows per award, one in the poster's zone and one in the winner's|

## Components

You only need Docker with Compose.

|Path|What's in it|Status|
|-|-|-|
|`collector/`|GBFS feed collector, live Cassandra writer, replay and consistency benchmark|Built|
|`cassandra/`|Keyspace and table definitions|Built|
|`common/`|Shared Cassandra connection, request logging, settings parsing, leases, the role runner and the node registry|Built|
|`cluster/`|The one node definition, with overlays for one device or one node per VM, and a capture command for experiments|One device built, several devices not tested|
|`pipeline/`|Ray jobs that clean the trip CSVs and load Cassandra|Built|
|`forecasting/`|Distributed LightGBM training on Ray|Built|
|`dispatch-board/`|Page that ranks stations about to run out of bikes or docks, and the Cluster View of the ring, replicas and node roles|Built|
|`dispatch-agents/`|Agent containers that lease zones, plan truck moves, trade moves between zones and investigate anomalies with a local or hosted model|Built|
|`results/`|JSON reports from every run|Built|
|`data/`|Raw data, not tracked by git ([format](data/README.md))|Not tracked|
|`proposal/`|Project proposal (LaTeX)|Built|
|`progress/`|Progress report (LaTeX) with UML diagrams in PlantUML|Built|
|`report/design-decisions/`|[Design decisions](report/design-decisions/design-decisions.tex) (LaTeX): why each AI and distributed-systems choice was made, its evidence and its limits. Build with `docker compose -f report/design-decisions/docker-compose.yml run --rm design-decisions-latex-builder`|Built|

## Collecting GBFS data

On the cluster, every node runs a collector and the role holder records, as described under [Cluster](#cluster). Without a cluster, run the standalone collector from the repo root:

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

Every machine runs the same node, defined once in `cluster/node.yml`, so scaling out means starting one more copy with a new `NODE_NUMBER`. Each node runs these roles:

|Role|On each node|
|-|-|
|Cassandra node|Always. Together the nodes form one ring with replication factor 3|
|Ray worker|Always. Together the workers form one Ray cluster|
|GBFS collector|Always, but only the node holding the `role:collector` lease polls. The others wait on standby and take over if it stops|
|Dispatch board|Always, so any node's address serves the board|
|Dispatch agent|Always. The agents share the zones and the anomaly suspects through leases|
|Ray head and schema|Only with the `seed` profile, on the first node, like Cassandra's seeds. The Ray head has no failover|
|Local model|Only with the `model` profile, on a node with about 4 GB to spare|
|Archive uploader|Only with the `archive` profile. It uploads only the files this node recorded|

Each role announces itself in `node_registry` with a TTL, so a query shows which nodes are live and what runs on them. Single-holder roles are claimed in `agent_leases` with lightweight transactions, the same way zones are. Application code only reads `CASSANDRA_CONTACT_POINTS`, `RAY_ADDRESS` and `TRIP_DATA_DIR`, so the same code runs on one device or across devices.

### One device

Each node is its own Compose project, and all of them share one Docker network that stands in for the LAN. Four nodes use about 14 GB of memory when idle. `cluster/one-device.sh` creates the network, starts node 1 with the seed profile and the others one at a time, then applies the schema once three nodes are up. Starting four nodes took about 4 minutes. `down` stops every node and removes the network, and keeps the volumes:

```bash
cluster/one-device.sh up
cluster/one-device.sh down
docker exec comp6231-bixi-cassandra-1 cqlsh -e "SELECT node_id, roles FROM bixi.node_registry"
```

Give `up` a count to start a different number of nodes, such as `cluster/one-device.sh up 3`. The commands below run one node at a time:

```bash
NODE="docker compose -f cluster/node.yml -f cluster/one-device.yml --env-file cluster/local.env"
```

Node N's board is at `http://127.0.0.1:<8080 + N>`, so node 1 is on 8081. A node started by hand without `BOARD_HOST_PORT` gets a free port, shown by `docker port comp6231-bixi-dispatch-board-N`. The Ray Dashboard is at <http://127.0.0.1:8265>. Across devices, use any VM's address instead.

Add the fifth node with the same command. It streams its share of the data, which took about 2 minutes on one device:

```bash
NODE_NUMBER=5 $NODE up -d --wait
```

To take a node out for good, decommission it first so its data moves to the others, then stop it:

```bash
docker exec comp6231-bixi-cassandra-5 nodetool decommission
NODE_NUMBER=5 $NODE down
docker volume rm comp6231-bixi-cluster_cassandra-5-data
```

Delete the volume too if the node will join again, since Cassandra refuses to rejoin a decommissioned node that still has its old data.

Stop and restart one container to simulate a failure. For example, `docker kill comp6231-bixi-gbfs-feed-collector-1` on the node holding the collector role makes another node take over within one lease TTL:

```bash
docker kill comp6231-bixi-cassandra-4
docker start comp6231-bixi-cassandra-4
```

Stopping a node's project keeps its data. Add `-v` only to delete it.

### Capturing an experiment

`cluster/capture.sh` records the Cassandra nodes on this machine every few seconds, with event markers, for the fault-tolerance and scaling figures. It runs on the host and only calls `docker`:

```bash
cluster/capture.sh start fault 5
cluster/capture.sh mark "cassandra-4 stopped"
docker stop comp6231-bixi-cassandra-4
cluster/capture.sh mark "cassandra-4 restarted"
docker start comp6231-bixi-cassandra-4
cluster/capture.sh stop
```

Each capture is a folder `results/task-4/capture-<name>-<UTC time>/` holding:

|File|Content|
|-|-|
|`capture.json`|Name, deployment, host, interval, start and end times, and sample and marker counts|
|`markers.jsonl`|One line per `mark`, with its time and event|
|`comp6231-bixi-cassandra-N-status.log`, `-proxyhistograms.log`, `-netstats.log`|`nodetool` output per local node, each sample headed `### sample <UTC time>`. A stopped node's status log says `(container not running)`|
|`docker-stats.jsonl`|One `docker stats` line per project container per sample|

A sample takes about 5 s with four nodes on one device, since each `nodetool` call starts a JVM, and about 8 s while nodes restart. Two minutes take about 300 KB. A node that starts during the capture, such as a joining fifth node, is picked up on the next sample. For a join, `netstats` shows `Mode: JOINING` and the files streamed, and the status log shows `UJ` and then every node's new ownership.

Across devices, run the capture on every VM, because `proxyhistograms`, `netstats` and `docker stats` cover only the local node, and add markers from the VM where you stop nodes. Line the files up by their UTC times, which depend on each VM's clock, so keep the VMs' clocks synchronised.

### Several devices

A node is the same stack whatever it runs on: Docker Desktop on the PC, a laptop, a VM or a homelab guest. Each node is `cluster/node.yml`, one network overlay and its own env file, and only the env file differs: `NODE_NUMBER`, `NODE_IP`, node 1's address and the memory sizes. Any node joins or leaves the same way.

|Overlay|Use|
|-|-|
|`cluster/tailnet.yml`|Nodes on different networks, such as a laptop at school and the PC at home. Each node joins the tailnet through its own Tailscale sidecar, so it has its own address on any machine, and two nodes on one machine are two tailnet devices. Used for the demo|
|`cluster/published.yml`|Nodes on one LAN, on any machine. Publishes the node's ports on its LAN address, so it works in Docker Desktop. Set `PUBLISH_ADDRESS` to give a second node on a machine its own second address|
|`cluster/lan.yml`|Nodes on one LAN with host networking, such as a VM|

Ray's ports are pinned in `cluster/node.yml`: the worker uses 6380, 8076, 8090, 52365–52367 and 10002–10029 (10030–10031 are left for LightGBM's training workers, `FORECAST_LISTEN_PORT`), the head 6381, 8077, 8091, 52368–52370 and 10032–10061, and a job's driver 6382, 8078, 8092, 52371–52373 and 10062–10091, so run one job at a time per node.

The demo happens at school, with replication factor 3, so one node can stop while `QUORUM` holds. All five nodes start in the ring, and node 5 leaves live for the scaling step:

|Node|Runs on|When|
|-|-|-|
|1|Docker Desktop on the PC at home, seed and Ray head|In the ring throughout|
|2|Docker Desktop on the PC at home, beside node 1|In the ring throughout|
|3|The homelab's the Proxmox VM on Proxmox at home (roburnto/homelab#54)|In the ring throughout|
|4|The laptop, at school|In the ring throughout|
|5|Docker Desktop on the PC at home, beside nodes 1 and 2|From the start, then leaves live for the scaling step|

Traffic between the laptop and home goes over the tailnet, directly or through a Tailscale relay if the school network blocks direct connections, so expect higher latency than on one LAN. Load the trip data and train the forecasts before the demo, at home. Three of the five nodes share the PC, so stopping one node is safe, but the PC or its internet link going down can take two or three replicas of a key and `QUORUM` with it. A node needs about 3.5 GB with the small sizes in `cluster/lan.env.example`. Copy the trip CSVs to `data/raw/trip_history/` on every machine that runs a Ray worker.

To start a node on the tailnet:

1. Put the node's tag:comp6231 auth key in `cluster/tailscale-<n>.env` as `TS_AUTHKEY`, or in `.env` when the machine runs one node. Keys are single-use and needed only for the first join. Make the node's env file from `cluster/lan.env.example`, with `NODE_IP=pending`, and set `CASSANDRA_SEEDS`, `CASSANDRA_CONTACT_POINTS` and `RAY_ADDRESS` to node 1's tailnet address.
2. Join the tailnet, and read the node's address. It keeps the same address while its state volume exists:

   ```bash
   docker compose -f cluster/node.yml -f cluster/tailnet.yml --env-file <node env file> up -d node-tailscale
   docker exec comp6231-bixi-tailscale-<n> tailscale ip -4
   ```

3. Set `NODE_IP` to that address, then start node 1 with the seed profile, and each other node once the previous one shows `UN` in `nodetool status`:

   ```bash
   docker compose -f cluster/node.yml -f cluster/tailnet.yml --env-file <node env file> --profile seed up -d --build
   docker compose -f cluster/node.yml -f cluster/tailnet.yml --env-file <node env file> up -d --build
   ```

Nodes talk directly when Tailscale can reach them, and otherwise through a Tailscale relay, which is too slow for loading data. Docker Desktop's NAT hides the port Tailscale picks, so each sidecar uses a fixed UDP port, 41640 + N, published on its machine, and nodes on one machine share the `comp6231-bixi-machine` network. On the home network, set `TS_ENDPOINT` to the machine's LAN address and that port, such as `192.168.1.11:41641` for node 1 on the PC, and on the PC allow the ports with the firewall script below. Check with `docker exec comp6231-bixi-tailscale-<n> tailscale ping <other node>`, which should end with `via <address>` and not `via DERP`. Load and train at home: from another network, such as the laptop at school, that node may only reach the others through a relay, which still carries the board, the agents and the live writes, because every key keeps at least two of its three replicas at home.

Cassandra drops a write when its coordinator's timestamp says it is older than the 2 s write timeout, so nodes whose clocks disagree by seconds lose writes. Docker Desktop copies its host's clock into its VM, so a container cannot correct a slow Windows or Mac clock: keep each machine's own clock synced. The project's Cassandra image also sets `internode_timeout: false`, so replicas time a write from when it arrives and clock skew alone no longer drops writes. On a Linux host with no clock sync of its own, the `clock` profile adds `time-sync`, chrony with only the right to set the clock; check it with `docker exec comp6231-bixi-time-sync-<n> clock-healthy`.

Node N's sidecar joins as `comp6231-node-N`, so from any device on the tailnet its board is at `http://comp6231-node-N.example-tailnet.ts.net:8080` (`/demo` for the demo console, `/cluster` for the ring), and node 1's Ray Dashboard at `http://comp6231-node-1.example-tailnet.ts.net:8265`. Use the MagicDNS name when sharing an address, and the tailnet IP only if the name does not resolve. Cassandra and Ray settings (`NODE_IP`, `CASSANDRA_SEEDS`, `RAY_ADDRESS`) keep the IP, since each service binds to it.

To add a node live, start it the same way and follow its join with `nodetool status` (`UJ`, then `UN`) and `nodetool netstats`. It streams its share of the data, so rehearse and time it. To remove a node, run `nodetool decommission` in its Cassandra container, stop it with `docker compose ... down`, and delete its Cassandra volume, because Cassandra refuses to rejoin a decommissioned node that keeps its old data.

On one LAN, use `published.yml` or `lan.yml` in place of `tailnet.yml`, with `NODE_IP` set to the LAN address and no sidecar step. On the PC, allow the ports from the other nodes in an elevated PowerShell, from the repository folder. Windows blocks unsigned scripts by default, so run it through `-ExecutionPolicy Bypass`, which applies to this one run only:

```powershell
powershell -ExecutionPolicy Bypass -File .\cluster\desktop-firewall.ps1 -RemoteAddress 192.168.1.13
```

The commands in the rest of this README use `$NODE` for one device. Across devices, use `docker compose -f cluster/node.yml -f cluster/tailnet.yml --env-file <node env file>` instead.

## Loading the trip data

With the cluster running, this cleans both CSVs across the Ray workers and loads Cassandra. It needs the trip CSVs in `data/raw/trip_history/` and at least one recorded `station_information` snapshot. Add `--build` after changing the pipeline.

```bash
NODE_NUMBER=1 $NODE --profile jobs run --rm trip-data-pipeline
```

It finishes by printing a report, and fails if any input row is unaccounted for. A complete Task 1 run must report 23,753,414 input rows across 2025 and 2026. The report distinguishes trip-event writes from input trips: each matched trip can write a departure and an arrival. Only 2026 writes trip events; both years contribute hourly counts. Average demand ends before August 2026 to preserve Task 3's evaluation month.

Reruns with the same CSVs, station reference and settings overwrite the same keys and aggregate values. For repeatability checks, use a fixed copy of the recorded GBFS directory: the pipeline selects its newest readable station snapshot, so new recordings can change station matching between runs.

Trip and aggregate inserts use batches of at most 32 rows sharing the same partition key. Transient timeouts on these idempotent writes retry through another coordinator, up to three times, at the original `QUORUM` consistency. Persistent failures still fail the task. The driver logs completed chunks as the load progresses.

|Setting (pass with `-e`)|Default|Purpose|
|-|-|-|
|`PIPELINE_TRIP_WRITE_YEARS`|Empty in `cluster/node.yml`, `2026` outside it|Years that write individual trip rows, which only the replay scorer reads. On the cluster it is empty, so loads write only the hourly summaries; set it to `2026` before a load to bring the trip rows back for the replay|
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
NODE_NUMBER=1 $NODE --profile jobs run --rm demand-forecasting
```

Each run writes a report to `results/task-3/training-<time>.json`. Pass settings with `-e`, for example `-e FORECAST_WINDOW_START=2026-11-18T07:00` to forecast a chosen morning.

|Setting|Default|Purpose|
|-|-|-|
|`FORECAST_WINDOW_START`|Now|First forecast hour, as Montréal local time|
|`FORECAST_WINDOW_HOURS`|`24`|Hours forecast for each station|
|`FORECAST_RANGES`|Empty|Montréal local ranges to forecast instead of the window, as `start/end` separated by commas, for example `2026-08-18T06:00/2026-08-18T10:00,2026-07-02T19:00/2026-07-02T23:59`. Every hour that starts before a range's end and ends after its start is forecast, each once. The evaluation passes its replayed windows here|
|`FORECAST_WRITE_BATCH_ROWS`, `FORECAST_WRITE_CONCURRENCY`, `FORECAST_WRITE_RETRIES`|`2000`, `16`, `5`|Forecast rows sent before waiting for them, writes in flight, and times the rows of a batch that timed out are sent again, after 2 s, then 4 s and so on|
|`FORECAST_TRAIN_WORKERS`|`4`|Ray workers that train the model|
|`FORECAST_TEST_START`, `FORECAST_TEST_END`|`2026-08-01`, `2026-09-01`|Held-out month for accuracy|
|`FORECAST_MAX_FAILURES`|`3`|Worker failures tolerated before training gives up|
|`FORECAST_LISTEN_PORT`, `FORECAST_LISTEN_PORTS`|`10030`, `2`|Ports LightGBM's workers talk on. A restarted worker group moves to the next port, since the failed group's port can stay bound for a while|
|`FORECAST_WORKER_MEMORY_BYTES`|`0`|Memory each training worker reserves from Ray. A node whose Ray worker has less, such as a 1 GB node, gets no training worker|

On the tailnet, `cluster/tailnet.yml` sets `FORECAST_TRAIN_WORKERS=3` and `FORECAST_WORKER_MEMORY_BYTES=1000000000` when the container is created, so training, including the demo console's Train button, stays off node 3's 1 GB Ray worker. Recreate the container after changing them.

## Writing station status to Cassandra

On a cluster node, the collector that holds the collector role also writes every `station_status` snapshot to `station_status_history` and `station_status_latest` at `QUORUM`, so BIXI is polled once for the whole cluster. Cassandra writes run on their own thread and never delay or block the raw files. If the role holder stops, another node takes over within one lease TTL and resumes after the last snapshot it can see in its archive. Across devices each node only sees its own archive, so one unchanged snapshot per feed may be stored twice at a handover.

Each node names its files `hour=HH.node=node-N.jsonl.gz`, so an hour recorded partly on two nodes keeps both parts, and the readers merge them in fetch order. A collector started without `NODE_ID`, like the standalone one in `docker-compose.yml`, keeps the plain `hour=HH.jsonl.gz` name and always polls. Run the standalone collector only when no cluster is running, so there is still one collector.

Replay recorded snapshots into Cassandra. Times are UTC, and `REPLAY_SPEED=60` plays an hour in a minute (`0`, the default, is as fast as possible). Replaying the same snapshots again rewrites the same rows, and an older snapshot never overwrites a newer latest state.

```bash
NODE_NUMBER=1 $NODE --profile tools run --rm -e REPLAY_START=2026-11-10T12:00 -e REPLAY_END=2026-11-10T13:00 -e REPLAY_SPEED=60 gbfs-snapshot-replay
```

Measure write and read throughput and latency at `ONE`, `QUORUM` and `ALL`. It writes synthetic rows for stations named `benchmark-0` to `benchmark-63`, which no real station uses.

```bash
NODE_NUMBER=1 $NODE --profile tools run --rm cassandra-consistency-benchmark
```

Results go to `results/task-2/`. The live writer appends one summary line per minute to `live-writer.jsonl`, with successes, failures and p50/p99 latency for each table and consistency level, and the request rate. Replay and the benchmark append one line per request to `replay.jsonl` and `consistency-benchmark.jsonl`. These `.jsonl` logs are not tracked by git. Each run also writes a report, `replay-<time>.json` or `consistency-benchmark-<time>.json`, which is tracked. Reports say `one-device` unless `BIXI_DEPLOYMENT=laptops` is set. Benchmark rows expire after a day.

|Setting|Default|Purpose|
|-|-|-|
|`CASSANDRA_WRITE_CONCURRENCY`|`32`|Requests in flight|
|`CASSANDRA_REQUEST_TIMEOUT_SECONDS`|`10`|Client timeout per request|
|`BENCHMARK_REQUESTS`|`2000`|Writes, then reads, per consistency level|
|`BENCHMARK_WARMUP`|`200`|Untimed writes first|

## Dispatch board

With the cluster running, the board ranks in-service stations by how close they are to running out of bikes or docks within the hour. It uses each station's latest state and its forecast for that hour. It reads at `QUORUM`. If any `QUORUM` read fails, it reads again at `ONE` and shows a "possibly stale" banner, and the next refresh tries `QUORUM` again.

Every node serves the board, so any node shows the same page. On one device, node N's page is on host port 8080 + N, and its data at `/api/board`. Forecasts only exist for the hours the last forecasting run covered. To show one of them, set `BOARD_FORECAST_HOUR`; without a forecast, a station is ranked on its current counts alone.

```bash
BOARD_FORECAST_HOUR=2026-11-13T20:00:00Z NODE_NUMBER=1 BOARD_HOST_PORT=8081 $NODE up -d dispatch-board
```

Each read is logged to `results/task-2/dispatch-board-node-N.jsonl`, which is not tracked by git. Each board reads about 2,200 rows per refresh, or about 2 MB per minute, so delete the file between experiments.

|Setting|Default|Purpose|
|-|-|-|
|`BOARD_REFRESH_SECONDS`|`10`|Time between refreshes, the feed's TTL|
|`BOARD_TOP`|`25`|Stations shown|
|`BOARD_READ_CONCURRENCY`|`64`|Reads in flight|
|`CASSANDRA_REQUEST_TIMEOUT_SECONDS`|`5`|Client timeout per read|
|`CLUSTER_REFRESH_SECONDS`|`2`|Time between Cluster View refreshes|

### Cluster View

Cassandra has no dashboard, so every board also serves a Cluster View at `/cluster`, with its data at `/api/cluster`. It needs no `nodetool` or Docker access:

|Panel|What it shows|Source|
|-|-|-|
|Cassandra ring|Each node by its friendly name, `UP` or `DOWN`, tokens and effective ownership, as `nodetool status` gives them. A joining node appears once it has finished streaming, and every node's share drops|The driver's cluster metadata|
|Replicas of a station-day|The nodes holding one `station_status_history` partition, as `nodetool getendpoints` gives them, highlighted in the ring. Also at `/api/cluster/replicas?station_id=…&day=YYYY-MM-DD`|The driver's token map|
|This board's reads|Successes and failures in the last 60 s per consistency level, with error types such as `Unavailable`|The board's own requests|
|Live writer|Writes per second and failures from the collector role's last 60 s window|`writes_per_second` and `write_failures` in `node_registry`|
|Trip pipeline|Chunks done out of the total while a load runs|The `pipeline` entry in `node_registry`, which expires 5 minutes after the last update|
|Nodes and roles|Each node's roles, what it offers in plain words, such as a local model or demo buttons, and when it last announced itself|`node_registry`|

### Agent View

Every board also serves an Agent View at `/agents`, with its data at `/api/agents` and the agents' AI metrics alone at `/api/ai`, refreshed every `CLUSTER_REFRESH_SECONDS`. It reads at `QUORUM`, or at `ONE` with a stale banner, like the board. Each agent has its own colour, so a takeover shows as zones and suspects changing colour:

|Panel|What it shows|Source|
|-|-|-|
|Live agents|Each agent with a live heartbeat|`agent:` leases|
|Single-holder roles|The holder of each role, such as the collector, and when its lease expires|`role:` leases|
|Zones|Each zone's holder, its lease countdown, and its latest plan with moves and bikes, marked when planned at `ONE`|`zone:` leases and `dispatch_plans`|
|Anomaly suspects|Each claimed suspect's holder, whether it is being investigated or done for the day, and its lease|`suspect:` leases|
|Contract net|The newest calls of the last 20 minutes, with their bids, costs and winner|`dispatch_tenders`|

If the tender read fails, only the contract-net panel says so, and the rest still shows.

Every board also serves a demo console at `/demo`, a guided live demo with two views. The talk runs from its own slides, so the console holds only the live demo. A row of feature buttons on top, "0 The agents", "1 Sharding", "2 Horizontal scaling", "3 Replication" and "4 Fault tolerance" (or the keys 0 to 4), picks the view. "0 The agents" shows the map with the agents' truck moves, the top planned moves with their AI reasons, the latest trade between zones, the latest model finding and the zones. The four features share one distributed-system view, with no map: the ring, each node's share with the join or leave progress, the counters (nodes up, `QUORUM` reads that worked and failed, the board's level), this board's reads by level with why they failed (left out when the window is too short for it), and the zones by the agent holding them. Switching between the four features changes the caption, the panels outlined and the buttons in the bar at the bottom, and the reads table shows whenever it fits, so a node can leave or fail while any of them is on screen, with one line under the shares counting a join or leave. In the slide view the screen fits the window, checked at 1920x1080, 1366x768 and 1280x720 with Present on and off: the page never scrolls, and the panel with the moves, the trade and the finding scrolls on its own when it is too long. With the Presenter notes on, what to click and what to watch sit side by side and the shares' heading is left out. On windows 820 px tall or less the title and text get smaller, the reasons column of the reads table is left out, and with the Presenter notes on the caption's claim is left out too. The audience sees this screen, so what to click and what to watch for, the Before you start and Setup steps, and the switch for going below 2 nodes up show only while the Presenter notes switch in the strip is on. It is off on every load. A strip shows how many nodes are up, the Presenter notes and Demo mode switches and the last button's result, and the header shows the live indicator and the board's consistency level. Open it on a node the demo does not stop, such as node 4 on the laptop.

|Feature button|Caption and panels|Buttons in the bar|Source|
|-|-|-|-|
|0 The agents|How many agents hold the zones. The map with the agents' truck moves and, as dashed lines in the agent's colour, each truck route that chains more than one move; the top 3 planned moves, each with its AI reason and, on such a route, its truck and stops (pressing one shows it on the map, rings its route's stops, and drives the truck along the route); the latest trade between zones; the latest model finding, a station or a whole zone (an event nearby or a demand surge); and the zones. Plans written before routing, or on a table without the `truck`, `pickup_stop` and `drop_stop` columns, show as single moves. The map and the moves are outlined|None|`/api/stations`, `dispatch_plans`, `dispatch_tenders`, `station_anomalies` and `zone:` leases|
|1 Sharding|Two station-days' replicas, tagged A and B on the ring. The ring is outlined|Station A, Station B, a day and Show where they're stored|The driver's token map|
|2 Horizontal scaling|Nodes in the ring and each node's share, with a timer under the shares while a node joins or leaves. The ring and shares are outlined|One switch per node that offers leaving, showing In ring or Out of ring and pending while it joins or leaves: press it twice within 5 s to leave, once to join|The driver's token map and node control|
|3 Replication|This board's `QUORUM` reads in the last 60 s, succeeded and failed, and a table of its reads by level (`ONE` and `QUORUM`) with why they failed. The counters and the table are outlined|None|The board's request log|
|4 Fault tolerance|Nodes up, the board's level and stale marker, and lease countdowns on the zones. The ring, counters and zones are outlined|One row per node in the ring: Stop Cassandra, Start Cassandra, Kill agent, Start agent|The driver, the board and `zone:` leases|

The presenter-only steps are Before you start (checks before the talk: every node in the ring, including the one that leaves during the demo, with a Join button for a node still outside it and a Kill agent button for an agent left running outside the ring) and Setup: load trip data, kept last, outside the demo.

Any node with `CONTROL_ALLOW_LEAVE=true` offers Join and Leave. The stop, kill and start buttons list only the nodes in the ring, and only nodes without Join until the ring is known, so a Start never starts a join by mistake. Training is no longer a step. Its results are in `results/task-3/`.

The map page draws the stations and truck moves over [OpenFreeMap](https://openfreemap.org)'s hosted street map, dark or light to match the page, which needs no account or key, so the board needs internet for it. The map library ships in the image. If the street map can't be reached within a few seconds, the stations show on a plain background and the page says so. Map data © OpenStreetMap contributors (ODbL), and the map shows that credit.

Nothing sensitive is shown on any page: no addresses, MagicDNS or tailnet names, URLs, ports, container names or file paths. Each node appears by a friendly name, `NODE_LABEL` from its env file (such as `Node 1 (PC)`), which its board announces as `label` in `node_registry`, or `Node <n>` without one. Messages from the cluster, such as errors and button results, have addresses and container names replaced by node names before they are shown.

Each board announces its `NODE_IP` as `address` in `node_registry`, so the pages can name ring hosts by node. It finds the Ray dashboard on the host in `RAY_ADDRESS`, port `RAY_DASHBOARD_PORT` (8265). The training job writes its state to `node_registry` every `FORECAST_PROGRESS_SECONDS` (2 s), from rounds that rank 0 reports every `FORECAST_PROGRESS_EVERY` rounds (5), and the entry expires 5 minutes after the run ends.

### Demo controls

With the `control` profile, each node also runs `node-control` (port 8095), and the console shows buttons for that node: stop or start Cassandra, kill or start the agent, stop or start the Ray worker, train forecasts and load the trip data. It accepts only that fixed list, on its own node's containers, through the Docker socket. It never offers the collector, the Ray head or any volume.

- There is no token. Anyone who can reach port 8095 can press the buttons, so the tailnet policy is the only guard, and today it lets only Roberto's own devices reach that port. Never publish 8095 on a LAN or public address: `published.yml` publishes it on `127.0.0.1` only, and `lan.yml` sets `CONTROL_BIND_ADDRESS=127.0.0.1`, so on those overlays only the machine itself can use its buttons.
- Buttons stay disabled until Demo mode is switched on, and then act at once, with no confirmation. A refused button explains why when hovered.
- The node that `RAY_ADDRESS` names runs the Ray head and seed, so its Cassandra and Ray worker are never stopped (`CONTROL_PROTECTED=true` forces this, as on one device).
- Stopping Cassandra is refused if it would leave fewer than 2 nodes up, unless "Allow fewer than 2 nodes up" is switched on. On a ring of 4 the demo's second stop leaves 2 up, so it needs no switch.
- Only one action runs at a time on a node, and only one job at a time on a machine.
- Each node finds the others through `control_url` in `node_registry`, from `NODE_IP` or `CONTROL_PUBLIC_URL`. The tailnet policy lets Roberto's devices reach port 8095, while the other nodes cannot.
- A node started with `CONTROL_ALLOW_LEAVE=true` (node 5, on the PC, for the scaling step) also offers joining and leaving, as one switch on the Horizontal scaling step (In ring or Out of ring; the console sends the node name the service checks, so leaving takes a second press within 5 s, and joining one press), and as a Join button in the setup rows. Join starts Cassandra, which bootstraps and streams its share, then the node's agent. Leave runs `nodetool decommission`, empties Cassandra's state once its data has streamed away, stops the container, then stops the agent, so the agents shown always match the nodes in the ring. Leave is refused unless every node is up, the node's Cassandra is running and 3 would remain. Never on the Ray head's node.
- Stop Cassandra and Leave are refused while any node is joining, leaving or moving (`nodetool status` shows `J`, `L` or `M`), because a stop during streaming can fail the join or leave. The force switch doesn't lift this.
- Every request, done or refused, is appended to `results/demo/console-<n>.jsonl`, which also marks the events for the report's figures.
- The job buttons start existing containers, so create them once on the machine that runs them, with the same files and env file as the node: `docker compose -f cluster/node.yml -f cluster/tailnet.yml --env-file <node env> --profile jobs create trip-data-pipeline demand-forecasting`. A finished job's container is started again for the next run.

To start a node with its controls, add `--profile control` to its `up` command. `cluster/one-device.sh up` does this, with node 1's control on host port 8181, node 2's on 8182, and so on.

## Dispatch agents

Each agent container claims a share of the nine zones (groups of arrondissements) in `agent_leases`. It uses lightweight transactions: `IF NOT EXISTS` to claim, and `IF holder = ?` to renew or release, each with a TTL. There is no coordinator. Each cycle an agent:

- renews its zones
- gives up any beyond its fair share when more agents are alive
- claims free zones up to that share

A killed agent stops renewing, so its leases expire after one TTL and the others claim its zones.

For each zone it holds, the agent reads every station's latest state and forecast at `QUORUM`, or at `ONE` with a stale marker. It then plans truck moves as a min-cost flow:

- bikes go from stations above half full to stations below it, shortest distance first
- every move must help a station projected to have fewer than `AGENT_RISK_THRESHOLD` bikes or docks
- each move is at most one truckload, and each zone has `AGENT_TRUCKS_PER_ZONE` trucks, each with `AGENT_MOVES_PER_TRUCK` moves per cycle

Moves are written to `dispatch_plans` at the level the state was read at.

#### Truck routes

A shared router, used the same way by the live agents and every replay policy, gives a zone's moves to its trucks. With `AGENT_MOVES_PER_TRUCK=1`, each move is one trip with one pickup and one drop, on the free truck nearest its origin. With more, 3 by default, the router may chain stops, for example loading at two stations and unloading at two others, but only when that serves stations sooner: each move, in priority order, goes into the truck and positions that add the least to the total time until every drop is done, as long as the truck never holds more than its capacity and the route ends within `AGENT_ROUTE_MAX_MINUTES`. A free truck reaches a station sooner than a detour on a busy one, so stops are chained only when every truck already has work, or a pickup lies on the way. Timing uses `AGENT_HANDLING_MINUTES` per move, split between its two stops, and `AGENT_TRUCK_SPEED_KMH` over straight lines, as in the replay. Each stored move gets its `truck` and the positions of its two stops in that truck's route (`pickup_stop`, `drop_stop`), so a map can draw a route as connected stops. On a keyspace created before these columns, run `cassandra-init` again, which adds them with `ALTER TABLE ... ADD IF NOT EXISTS`.

The live agents do not track where their trucks are, so every truck starts each cycle free and with no known position, and a move the router leaves out (no truck has room for it) is not stored. Shortages and spares offered to contract net are still worked out from all of the solver's moves, so a station whose move was left out is not called for in that cycle.

#### Zone anomalies

With `AGENT_ZONE_ALERTS=true`, the default, each zone checks every cycle for two kinds of anomaly, beside the broken stations the anomaly agent investigates:

- **Known event:** an event from the built-in list (`dispatch-agents/src/bixi_dispatch_agents/events/montreal-2026.json`: fireworks at La Ronde, the Grand Prix, the Jazz Festival, Fete nationale and Canada Day), from an hour before it starts to an hour after it ends, within its radius of one of the zone's stations.
- **Demand surge:** at least `AGENT_SURGE_STATIONS` of the zone's stations are at least `AGENT_SURGE_BIKES` bikes off what the forecast expected since a snapshot taken `AGENT_SURGE_MINUTES` earlier, the same window live and in the replay whatever the cycle. A snapshot more than two windows old, such as after a zone changes hands, is replaced without comparing. In the replay, stations a truck move touched within the last `AGENT_ROUTE_MAX_MINUTES` plus one window are left out, so the zone's own trucks never look like demand. Live, no truck carries the moves out, so none is left out, and BIXI's own trucks can still look like a surge.

On an ordinary cycle nothing is asked and the solver plans alone. On an anomaly, the hosted model chooses how early the zone acts, normal, early or very early (the risk threshold times 1, 2 or 3), at most once an hour per zone whatever the anomaly, on a background job: until it answers, or when it declines or fails, the usual threshold stands, and trucks never wait. The solver then plans and the router routes with that threshold. Each answer is written to `station_anomalies` with `station_id` `zone:<zone>`, the kind (`event` or `surge`), the reason and the model, or `llm` false when the rules decided.

Why the model decides this and not a fixed rule: the solver and the greedy rules act on the forecast, which comes from ordinary days, so on a fireworks night or a holiday they see crowds only once stations are already emptying or filling. A fixed rule such as "always act earlier near events" would spend trucks on events that draw few riders. The model reads what is happening (which event, how far, how many stations are already off the forecast, and how many would be at risk at each level) and weighs acting early against wasting trucks, case by case, while the solver still plans every move and the rules take over whenever the model is slow or unsure. The evaluation's `agents-ai-orchestrated` policy measures whether this pays off on event days.

#### Truck loans between zones

With `AGENT_TRUCK_LOANS=model` (the default) or `rules`, a zone whose trucks cannot serve every station at risk may borrow a truck from another zone for the rest of the hour. After planning a zone read at `QUORUM`, its holder writes the zone's need to `zone_needs`: trucks, stations at risk and stations its own moves left short. A zone with stations left short asks once an hour, unless 10 minutes or less are left in the hour (one planning cycle in the replay), on the same background queue as the model's other jobs. The possible lenders are zones that are not borrowing, whose own trucks serve all their stations at risk or leave at least `AGENT_LOAN_MIN_GAP` (3) fewer stations short than the borrower's, since at rush hour every zone has some left short, that keep at least one truck, and whose centre is within 20 km. With `model`, the hosted model picks one of them, or none, with a one-line reason. It sees the borrower's need, any event or surge in its zone, and each lender's trucks, stations at risk and distance. With `rules`, or when the model gives no answer, the lender with fewest stations left short wins, then the nearest, then the one with fewest stations at risk. Zones whose centres are more than 20 km apart never lend to each other. The loan is a lightweight transaction (`INSERT ... IF NOT EXISTS`) on the lender's next free slot in `truck_loans` for that hour, so two borrowers can never take one truck. It expires with the hour. From the agents' next plan after the claim, the lender plans with one truck fewer and the borrower with one more: in the replay that is the next cycle, and live, where the claim runs on the background queue, it can come within the same cycle for a zone planned later or a cycle or more later when the model takes a while. In the replay, a loan claimed in the last cycle of a window that ends mid-hour is counted but never used; the default evaluation windows end on the hour or at 23:59. The same class runs in the replay, in memory, as `agents-loans` (rules) and `agents-ai-loans` (model), so the model's choice is compared with the rules' loans and not only with more trucks. On a keyspace created before these tables, run `cassandra-init` again.

#### Offers between zones

Contract net has two sides, and with `AGENT_BID_ADVICE=model` (the default) both ask the model. Without it, a zone bids every bike a spare station holds above half full after the hour's forecast, from its nearest one. With it, when a zone has spare stations within `AGENT_MAX_MOVE_M` of another zone's open call, its holder asks the hosted model, on the background queue, how much of each of those stations to offer, nearest first and at most 8: all, part or none. The model sees the zone's stations at risk and those its own moves left short, its truck trips left, and for each spare station its bikes, free docks, expected change this hour and any known event from the built-in list (see Zone anomalies) starting within two hours, or under way, within its radius. It answers one offer per station, bounded by that station's spare, with a one-line reason for a dispatcher. Surges are not given to it, only each station's expected change this hour. A zone is asked at most once per `AGENT_BID_ADVICE_MINUTES`, so a busy zone cannot spend the cost cap. Its answer holds until then, never offers more than a station's spare of the moment, and a spare station it does not cover gets the rule. Until it answers, or when it declines or fails, the hold-back rule offers `100 - AGENT_BID_HOLD_BACK_PERCENT` percent of each spare, rounded down; `rules` uses that rule alone, and `off` offers every spare bike as before. Bidding never waits. Each bid stores its reason and who set its offer (`bid_reason`, `bid_model`, the model's label or `rules`) in `dispatch_tenders`, and when the model set it, the poster's model reads that reason when it picks the winner. The run report counts bids by who limited them (`bids_by_model`, `bids_by_rules`). In the replay the same class runs as `agents-holdback` (the rule), `agents-ai-trades-holdback` (the rule, with the model picking winners) and `agents-ai-bids` (the model on both sides). The replay's cost cap is shared by the whole run, so once it is spent `agents-ai-bids` falls back to the rule; check `bids_by_model` against `bids_by_rules` in the report's `bid_advice` before reading its comparison with `agents-ai-trades-holdback`. On a keyspace created before these columns, run `cassandra-init` again.

The model's context for its other dispatch decisions also now carries the counts they are judged on: every plan review, trade pick, zone anomaly and loan question states that fewer empty minutes, full minutes and failed trips is better, and that a truck is busy for its whole route. A trade pick also sees the call station's bikes, docks and expected change this hour, and each bid's source station and its zone's spare truck trips. A plan review sees the zone's truck trips this cycle, and a zone anomaly sees the trucks, the trips and the stations emptying or filling at each level. In the replay, where trucks are tracked, a zone anomaly also sees how many of the zone's trucks are busy on a route. The anomaly agent's station investigations are unchanged.

Each cycle, for each zone it holds, an agent plans with the solver first and only then asks the model, so a slow or failed model never holds up a truck:

```mermaid
flowchart TD
  read[Read the zone's stations and forecasts<br/>QUORUM, or ONE marked stale] --> solve[Solver: min-cost flow<br/>within the zone's trucks]
  solve --> store[(Store the plan in dispatch_plans)]
  store --> queued{Review job<br/>queued?}
  queued -->|no, queue full| solver[Solver's plan stands]
  queued -->|yes| same{Same moves as the<br/>zone's last review?}
  same -->|yes| reuse[Reuse that review]
  same -->|no| guard{Guardrails allow a call?<br/>breaker, tokens per minute,<br/>$1 per agent and $3 per cluster per day}
  guard -->|no| rules[Rules: keep every move<br/>in the solver's order]
  guard -->|yes| model[Hosted model: keep, drop or reorder<br/>the solver's moves, never add one,<br/>one reason per move]
  model -->|timeout, error, or an answer<br/>that fails its schema twice| rules
  model -->|valid answer| verdicts[Store verdict, order and reason<br/>on each move's row]
  rules --> verdicts
  reuse --> verdicts
```

Trades between zones then run by contract net, as below.

Stations a zone cannot fix by itself are traded with other zones by contract net, through `dispatch_tenders`, with no coordinator. Only zones read at `QUORUM` take part:

- **Call:** a zone posts a call for each station at risk that its own moves left short of bikes or docks, up to `AGENT_CALLS_PER_ZONE` each cycle.
- **Bid:** holders of other zones bid from their nearest station that can spare bikes or docks within `AGENT_MAX_MOVE_M`. The cost is the distance in metres, and bikes already offered in live bids are not offered again.
- **Award:** after one cycle, the posting zone sends the bids to the hosted model on a background job and keeps the call open. The model can only pick a zone that bid, and gives a one-line reason. If it declines, fails, or has not answered within `AI_TIMEOUT_SECONDS` plus one cycle, or the job queue is full, the nearest bid wins. Either way the award is a lightweight transaction (`IF posted_by = ? AND awarded_to = null`), so a call is awarded once even if two agents briefly hold the zone, and it stores `award_reason` and `award_model` (the model's name, or `rules`). Bids also store their source station's state and their zone's spare truck trips (`bid_spare_trips`, `bid_source_bikes`, `bid_source_docks`, `bid_source_net`), which every agent reads and writes whatever its settings, so on a keyspace created before these columns, run `cassandra-init` before starting agents on an image with them.
- **Plans:** the poster and the winner both store the awarded move in their own zone's `dispatch_plans`, under an ID fixed by the tender, so an agent taking over a zone rewrites the same row.

Tenders expire after `AGENT_TENDER_TTL_SECONDS`, and a station is not called for again while a call for it is live.

```mermaid
sequenceDiagram
  participant P as Poster zone's agent
  participant T as dispatch_tenders
  participant B as Bidding zones' agents
  participant M as Hosted model
  P->>T: call for a station its own moves left short
  B->>T: bid from the nearest spare station, cost in metres
  Note over P,T: one cycle later, the bid window has passed
  P->>M: the bids, on a background job
  alt the model picks a zone that bid, in time
    M-->>P: winner and one-line reason
  else declined, failed, late, or the queue is full
    P->>P: the nearest bid wins, model "rules"
  end
  P->>T: award with a lightweight transaction<br/>IF posted_by = ? AND awarded_to = null
  T-->>P: applied, or lost to another holder
  P->>P: store the move in the poster's plan
  B->>B: the winner stores it in its own plan
```

`dispatch_tenders` is partitioned by Montreal day and 10-minute bucket of the posting time, and agents read only the buckets a live tender can be in. Each expired call and bid leaves a tombstone. With one partition per day, a busy day collected more than the 100,000 tombstones Cassandra lets one read scan, so every read failed. The table also purges expired rows sooner, with a 1-hour `gc_grace_seconds` and hourly time-window compaction. On a keyspace created before this change, drop `dispatch_tenders` and apply the schema again; the tenders are throwaway.

```bash
for n in 1 2 3 4; do AGENT_FORECAST_HOUR=2026-11-13T20:00:00Z NODE_NUMBER=$n $NODE up -d dispatch-agent; done
```

Every node runs one agent, `dispatch-agent-N`, so the zones spread over every node. To see the failover, run `docker kill comp6231-bixi-dispatch-agent-2`, and the others log `Took over` once its leases expire. `docker stop` instead releases the zones at once.

Each request is logged to `results/task-5/dispatch-agent-<id>.jsonl`, which is not tracked by git. On stop, each agent writes `results/task-5/agent-run-<id>-<time>.json` with:

- plan latency
- moves and bikes moved
- stale plans
- drift between expected and observed bikes
- each takeover, with the time from the previous holder's last renewal
- contract-net calls, bids, awards, and traded moves and bikes
- the anomaly work described below, while it held the role

If too few replicas of a zone's lease are up for a lightweight transaction, the agent keeps planning the zone until its lease would have expired, then stops. No other agent can claim the zone until the replicas return. Leases favour safety over availability.

### Anomaly agent and models

Every agent investigates anomalies, once every `ANOMALY_CYCLE_SECONDS`, and the agents share the suspects. Each cycle an agent reads the latest state, BIXI's alerts and today's anomalies at `QUORUM`, or at `ONE` if that fails. Rules then pick up to `ANOMALY_CANDIDATES` stations that look broken rather than busy, and the agent claims up to `ANOMALY_MAX_SUSPECTS` of them that no other agent holds:

- **Claiming:** each claim is a lightweight transaction on the lease `suspect:<day>:<station>` in `agent_leases`, lasting `ANOMALY_CLAIM_TTL_SECONDS`, so agents on every node investigate different stations in parallel.
- **A dead agent:** if an agent dies mid-investigation, its claim expires and another agent takes the suspect.
- **A finished suspect:** once there is a verdict, the claim is kept until Montreal midnight, so no agent investigates that station again the same day.
- **Without quorum:** no claim is taken, so a suspect is never investigated twice at once.

The rules flag stations that are:

- named in an active alert in `system_alerts`, which the collector fills from the `system_alerts` feed
- stuck: no plausible report for `ANOMALY_STUCK_HOURS`, or a `last_reported` near 1970
- silent while busy: no report for `ANOMALY_QUIET_HOURS` while the forecast hour expects at least `ANOMALY_BUSY_TRIPS` trips

Stations that report themselves as not installed are already known to be out of service, so they are skipped.

The holder investigates each suspect with a model in a tool-use loop of at most `LLM_MAX_STEPS` requests. Its read-only tools are `get_status_history`, `get_forecast`, `get_alerts` and `get_neighbours`, which lists stations within 500 m and the stations most trips go to from `station_pair_flows`. Every call is checked against the tool's schema, and a bad call goes back to the model as a tool error. The model finishes with `report_anomaly(kind, reason)`:

- An anomaly goes to `station_anomalies` with `llm` true and `model` naming the model and where it ran.
- A station the model judges `normal` is cleared for the rest of the day and not stored.
- If a model fails, the same suspect goes to the next model, and the failed one is skipped for the rest of the cycle.
- If no model is offered, every one fails, or the one answering never reports, the rule's own finding is stored with `llm` false. Truck planning never waits on a model.

Models come from two places, tried in the order `LLM_ORDER` sets, hosted first by default. With only the hosted model set in `.env`, every agent uses OpenRouter, and the local model is optional.

Any node can run a local model with the `model` profile. Its agent checks the model every `ROLE_INTERVAL_SECONDS` and, while the weights are pulled and it answers, announces its URL and name as `llm_url` and `llm_model` in `node_registry`. The anomaly holder uses its own node's model if there is one, or else any node's. Pull the weights once, about 2 GB, into the node's volume:

```bash
NODE_NUMBER=4 BOARD_HOST_PORT=8084 $NODE --profile model up -d local-llm
docker exec comp6231-bixi-local-llm-4 ollama pull qwen2.5:3b
docker exec comp6231-bixi-cassandra-1 cqlsh -e "SELECT station_id, kind, llm, reason FROM bixi.station_anomalies LIMIT 10"
```

A hosted model is any OpenAI-compatible API, OpenRouter by default. Set it in `.env`, which only the agent reads, on each node that should use it. The key never enters the registry, so a node without it never uses the hosted model:

```text
HOSTED_LLM_MODEL=<a model with tool calling>
HOSTED_LLM_API_KEY=<your key>
LLM_ORDER=hosted,local
```

With no internet, the hosted model fails like any other and the next model or the rules decide.

On a keyspace made before these columns were added, run `ALTER TABLE bixi.station_anomalies ADD llm boolean` and `ALTER TABLE bixi.station_anomalies ADD model text` once. The run report adds the anomaly cycles, suspects, verdicts by the model and by the rules, cleared suspects, tool calls and errors, model latency and tokens, and verdicts, requests and latency for each model.

|Setting|Default|Purpose|
|-|-|-|
|`AGENT_CYCLE_SECONDS`|`10`|Time between cycles|
|`AGENT_LEASE_TTL_SECONDS`|`30`|Lease lifetime without renewal, at least two cycles|
|`AGENT_TRUCK_CAPACITY`|`20`|Bikes per move|
|`AGENT_TRUCKS_PER_ZONE`|`2`|Trucks per zone|
|`AGENT_MOVES_PER_TRUCK`|`3`|Moves one truck may chain per cycle. `1` keeps one pickup and one drop per trip|
|`AGENT_ROUTE_MAX_MINUTES`|`60`|Longest a chained route may take. A single trip is always allowed|
|`AGENT_HANDLING_MINUTES`, `AGENT_TRUCK_SPEED_KMH`|`10`, `20`|Handling time per move and driving speed, for timing routes|
|`AGENT_ZONE_ALERTS`|`true`|Whether known events and demand surges let the hosted model choose how early a zone acts. Without a hosted model, zones keep the usual risk threshold|
|`AGENT_BID_ADVICE`|`model`|Who sets how much of each spare station a zone offers in its bids: `model` (the hosted model, with the hold-back rule as fallback and alone with no model key), `rules` (the hold-back rule), or `off` (every spare bike)|
|`AGENT_BID_HOLD_BACK_PERCENT`, `AGENT_BID_ADVICE_MINUTES`|`50`, `10`|Share of each spare the hold-back rule keeps back, and the shortest time between two model questions about one zone|
|`AGENT_LOAN_MIN_GAP`|`3`|Fewest more stations left short a borrower must have than a lender that has some of its own left short|
|`AGENT_TRUCK_LOANS`|`model`|Whether a zone short of trucks may borrow one from another zone for the hour: `model` (the hosted model chooses the lender, with the rules as fallback, and the rules alone with no model key), `rules`, or `off`|
|`AGENT_SURGE_BIKES`, `AGENT_SURGE_STATIONS`, `AGENT_SURGE_MINUTES`|`5`, `3`, `10`|Bikes off the forecast, stations that far off, and the minutes compared over, for a demand surge|
|`AGENT_RISK_THRESHOLD`|`3`|Projected bikes or docks below which a station is at risk|
|`AGENT_MAX_MOVE_M`|`5000`|Longest move, in metres|
|`AGENT_CALLS_PER_ZONE`|`3`|Contract-net calls a zone posts per cycle|
|`AGENT_TENDER_TTL_SECONDS`|`600`|Lifetime of calls, bids and awards, at least three cycles|
|`AGENT_FORECAST_HOUR`|Current hour|Fixed forecast hour, for hours a forecasting run covered|
|`ANOMALY_CYCLE_SECONDS`|`60`|Time between anomaly cycles on the role holder|
|`ANOMALY_MAX_SUSPECTS`|`3`|Suspects each agent claims and investigates per cycle|
|`ANOMALY_CANDIDATES`|`30`|Suspects the rules pick per cycle, for all agents to share|
|`ANOMALY_CLAIM_TTL_SECONDS`|`600`|How long a claim lasts while its suspect is investigated|
|`ANOMALY_STUCK_HOURS`|`24`|Hours without a report that make a station stuck|
|`ANOMALY_QUIET_HOURS`|`3`|Hours without a report that make a busy station suspect|
|`ANOMALY_BUSY_TRIPS`|`4`|Forecast trips in the hour that make a station busy|
|`LLM_MODEL`|`qwen2.5:3b`|Local model a node with the `model` profile serves|
|`LLM_TIMEOUT_SECONDS`|`120`|Longest wait for one model reply|
|`LLM_MAX_STEPS`|`6`|Model requests per suspect|
|`LLM_ORDER`|`hosted,local`|Kinds of model to try, in order. Either may be left out. Set in `.env`|
|`HOSTED_LLM_MODEL`|`google/gemini-3.5-flash-lite`|Hosted model name, used only on a node with `HOSTED_LLM_API_KEY`. Set in `.env`|
|`HOSTED_LLM_URL`|`https://openrouter.ai/api/v1`|Base URL of an OpenAI-compatible API. Set in `.env`|
|`HOSTED_LLM_API_KEY`|None|Key for the hosted API, only in `.env`|
|`HOSTED_LLM_COMPARE_MODELS`|None|Hosted models to compare, separated by commas. Set in `.env`|
|`COMPARE_SUSPECTS`|`10`|Suspects each model is asked about in a comparison|
|`PLAN_REVIEW`|`true`|Whether the hosted model reviews each zone's stored plan. Set `false` to plan with the solver alone|
|`AI_TIMEOUT_SECONDS`|`15`|Longest wait for one reply to a plan review or trade question|
|`AI_TOKENS_PER_MINUTE`|`60000`|Most tokens one agent uses in any 60 seconds|
|`AI_COST_CAP_USD`|`1.0`|Most one agent spends on the hosted model per Montreal day|
|`AI_CLUSTER_COST_CAP_USD`|`3.0`|Most all agents together spend per Montreal day|
|`AI_FAILURES_TO_TRIP`|`3`|Model failures in a row after which the rules decide alone|
|`AI_COOLDOWN_SECONDS`|`120`|How long the rules decide alone before one more model try|
|`AI_PRICE_IN_PER_M`, `AI_PRICE_OUT_PER_M`|`0.10`, `0.40`|US dollars per million prompt and completion tokens, used only when the provider reports no cost|
|`AI_WORKERS`, `AI_QUEUE_SIZE`|`2`, `32`|Model jobs run at once, and waiting at most before new ones are dropped|
|`AI_METRICS_SECONDS`|`10`|Time between writes of an agent's AI metrics|

### AI guardrails and metrics

Every hosted-model request from an agent goes through the same guardrails: a per-call timeout, a per-minute token budget, a daily cost cap per agent and for the cluster, and a breaker that leaves decisions to the rules after repeated failures. Plan reviews and trades ask for answers that must match a JSON schema, or for one of a given list of options, and an invalid answer gets one retry with the error shown to the model. These questions run on their own worker threads after the solver's plan is written, so trucks never wait on the model, and any refusal, timeout or invalid answer leaves the rules' result in place.

Each agent writes its counters to `agent_ai_metrics` every `AI_METRICS_SECONDS`, at `QUORUM` or else `ONE`: calls per minute, tokens, p50 and p95 latency, cost so far, and how often and why the rules answered instead. A restarted agent continues its day's counters and cost cap from its row, and each agent reads the others' rows for the cluster cap. Every board serves them, per agent and in total, at `/api/ai` and inside `/api/agents`. On a keyspace made earlier, the schema job creates the table on its next run.

### Comparing models

To choose the hosted model, list several in `.env` and run the comparison. It finds suspects with the same rules as the agents, and asks every model about the same suspects, with the same read-only tools. It writes no anomalies, so it never changes what the agents see:

```text
HOSTED_LLM_COMPARE_MODELS=<model 1>,<model 2>,<model 3>
```

```bash
NODE_NUMBER=1 $NODE --profile tools run --rm dispatch-model-compare
```

The report is written to `results/task-5/model-compare-<UTC time>.json`. For each model it gives:

- the requests made, with p50 and p95 latency, and seconds per suspect
- tokens per suspect, which sets the cost
- tool calls and tool errors
- suspects where the model gave no verdict and the rules decided
- each verdict, with its reason

It also gives each model's share of verdicts that agree with the majority of models, on whether the station is an anomaly at all and on the exact kind, and that confirm the rule. Agreement is not precision, so check a sample of anomalies by hand before choosing. A model that stops answering is not asked about the remaining suspects. Set the chosen model as `HOSTED_LLM_MODEL`.

When the live feed has few suspects, loosen the rules for the comparison, for example `-e ANOMALY_QUIET_HOURS=1 -e ANOMALY_BUSY_TRIPS=2 -e AGENT_FORECAST_HOUR=2026-11-13T20:00:00Z`.

### Plan review

After a zone's plan is stored, the hosted model reviews it on a background job, so planning never waits. It may keep, drop or reorder the solver's moves, but never add or change one, and it gives each move one plain-language reason. The verdict, order, reason, model and the level it was written at go onto each move's row in `dispatch_plans`, at `QUORUM` with a fallback to `ONE`, and the board's agent data shows them as each move's `review`. If no model gives a valid answer, the solver's order stands and the review says `rules`. A plan with the same moves as the zone's last one reuses that review without asking again. On a keyspace created before plan reviews, run `cassandra-init` again, which adds the columns with an `ALTER TABLE ... ADD IF NOT EXISTS`. Until then, reviews stay off and the board shows plans without them.

### Replay scoring

The replay scorer replays a window of real 2026 trips minute by minute and counts the empty and full station-minutes and failed trips under each policy:

|Policy|What it does|
|-|-|
|`nothing`|Moves no bikes, the reference|
|`greedy`|Serves the stations most at risk now, each from its nearest neighbour in its zone|
|`bixi-priority`|An emulation of BIXI's own priority rules as published by Silva, Aloise and Jena (CIRRELT-2022-16, section 5.1): critical stations first (empty or full, with every station within 600 m the same), then stations within 600 m of a metro, then stations next to those already chosen. Each is served as greedy serves it. Without `REPLAY_METRO_GTFS` the metro part is left out|
|`central`|Off unless named in `REPLAY_POLICIES`. The agents' min-cost flow over every station at once, with no zones and no contract net, then each move takes a truck of its origin's zone, largest first|
|`agents`|The agents' own planner with contract net, with no model|
|`agents-reviewed`|With `REPLAY_PLAN_REVIEW=true`: the hosted model reviews each zone's moves before they run|
|`agents-ai-trades`|With `REPLAY_TRADE_ADVICE=true`: the hosted model picks each contract-net winner, in the same cycle, instead of the nearest bid|
|`agents-ai-orchestrated`|With `REPLAY_ZONE_ALERTS=true`: the agents with zone anomalies, as live with `AGENT_ZONE_ALERTS=true`. On a known event or a demand surge, the hosted model chooses how early the zone acts, answered in the same cycle. Each result counts the anomalies the model was asked about (`zone_alerts`)|
|`agents-loans`|Off unless named in `REPLAY_POLICIES`. The agents with truck loans between zones chosen by the rules, as live with `AGENT_TRUCK_LOANS=rules`. A lent truck moves to the borrower's zone from the next cycle until the hour ends, so the fleet never grows. Each result counts the loans (`truck_loans`)|
|`agents-ai-loans`|With `REPLAY_LOAN_ADVICE=true`: the same loans, with the hosted model choosing the lender or none. The summary compares it with `agents-loans`|
|`agents-holdback`|Off unless named in `REPLAY_POLICIES`. The agents with each bidding zone offering only part of each spare station, by the hold-back rule (`AGENT_BID_HOLD_BACK_PERCENT`), as live with `AGENT_BID_ADVICE=rules`. The summary compares it with `agents`|
|`agents-ai-trades-holdback`|With `REPLAY_BID_ADVICE=true`: the hold-back rule limits the offers and the hosted model picks each winner|
|`agents-ai-bids`|With `REPLAY_BID_ADVICE=true`: both sides of a trade ask the hosted model, each bidding zone how much of each spare station to offer and the poster which bid wins, as live with the defaults. The summary compares it with `agents-ai-trades-holdback`, so a gain shows the model's offers beat the fixed rule, with `agents-ai-trades`, where every spare bike is offered, and with `agents`. Its counts of bids limited by the model and by the rule are in `bid_advice`|
|`agents-live`|With `REPLAY_LIVE=true`: every model role the live nodes run by default, together: the model's plan review, trade picks, zone anomalies, truck loans and bid offers. The summary compares it with `agents`. Each report's `live_advice` counts its reviews and its bids and awards by model and by rules, so a spent cost cap shows there as answers falling back to the rules. For its loans and zone anomalies, each decision's `model` shows who answered|

Each agent policy's result also keeps up to 40 decisions of each kind with their reasons (`decisions`: `review`, `trade`, `alert`, `loan` and `bid`), so a model's reason can be quoted from the report.

Every policy gets the same trucks:

- Each zone has a fixed number of trucks, and a policy may plan up to free trucks times `AGENT_MOVES_PER_TRUCK` moves per zone each cycle.
- A move needs a free truck from the zone of the station the bikes leave. The shared router of the live agents (see Truck routes) gives each zone's moves to its free trucks: with one move per truck, the nearest free truck, and with more, chained stops when they serve stations sooner. A truck with a route is busy until its last stop.
- A policy's moves are routed in the order it lists them, and a move with no room on any free truck is dropped (`dropped_moves`). In the replay, the agents list moves awarded by contract net before each zone's own moves, so an award gets a truck ahead of the winner's own moves. This order is the replay's own modelling choice: the live agents store awards beside each zone's full plan and do not order them. An award whose call station is no longer short once its zone's own moves are planned is skipped as stale (`stale_trades`). In `agents-reviewed`, shortages come from the solver before the model's review, so an award can be skipped as stale for a station whose own move the model dropped. Each report counts the awarded moves that landed (`traded_moves`) and those dropped (`dropped_trades`).
- The truck first drives empty from where it last unloaded to its route's first stop (not before its first route).
- At each pickup it loads after half the handling time, taking only the bikes the station still has and the truck has room for, so those bikes leave the station then. Two pickups, or two drops, in a row at one station share one handling.
- It drives between stops at truck speed and, at each drop, unloads after the other half of the handling time, leaving only what the station's free docks take. Before its last pickup it unloads what each move planned, and after it, it shares what it holds over the remaining drops in order.
- Bikes that find no free dock at the last drop stay on the truck, which drives them back to its last pickup and unloads them there, busy until it is done. Any that find no dock there either stay on the truck and are counted as stranded, so no bike is lost. Stranded bikes are never unloaded later, and the truck takes its next move as if it were empty, a shortcut for a case that needs both stations full at once.
- Distances are straight lines. Each report counts the bikes taken back (`returned_bikes`), those stranded (`stranded_bikes`), the minutes driven empty to a first stop (`empty_drive_minutes`) and the routes with more than one move (`chained_routes`).

Riders are simulated by trip, so no bike is created or lost by a failed trip. A rental at an empty station fails, and that trip's return is dropped too, since the bike never left (`cancelled_returns`). A return at a full station fails, and the rider docks at once at the nearest station with a free dock (`redirected_returns`), or the bike is counted in `lost_returns` if no station has one. Both failures count in failed trips. The ride to the other station takes no time and has no distance limit, and riders do not look for a bike at a nearby station when theirs is empty. A trip that starts at a station with no start state is skipped at both ends. The window's edges still change the total: returns of trips that started before the window add bikes, and rentals whose return falls after it remove them. In the same way, a trip that ends at a station with no start state removes its bike for good.

It reads everything from Cassandra, so it needs four things first:

1. The full 2026 trip-row load, so `station_trips_by_day` holds every trip in the window.
2. Forecasts for the window's hours, from a forecasting run with `FORECAST_WINDOW_START` or `FORECAST_RANGES` set. Missing hours fall back to the weekday-and-hour averages.
3. A recorded snapshot in `station_status_history` for the starting counts, written by the snapshot replay. A station without one starts at half of its latest bikes plus docks.
4. Then the scorer itself:

```bash
NODE_NUMBER=1 $NODE --profile jobs run --rm -e FORECAST_WINDOW_START=2026-08-27T06:00 -e FORECAST_WINDOW_HOURS=4 demand-forecasting
NODE_NUMBER=1 $NODE --profile tools run --rm -e REPLAY_START=2026-11-11T11:00:00Z -e REPLAY_END=2026-11-11T11:15:00Z gbfs-snapshot-replay
NODE_NUMBER=1 $NODE --profile tools run --rm -e REPLAY_START=2026-08-27T06:00 -e REPLAY_END=2026-08-27T10:00 -e REPLAY_STATE_AT=2026-11-11T06:15 dispatch-replay-scorer
```

To replay several mornings, set `REPLAY_DAYS` to a comma-separated list of dates. Each day is replayed over the same local hours as `REPLAY_START` to `REPLAY_END`, from the same start state, and needs its trips and the model's forecasts for its hours, so run forecasting for those hours first, for example `-e FORECAST_RANGES=2026-08-18T06:00/2026-08-18T10:00,2026-08-20T06:00/2026-08-20T10:00`. The replay reads only the forecasts of the hours its window covers, so no hours before it are needed. A day where any station-hour would fall back to the weekday-and-hour averages is skipped and listed under `excluded_days` in the summary, unless `REPLAY_ALLOW_AVERAGE_FORECASTS=true`. For the BIXI-style baseline's metro part, put the STM's GTFS zip in `data/raw/gtfs/` and set `REPLAY_METRO_GTFS=/data/raw/gtfs/<file>.zip`:

```bash
NODE_NUMBER=1 $NODE --profile tools run --rm -e REPLAY_START=2026-08-18T06:00 -e REPLAY_END=2026-08-18T10:00 -e REPLAY_STATE_AT=2026-11-11T06:15 -e REPLAY_DAYS=2026-08-18,2026-08-19,2026-08-20,2026-08-25,2026-08-27 -e REPLAY_METRO_GTFS=/data/raw/gtfs/gtfs_stm.zip dispatch-replay-scorer
```

To replay different hours on different days in one run, set `REPLAY_WINDOWS` to named groups separated by `;`, each as `name@HH:MM-HH:MM@day,day` in Montreal time within one day, for example `mornings@06:00-10:00@2026-08-18,2026-08-20;fireworks-nights@19:00-23:59@2026-07-02,2026-07-09`. Groups replace `REPLAY_DAYS`, and each group gets its own summary, since a morning and a fireworks night are not samples of one kind of day. Each day's report gives its trip events (`events`), so event days can be set against ordinary ones.

The report is written to `results/task-5/replay-score-<UTC time>.json`, one per day. A run of several days, or one that uses the model, also writes `results/task-5/replay-summary-<UTC time>.json`, or `replay-summary-<group>-<UTC time>.json` per group, with each policy's mean, standard deviation, minimum and maximum over the days, paired day-by-day comparisons (agents against greedy and the BIXI-style rules, central against agents when it runs, and each model policy against the agents alone) with a 95% t interval, and what the model calls cost and how often the rules answered instead. All model calls go through the agents' guardrails and daily cost caps, so a run that hits a cap shows it as fallbacks with the reason `cost_cap` or `cluster_cost_cap`, and the log says when a guardrail starts or stops blocking requests. It holds the settings, the input counts, each policy's totals with the share prevented compared with doing nothing, and the per-minute counts of empty and full stations for Figure F4. Trips do not record starting counts or truck moves, so the replayed counts drift from what riders saw, as the report states.

|Setting|Default|Purpose|
|-|-|-|
|`REPLAY_START`, `REPLAY_END`|Required|Window to replay. Without an offset, Montreal local time|
|`REPLAY_STATE_AT`|Required|Time of the snapshot the stations start from|
|`REPLAY_CYCLE_MINUTES`|`10`|Minutes between planning cycles|
|`REPLAY_HANDLING_MINUTES`|`10`|Minutes to load and unload a move, on top of driving|
|`REPLAY_TRUCK_SPEED_KMH`|`20`|Average driving speed|
|`REPLAY_PLAN_REVIEW`|`false`|Adds `agents-reviewed`, where the hosted model reviews each zone's moves. Needs `HOSTED_LLM_MODEL` and `HOSTED_LLM_API_KEY`, and costs tokens|
|`REPLAY_TRADE_ADVICE`|`false`|Adds `agents-ai-trades`, where the hosted model picks each contract-net winner. Needs the same keys, and costs tokens|
|`REPLAY_ZONE_ALERTS`|`false`|Adds `agents-ai-orchestrated`, where the hosted model chooses how early a zone with a known event or a demand surge acts. Needs the same keys, and costs tokens|
|`REPLAY_LOAN_ADVICE`|`false`|Adds `agents-ai-loans`, where the hosted model chooses which zone lends a truck to a zone short of trucks. Needs the same keys, and costs tokens|
|`REPLAY_BID_ADVICE`|`false`|Adds `agents-ai-bids`, where each bidding zone's model sets its offers and the poster's model picks the winner, and `agents-ai-trades-holdback`, its fixed-rule twin. Needs the same keys, and costs tokens|
|`REPLAY_LIVE`|`false`|Adds `agents-live`, with every model role the live nodes run, together. Needs the same keys, and costs tokens|
|`REPLAY_DAYS`|Empty|Dates to replay, each over the local hours of `REPLAY_START` to `REPLAY_END`|
|`REPLAY_WINDOWS`|Empty|Named groups of days, each over its own local hours, replacing `REPLAY_DAYS`|
|`REPLAY_POLICIES`|All but `central`, `agents-loans` and `agents-holdback`|Comma-separated policies to run without the model, of `nothing`, `greedy`, `bixi-priority`, `central`, `agents`, `agents-loans` and `agents-holdback`|
|`REPLAY_ALLOW_AVERAGE_FORECASTS`|`false`|Scores days whose forecasts partly fall back to the weekday-and-hour averages|
|`REPLAY_METRO_GTFS`|Empty|A GTFS zip with the metro, inside `data/raw/gtfs/` (or `GTFS_DATA_HOST_DIR`), for `bixi-priority`|
|`AGENT_TRUCK_CAPACITY`, `AGENT_TRUCKS_PER_ZONE`, `AGENT_MOVES_PER_TRUCK`, `AGENT_ROUTE_MAX_MINUTES`, `AGENT_RISK_THRESHOLD`, `AGENT_MAX_MOVE_M`, `AGENT_CALLS_PER_ZONE`, `AGENT_SURGE_BIKES`, `AGENT_SURGE_STATIONS`, `AGENT_SURGE_MINUTES`, `AGENT_LOAN_MIN_GAP`|As for the agents|The same dispatch settings as the live agents. The replay times routes with `REPLAY_HANDLING_MINUTES` and `REPLAY_TRUCK_SPEED_KMH`|

### Running the evaluation

`scripts/eval/run.sh` runs the whole evaluation from one place, with its settings in `scripts/eval/eval.env`. It is off by default: nothing runs until `EVAL_ENABLED=true`, no demo node is stopped until `EVAL_STOP_DEMO=true`, and the model is not called until `EVAL_AI=true`. Change a setting in the file, or for one run in the environment or with a flag, which wins over both:

```bash
bash scripts/eval/run.sh config                                    # print the settings, run nothing
bash scripts/eval/run.sh replay --enable                           # replays without the model
bash scripts/eval/run.sh replay --enable --ai --ai-days 2026-08-20 # plus the model on one morning
bash scripts/eval/run.sh compare --enable                          # model comparison on the live ring
bash scripts/eval/run.sh judge model-compare-<UTC time>.json --enable   # a day after compare
```

|Setting|Flag|Default|Purpose|
|-|-|-|-|
|`EVAL_ENABLED`|`--enable`|`false`|Lets any evaluation run|
|`EVAL_STOP_DEMO`|`--stop-demo`|`false`|Lets `replay` stop the demo nodes running on this machine and restart them after. Without it, `replay` refuses while any run|
|`EVAL_WINDOWS`|`--windows`|Three groups: five August mornings 06:00-10:00, the Grand Prix, Fete nationale and Canada Day afternoons 13:00-19:00 with August 13 and 20, and all eight fireworks nights 19:00-23:59 with August 13 and 20|Named groups to replay without the model (`REPLAY_WINDOWS`), each with its own summary. Empty uses `EVAL_DAYS`|
|`EVAL_DAYS`, `EVAL_HOURS`|`--days`|Five August weekdays, `06:00-10:00`|Mornings to replay when `EVAL_WINDOWS` is empty, so pass `--windows ""` with `--days`|
|`EVAL_FORECAST_TEST_START`|`--holdout`|`2026-05-01`|Trains the demand model only on days before it, so it has never seen the days replayed. Empty keeps forecasting's default, `2026-08-01`|
|`EVAL_MOVES_PER_TRUCK`|`--moves-per-truck`|`3`|Moves one truck may chain per cycle, for every policy alike (`AGENT_MOVES_PER_TRUCK`). `1` keeps single trips. The nodes default to `3` too, so set `AGENT_MOVES_PER_TRUCK` only when evaluating another value|
|`EVAL_POLICIES`|`--policies`|All but `central`, with `agents-loans`|Policies without the model (`REPLAY_POLICIES`)|
|`EVAL_AI`|`--ai`, `--no-ai`|`false`|Adds the model's policies|
|`EVAL_AI_WINDOWS`, `EVAL_AI_POLICIES`|`--ai-windows`, `--ai-policies`|Three or four days of each group, `review,trades,orchestrated,loans,bids,live`|Days and policies with the model, each run beside the agents alone, `loans` also beside `agents-loans`, and `bids` beside `agents-holdback`. `live` runs every model role together, as the live nodes do (`agents-live`). Empty uses all of `EVAL_WINDOWS`|
|`EVAL_AI_DAYS`|`--ai-days`|Three of the mornings|Days with the model when `EVAL_WINDOWS` is empty|
|`EVAL_COST_CAP_USD`|`--cost-cap`|`1`|Most the replay's model calls may spend. Sets both `AI_COST_CAP_USD` and `AI_CLUSTER_COST_CAP_USD` for the replay|
|`EVAL_NODES`|`--nodes`|`4`|Size of the eval cluster, at least 3|
|`EVAL_LOAD`|`--no-load`|`true`|Loads trips and the start state, or reuses the eval volumes of an earlier run|
|`EVAL_FORECAST`|`--forecast`, `--no-forecast`|Same as `EVAL_LOAD`|Trains the demand model and forecasts the replayed windows' hours (`FORECAST_RANGES`), 100 hours and about 108,000 rows for the default groups. `--no-load --forecast` reuses the loaded trips and start state of an earlier run but trains and forecasts again|
|`EVAL_TESTS`|`--no-tests`|`true`|Runs the tests and Ruff first|
|`EVAL_PUSH_BRANCH`|`--push`|Empty|Commits the new result files to that branch, or leaves them in `results/task-5`|

`replay` runs the code checked out where it is started, on a separate cluster: projects `comp6231-bixi-eval-N`, volumes `comp6231-bixi-eval_cassandra-N-data` and cluster name `comp6231-bixi-eval`, so it never writes to the demo's data. With `EVAL_STOP_DEMO=true`, every demo node running on the same machine is drained, stopped and renamed for the run, since the eval cluster uses the same container names, then renamed back and restarted with its own images, even after a failure or Ctrl-C. On the PC that is nodes 1, 2 and 5, so the demo ring loses `QUORUM` for the whole run, about 1.5 to 2 hours for five mornings and longer for more days, since each day replays every policy: never run it near the demo or a rehearsal. It exits non-zero if fewer nodes are `UN` afterwards than before. After a replay with the model, the log prints the run's model calls, fallbacks, tokens and cost, from the `ai` part of `replay-summary-<UTC time>.json`, where `cost_usd` is the provider's own figure when it gives one, or else the tokens at `AI_PRICE_IN_PER_M` and `AI_PRICE_OUT_PER_M`. `compare` and `judge` only read the live ring, through a running agent's network. Logs go to `~/comp6231-eval/`.

### Judging anomaly verdicts

The models were compared only by agreeing with each other. The anomaly judge uses BIXI's own later signals as an answer key instead: after a `bixi-compare-models` run, it reads `station_status_history` for every station from a day before the verdicts to `JUDGE_WINDOW_HOURS` after, and counts a suspect as a real problem when BIXI reported it not installed, not renting or not returning after the verdict, or an alert naming it started in the window, and it carried no such flag at the verdict. A suspect that reported again with no new flag is no problem, and one that sent nothing more and got no flag is unknown and left out of the scores, since a station that stopped reporting cannot show a flag. The window starts when the compare run sensed its suspects (`started_at` in its report). It scores the rules alone (every suspect is an anomaly) and each model, with precision and recall, beside the share of other stations, among those whose answer is known, that BIXI flagged in the same window. It only reads, at `ONE`, and refuses to run before the window has ended:

```bash
NODE_NUMBER=1 $NODE --profile tools run --rm -e JUDGE_REPORT=model-compare-<UTC time>.json dispatch-anomaly-judge
```

The report is written to `results/task-5/anomaly-judge-<UTC time>.json`. In winter BIXI removes stations for the season, and `system_alerts` holds only the newest snapshot, so compare precision with the base rate, as the report states.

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
