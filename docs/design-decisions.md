# Design Decisions

The presentation explains what the project does. This document is for the questions afterwards: why the system is built the way it is. Each decision says what we chose, what the alternative was and why we did not take it, what backs the choice, and what is not proven yet. The figures are the report's UML diagrams in `report/artifacts/out/report/`.

The system is a set of dispatch agents running at scale on a five-node cluster. The cluster gives them four distributed features: sharding, replication, fault tolerance and horizontal scaling. The agents are the application those features keep running.

Evidence comes in three kinds:

- **Measured**: a run report in `results/`, or a run recorded with numbers in `CLAUDE.md`. Runs are on the one-device cluster unless they say "real devices".
- **Published**: a paper or report that the choice follows.
- **Not proven yet**: nobody has checked it. Each one has a check in [What would prove the rest](#what-would-prove-the-rest).

## Likely questions

|Question|Answer|
|-|-|
|Why agents, and not just a dashboard?|[Agents act on the data](#agents-act-on-the-data-instead-of-only-showing-it)|
|Why not one central planner?|[The agents' work is sharded too](#the-agents-work-is-sharded-too-zones-and-suspects)|
|How is the data sharded?|[Partitioned by station and day](#the-data-is-partitioned-by-station-and-day)|
|Why QUORUM and not ONE or ALL?|[Three copies, read and written at QUORUM](#three-copies-read-and-written-at-quorum)|
|What happens when two nodes are down?|[Fall back to ONE, and say so](#fall-back-to-one-and-say-so)|
|What happens when an agent dies?|[Leases with a timeout](#leases-with-a-timeout-claimed-by-paxos)|
|What if the AI model is down or wrong?|[A model failure never stops planning](#a-model-failure-never-stops-planning)|
|How does the cluster scale out?|[Every node is the same](#every-node-is-the-same)|
|How do zones cooperate without a coordinator?|[Contract net](#contract-net-instead-of-a-coordinator)|
|How do you know the agents help?|[The replay uses real trips](#the-replay-uses-real-trips)|
|Does the AI model make dispatch better?|Not measured yet: [The model reviews moves](#the-model-reviews-moves-it-never-adds-them)|
|How do you know the forecast didn't leak?|[A time-based split](#a-time-based-split-so-the-forecast-cannot-leak)|
|How much of this did AI write?|[How AI was used to build this](#how-ai-was-used-to-build-this)|

## How the system works

Every node runs the same stack from `cluster/node.yml`: Cassandra, a dispatch agent, a dispatch board, a standby collector, a Ray worker and a Tailscale sidecar. Cassandra holds all shared state, so the agents keep no state that is lost when a container dies.

![Deployment of one node](../report/artifacts/out/report/deployment.svg)

Each agent runs the same cycle on its own zones:

```mermaid
flowchart LR
    A[Read live status and forecast at QUORUM] --> B[Min-cost flow plans the zone's truck moves]
    B --> C[Store the plan]
    C --> D{Model answers in time and within budget?}
    D -- yes --> E[Model keeps, drops or reorders moves, with reasons]
    D -- no --> F[Solver's order stands, marked rules]
    C --> G[Post calls for stations still short]
    G --> H[Other zones bid]
    H --> I{Model picks a bidder in time?}
    I -- yes --> J[Award by lightweight transaction]
    I -- no --> K[Nearest bid wins] --> J
```

## Agents at scale

### Agents act on the data instead of only showing it

**Chosen.** Dispatch agents that read live station status and forecasts, plan truck moves every cycle, trade moves between zones and investigate odd stations.

**Alternative.** A dashboard that ranks stations at risk and leaves the planning to a person.

**Why not the alternative.** A dashboard shows where the problem is but does nothing about it, and it puts no load on the cluster worth distributing. Agents turn the system into a multi-agent workload whose shared memory (plans, calls, bids, leases and anomaly findings) lives in replicated Cassandra tables. That makes the four features matter: the agents need their state sharded, replicated and still available when nodes fail.

**Evidence.** Design. The measurements are under each feature below.

### Shared memory in the database, not messages between agents

**Chosen.** Agents coordinate only through Cassandra tables: `agent_leases` for who owns what, `dispatch_tenders` for calls, bids and awards, and `dispatch_plans` for plans.

**Alternative.** Agents send messages to each other directly, or through a broker.

**Why not the alternative.** Direct messages need each agent to know the others' addresses and to be up when a message is sent. A broker would be one more system to replicate and keep available. The database is already replicated three times and readable at `QUORUM`, so a message (a call or a bid) survives the sender dying and is read by whichever agent holds the zone next.

**Evidence.** Measured: three agents posted 283 calls, made 187 bids and awarded 105 calls in 2.5 minutes, through the table alone.

## Sharding

### The data is partitioned by station and day

**Chosen.** Time-series tables use the station and the local day as the partition key, such as `PRIMARY KEY ((station_id, day), ...)` in `cassandra/schema.cql:18,40`. Cassandra hashes the key to a token on its ring, and the next three nodes clockwise hold the copies.

**Alternative.** The usual choices would be one partition per station or one per day.

**Why not the alternative.** One partition per station grows without limit as status updates arrive. One per day sends every write of that day to the same three nodes, so one set of nodes takes all the load while the others idle. Station and day spreads the writes over the whole ring and keeps each partition to one station's day, which is also what the board and agents read in one request.

**Published.** Consistent hashing (Karger et al., 1997), as used by Dynamo (DeCandia et al., 2007), which Cassandra's ring follows.

**Evidence.** Measured: the Cluster View's replicas for four station-days matched `nodetool getendpoints` in order, and two station-days land on different sets of three nodes.

![Sharding](../report/artifacts/out/report/sharding.svg)

### The agents' work is sharded too: zones and suspects

**Chosen.** The city is split into 9 zones, groups of neighbouring arrondissements. Each zone, and each anomaly suspect, is claimed by one agent with its own lease, so the work spreads over all agents.

**Alternative.** One central planner for the whole city, or one master that hands out work.

**Why not the alternative.** A central planner is a single point of failure and a bottleneck: its node dying stops all planning, and adding nodes adds no planning capacity. With per-zone leases, every agent plans a share, a dead agent's share moves on its own, and a new agent takes a share.

**Evidence.** Measured, for suspects (`results/task-5/sharding-20261201T143300Z.json`): 1 agent decided 8 suspects in 54.4 s, 2 agents in 30.3 s, and 4 agents decided 7 in 5.0 s, with no suspect handled twice.

**Not proven yet.** Whether one central planner would make better plans. Zones cost something: in the replay, 432 of the agents' moves were dropped because the origin zone had no free truck.

## Replication

### Three copies, read and written at QUORUM

**Chosen.** Replication factor 3 (`cassandra/schema.cql:5`). Reads and writes use `QUORUM`, 2 of 3 replicas.

**Alternatives.** `ONE`, or `ALL`.

**Why not the alternatives.** At `ONE`, a read can reach a replica that missed the latest write, so the board and agents could act on old state. At `ALL`, one replica down blocks every request, so the system has no fault tolerance at all. With `QUORUM`, any 2 replicas written and any 2 read out of 3 always share one, so a read returns the latest write while one replica is down.

**Published.** The quorum condition R + W > N, from Dynamo.

**Evidence.** Measured: `TRACING ON` showed a `QUORUM` read using the coordinator's replica plus one digest, 2 of 3. `QUORUM` write p50 was 17 ms and read p50 22 ms (`results/task-2/consistency-benchmark-20261113T202754Z.json`).

![Quorum write](../report/artifacts/out/report/replication-write.svg)

![Quorum read](../report/artifacts/out/report/replication-read.svg)

### Fall back to ONE, and say so

**Chosen.** When a `QUORUM` read fails, the board and agents retry at `ONE` and mark the data and plans as possibly stale.

**Alternative.** Fail the request, or silently read at `ONE`.

**Why not the alternative.** Failing leaves crews with a blank board during a two-node outage, when they need it most. Reading at `ONE` silently hides that the data may be old. The marker keeps the system available and honest about consistency.

**Evidence.** Measured: with two nodes stopped, 1,117 of 2,227 `QUORUM` reads failed with `Unavailable`, the board switched to `ONE` with the stale marker, and returned to `QUORUM` once both nodes were back.

**Not proven yet.** That no `QUORUM` read fails while node 5 leaves.

## Fault tolerance

### Leases with a timeout, claimed by Paxos

**Chosen.** A zone, a suspect or the collector role is claimed with a lightweight transaction, `INSERT ... IF NOT EXISTS USING TTL`, which runs Paxos. The holder renews it every cycle. The zone lease lasts 30 s (`dispatch-agents/src/bixi_dispatch_agents/settings.py:156`).

**Alternatives.** Heartbeats with a failure detector that reassigns work, or plain writes without a transaction.

**Why not the alternatives.** A plain write lets two agents claim the same zone at once, both believing they won. A failure detector needs someone to run it, which is another single point. A lease with a TTL needs no detector: if the holder stops renewing, the lease expires and anyone can claim it, and Paxos makes sure only one claim wins. Without a quorum no one can claim, which chooses safety over availability.

**Published.** Leases (Gray and Cheriton, 1989). Paxos (Lamport, 2001).

**Evidence.** Measured:

- After `docker kill` of an agent, the others took its zones 28.7 s later, within the 30 s TTL. On real devices over Tailscale, at home, a zone moved to another node's agent in 17.3 s.
- With two Cassandra nodes stopped, no one could claim a zone, so no two agents could plan the same zone. All 9 zones were held again 4 s after both nodes were back.

![Lease failover](../report/artifacts/out/report/lease-failover.svg)

### One elected collector

**Chosen.** One node holds `role:collector` and polls BIXI. Every other node is a standby.

**Alternative.** Every node polls BIXI.

**Why not the alternative.** Several pollers would store every snapshot more than once, multiply the requests to BIXI's servers and split the recording between nodes.

**Evidence.** Measured: after a kill, another node took the role 29 s later and resumed right after the last stored snapshot.

### A model failure never stops planning

**Chosen.** The solver's plan is stored before any model is asked. Every model call goes through a timeout, a schema check, a token budget, daily cost caps ($1 per agent, $3 per cluster) and a breaker. On any failure the rules decide.

**Alternative.** Plan with the model, or wait for its answer.

**Why not the alternative.** A hosted model is a remote dependency that can be slow, down, wrong or expensive. If planning waited on it, a model outage would become a dispatch outage.

**Evidence.** Measured: stopping the local model dropped it from the registry within about 10 s, and the next cycle used the rules. The guardrails are checked in unit tests only.

![Fault tolerance](../report/artifacts/out/report/fault-tolerance.svg)

### Ray's head stays pinned

**Chosen.** Ray runs only the batch jobs (loading and training), and its head stays on node 1 with no election.

**Alternative.** Elect a new Ray head when it fails.

**Why not the alternative.** Recovering a head needs Ray's GCS fault tolerance with an external Redis, which becomes the next single point unless it is replicated too, and every worker would need restarting against the new address. The live path (collector, Cassandra, boards, agents, contract net) never uses Ray, so losing node 1 stops only batch jobs. Both jobs can be rerun safely.

**Evidence.** Measured: killing a Ray worker during training caused one retry, raised that step from 53 s to 111 s, and gave identical accuracy.

## Horizontal scaling

### Every node is the same

**Chosen.** One node definition, run once per node, on any machine.

**Alternative.** Special machines for special roles, such as a model host or a service host.

**Why not the alternative.** A special machine is a single point of failure and cannot be scaled by adding another. With identical nodes, scaling out means starting one more, and any node can leave.

**Evidence.** Measured: on one device, a fifth node joined in about 108 s, streaming about 120 MiB in 19 s, and each node's share fell from about 75% to 60%. Leaving took 72 s. On real devices over Tailscale, at home, node 2 joined in about 70 s.

![Scaling](../report/artifacts/out/report/scaling.svg)

### Only aggregates on the demo ring

**Chosen.** Keep the hourly counts, demand and flows on the five-node ring, and drop the 18 million trip rows.

**Alternative.** Keep every trip row.

**Why not the alternative.** A leaving node streams its data to the others, so its size sets how long the leave takes. The trip rows were most of each node's data, and the live system (boards, agents, training) needs only the aggregates.

**Evidence.** Measured: each node shrank from about 460 to 600 MiB to about 90 to 120 MiB.

**Cost.** The replay scorer needs the trip rows, so new replays run on the one-device cluster or reload one day.

### Contract net instead of a coordinator

**Chosen.** A zone that is still short posts a call, other zones bid, and the poster awards one bid with a lightweight transaction.

**Alternative.** A coordinator that assigns moves between zones.

**Why not the alternative.** A coordinator would be a single point of failure and a bottleneck that grows with the number of zones. With contract net, adding agents adds bidders, and the transaction means two zones cannot both win.

**Published.** The Contract Net Protocol (Smith, 1980).

**Evidence.** Measured: 283 calls, 187 bids and 105 awards in 2.5 minutes with three agents and no coordinator.

**Not proven yet.** Distances are straight lines, so some awarded moves cross the river.

### Nodes on a Tailscale overlay

**Chosen.** Each node joins the tailnet through its own sidecar (`cluster/tailnet.yml`).

**Alternative.** The plain LAN, or router port-forwards.

**Why not the alternative.** The demo spans home and school networks, and school Wi-Fi may block traffic between devices. Two nodes on one machine also need their own addresses. Port-forwards would expose the nodes to the internet.

**Evidence.** Measured: three nodes `UN` on real devices at home.

**Not proven yet.** On the school network.

## The BIXI simulation and forecast

### Success is measured as lost demand

**Chosen.** The replay counts failed trips (a rental at an empty station or a return to a full one), and the minutes stations spend empty or full.

**Alternative.** Count bikes moved, or truck moves made.

**Why not the alternative.** Moving bikes is a cost, not a result. What riders feel is a station with no bike or no dock.

**Published.** Silva, Aloise and Jena (Omega, 2024) evaluate rebalancing on BIXI by estimated lost demand, against an emulation of BIXI's priority scheme, and report 35% (2019) to 65% (2020) less. Barabonkov et al. (2020) also use lost demand in their rebalancing simulator.

### The replay uses real trips

**Chosen.** Replay 06:00 to 10:00 on Thursday 27 August 2026, the busiest August weekday morning, minute by minute: 29,401 real trips over 1,111 stations.

**Alternative.** Generate synthetic demand.

**Why not the alternative.** Synthetic demand reflects our own assumptions, so a policy tuned to it can look good for the wrong reason. Real trips carry the real rush-hour pattern.

**Assumptions, not sourced.** Each zone has 2 trucks of 20 bikes, plans every 10 minutes, and a move takes 10 minutes plus the straight-line distance at 20 km/h. A station is at risk below 3 bikes or 3 docks. These are our estimates, not BIXI's figures.

**Limits.** Trips do not record starting counts or BIXI's own truck moves, so every station starts from a recorded snapshot from 11 November and counts drift. Riders who find a station empty or full are counted once and not sent elsewhere.

**Evidence.** Measured (`results/task-5/replay-score-20261130T184134Z.json`):

|Policy|Empty station-minutes|Full station-minutes|Failed trips|Bikes moved|
|-|-|-|-|-|
|Doing nothing|32,882|4,610|3,772|0|
|Greedy: fix the most urgent station now (empty or full)|26,829 (18.4% fewer)|3,879 (15.9% fewer)|3,579 (5.1% fewer)|604|
|Agents, solver only, no model|30,335 (7.7% fewer)|3,860 (16.3% fewer)|3,516 (6.8% fewer)|891|

**Not proven yet.** One morning and one run. Greedy beats the agents on empty minutes. The agents row uses no language model, so the model's effect on outcomes has not been measured.

### A min-cost flow solver plans the moves

**Chosen.** Each zone's moves come from a min-cost flow over its surplus and deficit stations, within its trucks' capacity (`dispatch-agents/src/bixi_dispatch_agents/services/move_planner.py:104`).

**Alternative.** Let a language model plan, or use a greedy rule.

**Why not the alternatives.** A language model can propose moves that break truck capacity or distance, gives different answers each time, and depends on the network. A greedy rule fixes one station at a time without weighing the whole zone. The solver gives an optimized set of moves that respects the limits by construction, typically in 0.4 s per zone, and the same way every time.

**Published.** Rebalancing is treated as an optimization problem in the literature. O'Mahony and Shmoys (AAAI 2015) built optimization models for Citi Bike in New York, which Citi Bike used.

### The model reviews moves, it never adds them

**Chosen.** After the plan is stored, a hosted model may keep, drop or reorder the zone's moves and give a reason for each (`services/plan_reviewer.py`). For trades, it picks among the zones that bid, with the nearest bid as the fallback (`services/trade_awards.py`).

**Alternative.** Let the model write its own moves or awards.

**Why not the alternative.** Restricting it to moves and bids that already passed the solver's and the protocol's checks means it cannot create an impossible move. Its value is weighing context and explaining a choice in words.

**Not proven yet.** Both are checked in unit tests only. Whether either improves outcomes over the solver alone has not been measured.

### A hosted model: Gemini 3.5 Flash Lite

**Chosen.** Gemini 3.5 Flash Lite through OpenRouter, tried before any local model.

**Alternative.** A local model on each node, or a larger hosted model.

**Why not the alternatives.** A local model needs about 2 GB beyond the node, which only the PC has spare. A larger model costs more tokens and time per call.

**Evidence.** Measured on the same 8 suspects (`results/task-5/model-compare-20261201T141503Z.json`):

|Model|p50 latency|Seconds per suspect|Tokens per suspect|
|-|-|-|-|
|Gemini 3.5 Flash Lite|1.0 s|2.8|2,010|
|Claude Haiku 5.5|2.0 s|6.6|5,039|
|GLM 5.3 Flash|2.3 s|22.2|5,564|
|GPT-6 Luna|2.6 s|5.3|2,526|
|Qwen 3.8 Flash|4.2 s|20.4|5,677|

**Not proven yet.** Accuracy. The models were only compared with each other, which cannot say which is right.

### One shared forecasting model

**Chosen.** One LightGBM model for all stations, with the station as an input and a Poisson loss, trained across the Ray workers with the rows split between them.

**Alternatives.** Each station's weekday-and-hour average, or one model per station.

**Why not the alternatives.** The average cannot learn effects that cut across stations or seasons. One model per station sees only that station's history, and a thousand models are slow to train and store. A shared model learns from all stations at once, and its training spreads over the cluster.

**Published.** Martins Silva et al. (CIRRELT-2022-16) forecast hourly per-station BIXI demand with a gradient-boosted tree, building on Hulot et al. (2018).

**Evidence.** Measured on August 2026, a month training never saw (`results/task-3/training-20261130T183308Z.json`), in trips per station per hour:

|Target|LightGBM MAE|Average MAE|LightGBM RMSE|Average RMSE|
|-|-|-|-|-|
|Departures|1.466|1.550|2.746|3.129|
|Arrivals|1.441|1.536|2.698|3.118|

The run across devices (`training-20261202T222735Z.json`) is within 0.01 of these.

### A time-based split, so the forecast cannot leak

**Chosen.** Train on 1 January 2025 to 31 July 2026, and test on August 2026, in Montreal time.

**Alternative.** A random split of hours, the common mistake.

**Why not the alternative.** With a random split, the model trains on hours on both sides of each test hour, so it sees the future it is meant to predict.

**Published.** Martins Silva et al. (CIRRELT-2022-16) also train on earlier months and test on a later July and August.

The evidence:

- The inputs are the station, weekday, hour, day of year and the station's average for that weekday and hour, with no recent counts (`forecasting/src/bixi_forecasting/services/feature_building.py:15-22`).
- The averages and each station's season use training hours only (`services/group_processing.py:50-62`).
- A unit test changes the August counts and checks that no training or test row changes (`forecasting/tests/test_group_processing.py:54`).
- The parameters and the 200 rounds are fixed, with no tuning or early stopping on August.
- The replay's 4,324 station-hour forecasts all came from the model trained to 31 July.
- In the replay, a policy sees only current counts and moves on their way, never future trips (`dispatch-agents/src/bixi_dispatch_agents/services/replay_simulator.py:154-176`).

**Limits.** The run keeps whichever of LightGBM or the average scored better on August, then reports that score, a small bias with two fixed options. The comment at `cassandra/schema.cql:80` wrongly says `station_hourly_demand`, which includes August, is a model input. The code does not use it as one.

## How AI was used to build this

**Chosen.** Claude Code and Codex drafted most of the code, tests, docs and figures. 78 of the 111 commits on `main` carry a Claude co-author line.

**Alternative.** Write everything by hand, or let the tools ship changes on their own.

**Why not the alternatives.** Writing by hand costs time the team spent on design and testing instead. Letting the tools ship alone would leave no one accountable for what merges or runs. So the tools work inside rules in `AGENTS.md`:

- No commit or push unless asked, no secrets, and no workflow runs.
- A plan request gets a plan only. Nothing is built until a person says build.
- The session that builds a change never approves it. A separate Reviewer checks every claim against code or data and renders every figure.
- Since late November, every change went issue, branch, pull request. Of 59 merged pull requests, 58 were merged from Roberto's account and 1 from a teammate's. Agents are not allowed to merge.
- Nothing changes on the real machines without a go-ahead Roberto types himself.

People made the design decisions, recorded with name and date in `CLAUDE.md`: keeping only aggregates on the ring, starting with all five nodes and having node 5 leave live, and the device layout.

**Limits.** The Reviewer rule dates from 3 December, and #102 and #105 merged with their review still pending. Before 28 November, 38 commits went to `main` without a pull request.

## What would prove the rest

|#|Check|What it shows|Effort|
|-|-|-|-|
|1|Save `/api/ai` from one board after an hour of running|Real fallback rate, latency and cost per hour|15 min|
|2|Run the replay with `REPLAY_PLAN_REVIEW=true`|Solver alone against solver plus the model's review, on the same morning|1 to 2 h|
|3|Add the model's bid picks to the replay|Model's pick against the nearest bid|About 1 h plus a run|
|4|Replay five more weekday mornings|Whether the result holds beyond one day|1 to 2 h|
|5|Hand-check 20 to 30 anomaly verdicts|Precision with the model and with the rules alone|1 to 2 h|
|6|Run one central planner in the replay|What splitting into zones costs|1 to 2 h|
|7|Fix the comment at `cassandra/schema.cql:80`|Removes a line that reads like leakage|5 min|
|8|Check anomaly verdicts against what BIXI later reported (not installed, not renting, or an alert)|An outside answer key|About 2 h|
|9|Add a BIXI-style priority rule to the replay, after Silva et al. (2024)|A baseline from published work instead of our own|2 to 3 h|

## References

- DeCandia et al. Dynamo: Amazon's Highly Available Key-value Store. SOSP 2007.
- Karger et al. Consistent Hashing and Random Trees. STOC 1997.
- Lamport. Paxos Made Simple. 2001.
- Gray and Cheriton. Leases: An Efficient Fault-Tolerant Mechanism for Distributed File Cache Consistency. SOSP 1989.
- Smith. The Contract Net Protocol. IEEE Transactions on Computers, 1980.
- O'Mahony and Shmoys. [Data Analysis and Optimization for (Citi)Bike Sharing](https://ojs.aaai.org/index.php/AAAI/article/download/9245/9104). AAAI 2015.
- Silva, Aloise and Jena. [Data-driven prioritization strategies for inventory rebalancing in bike-sharing systems](https://publications.polymtl.ca/58805/1/2024_Silva_Data-Driven_Prioritization_Strategies_Inventory_Rebalancing.pdf). Omega 129, 2024.
- Martins Silva, Aloise and Jena. [CIRRELT-2022-16](https://www.cirrelt.ca/documentstravail/cirrelt-2022-16.pdf). 2022.
- Barabonkov et al. [Simulating and Evaluating Rebalancing Strategies for Dockless Bike-Sharing Systems](https://arxiv.org/pdf/2004.11565). arXiv, 2020.
- Kingsbury. [Jepsen: Cassandra](https://aphyr.com/posts/294-jepsen-cassandra). Tested Cassandra 2.0-era lightweight transactions, not the 5.0.9 we run.
