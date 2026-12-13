# How the project works

What the system is and how its parts fit together, described for any number of identical nodes. It is the one place to read before the talk, the demo or the report. Our own setup is in one short section near the end. It does not repeat the wording for AI use (`docs/ai-usage.md`), the reasoning and evidence behind each choice (`report/design-decisions/design-decisions.tex`), the tasks and measurements (`CLAUDE.md`) or the commands to run things (`README.md`).

Every figure here is a UML diagram kept as PlantUML source in `report/artifacts/uml/report/` and rendered to `report/artifacts/out/report/` (SVG and EPS) and `report/artifacts/out/slides/` (PNG). The report, the deck and this document all use those same files. They name no machine or network product. A few use the store's own terms, such as quorum, and the names of our store and compute system.

## What it is

A live dispatch system for a city bike-share. Some stations run out of bikes and others out of free docks, and a few trucks rebalance them. The system reads every station's state from a public feed every 10 seconds, forecasts demand from trips in 2025 and 2026, and runs dispatch agents that plan truck moves before a station fails.

The agents are the story. Four distributed-systems features keep them running:

|Feature|What it means|Figure|
|-|-|-|
|Sharding|Each key, such as a station and a day, is hashed to a place on a ring, so different keys live on different sets of nodes|`sharding`|
|Horizontal scaling|A node joins or leaves the running cluster, and every other node's share of the data changes|`scaling`, `node-lifecycle`|
|Replication|Every row has 3 copies, and reads and writes at quorum need 2, so a read sees the latest write|`replication-write`, `replication-read`|
|Fault tolerance|One node down changes nothing. Two down fail some quorum reads, so readers fall back to a single replica and say their data may be stale|`fault-tolerance`, `lease-failover`|

The dispatch agents are not a fifth feature. They are the application that uses the four, and they put real load on them: their memory, plans, bids and claims all live in the replicated store.

## Terms

The words "agent" and "AI" are easy to blur, so this project uses them in one way.

|Term|Meaning here|
|-|-|
|Dispatch agent|An autonomous software process, one per node, in the multi-agent-system sense. It holds leases on zones, plans truck moves with a solver, trades with the other agents by contract net, and keeps all its state in the replicated store. It is not a language model, and its planning needs none|
|Solver|The min-cost flow planner and the truck router inside a dispatch agent. Plain optimisation, no learning|
|Forecast model|A gradient-boosted model, trained in parallel on trip history, that predicts each station's demand. It is machine learning but not a language model|
|The model|The hosted language model, or an optional local one. A dispatch agent may ask it to advise. It never plans alone, and every role it has falls back to a rule|
|Model investigation|The one place the model runs a loop of tool calls, which is an LLM agent in the common sense of the word. It checks a suspect station with read-only tools and reports a verdict|
|AI|The forecast model and the model. The dispatch agents are not called AI agents, because most of what they decide is made by the solver and the rules|
|Lease|A claim on a zone, a suspect station or a role, held with a timer and renewed each cycle|
|Quorum, one|The two read and write levels. Quorum needs 2 of the 3 copies. One needs a single copy and may be stale|

The store in our build is Apache Cassandra, the batch compute is Ray, and the model is reached through an OpenAI-compatible API. Nothing in the design depends on those names.

## Components

Every node runs the same components, defined once. There is no master and no separate service host. The data components never call each other. They share tables in the replicated store, which is also the agents' memory.

![Components of one node](../report/artifacts/out/report/component.svg)

Services are roles that each node announces in a registry table, placed by what they need:

|Role|Placement|Why|
|-|-|-|
|Store node, compute worker, board|Active on every node|Peer to peer, or read only, so any node's address works|
|Zones and anomaly suspects|One lease each, spread over every agent|No planning master, and a dead agent loses only its share|
|Feed collector|One elected holder, a standby on every node|Two pollers would write every snapshot twice|
|Schema init and compute head|Pinned to one node, no election|Known limit: the head has no failover, but nothing live uses it|

Application code reads only the store's contact points, the compute head's address and the data directory, so it never knows whether the nodes share a machine.

![Deployment: hosts, container engines and nodes](../report/artifacts/out/report/deployment.svg)

## Data and how it flows

Two sources feed the cluster: the trip history, processed once in batch, and the live feed, polled all the time.

![Batch pipeline for trip history](../report/artifacts/out/report/ingestion.svg)

- The pipeline splits each trip file at line boundaries, cleans rows, adds IDs and durations, matches trip endpoints to stations by name and then within 100 m, and writes final counts once, so a rerun cannot double count. It matched 95.7% of 2026 and 90.9% of 2025 endpoints.
- The forecast model trains across the compute workers on the hourly counts and demand, and writes a forecast per station and hour.
- The elected collector writes each poll of the live feed. The board and the agents read the latest state and the forecast for each station, and the agents write plans, leases, tenders and anomalies back.
- The ring holds only the aggregates (hourly counts, demand, station-pair flows, forecasts), not the raw trip rows, which keeps each node near 90 to 120 MiB. The replay evaluation needs the trip rows, so it loads them on its own cluster.
- On a one-device check on 13 November, the forecast beat the weekday-and-hour average on August 2026: MAE 1.466 against 1.550 for departures and 1.439 against 1.534 for arrivals. Forecasts exist only for the hours the last run covered, so they are retrained before a demo.

## The four features

### Sharding and horizontal scaling

- A row's partition key is hashed to a token. The node that owns the token holds the row, and the next two nodes on the ring hold the other two copies. Any node can coordinate a request.
- With N nodes, each holds about 3/N of the data: about 60% with five and about 75% with four on average (the five-node rehearsal measured 70 to 85% each after the leave).
- A node that joins takes token ranges and streams their data from the current owners. A node that leaves streams its ranges to their new owners. Nothing else restarts.
- The agents shard their work the same way. Each zone and each anomaly suspect has its own lease, so the work spreads over the agents with no master. A joining node's agent starts with the node and claims a fair share of zones.

![Sharding](../report/artifacts/out/report/sharding.svg)

![Scaling out and in](../report/artifacts/out/report/scaling.svg)

### Replication and fault tolerance

- Every row has 3 copies. A write goes to all three and succeeds on 2 acknowledgements, and a read asks 2. Since 2 + 2 > 3, a quorum read overlaps the last quorum write.
- A replica that is down gets a hint, and replays the writes it missed when it returns.
- With one node down, every key still has 2 copies, so quorum holds and nothing visible changes. With two of four nodes down, a key loses 2 copies about half the time, so some reads fail: 1,117 of 2,227 on the one-device cluster. The board then reads a single replica and marks its output stale, and the agents label their plans stale and stop trading.
- A lease claim is a Paxos lightweight transaction, so without quorum nobody can claim. A zone may go unplanned for a while but is never planned by two agents, which favours safety over availability. That is why the demo kills an agent while only one node is down.

![Quorum write](../report/artifacts/out/report/replication-write.svg)

![Quorum read](../report/artifacts/out/report/replication-read.svg)

![Readers and leases under failure](../report/artifacts/out/report/fault-tolerance.svg)

![Lease claim, renewal and takeover](../report/artifacts/out/report/lease-failover.svg)

## State machines

Three things in the system have a life cycle. Each is a UML state machine.

A node moves between joining, normal, leaving, down and recovering. A leave is allowed only when every node is up and at least 3 would remain, and no store stop is allowed while a node joins or leaves.

![Node life cycle](../report/artifacts/out/report/node-lifecycle.svg)

An agent plans while it holds leases, and a lease is free, held or expiring. A dead agent stops renewing, its lease counts down for the 30 s timer and is free again, and another agent claims it.

![Agent and zone lease](../report/artifacts/out/report/zone-lease.svg)

A call for a move between zones is open, deciding, then awarded or expired.

![Call between zones](../report/artifacts/out/report/tender-lifecycle.svg)

Readers have two states too, quorum and one, shown in the fault-tolerance figure above.

## How the agents work

Each agent holds some of the nine zones, which are groups of city districts. Every 10 seconds it runs one cycle on the zones it holds. The solver's plan never waits for the model: the model's review is queued after the plan is stored, and its other answers (how early to act, how much to offer) apply from the next cycle. A zone read at a single replica, and so marked stale, makes no trades or loans.

![One planning cycle](../report/artifacts/out/report/agent-cycle.svg)

- Planning never depends on the model, and nothing waits for it. Every model role has a rule fallback.
- Zones trade by contract net, with no coordinator: a call, bids, then an award. The model chooses which bid wins and writes a reason, and the nearest bid wins when it does not answer. The award is a lightweight transaction, which is Paxos, so it only guarantees at most one award succeeds, never exactly one: a failed award is tried again on the next cycle. The model does not do that.
- Zones also lend trucks for an hour, claimed by a lightweight transaction, and act on events and demand surges. These and truck chaining (up to 3 stops per truck) are on by default live.
- The anomaly part takes up to 3 suspect stations per cycle, one lease each. A model investigates each with read-only tools and writes a verdict. With no model it reports the rules' verdict alone.
- Every model call has a timeout, a schema check, a token budget, daily cost caps of $1 per agent and $3 per cluster, and a breaker that hands decisions to the rules after repeated failures.

![Contract net between two zones](../report/artifacts/out/report/contract-net.svg)

### Everything the model does

The model has six roles and no others live. Each is advice: the solver and the rules write every plan first, and each role has a fallback that runs when the model is off, late, over budget, or gives an answer that fails the schema check. The roles are on by default in the live agents, but only on a node where a hosted model and its key are set. With none set, the rules alone decide. Files are under `dispatch-agents/src/bixi_dispatch_agents/`.

|Role|What the model decides|Rule fallback|Live default|Code|
|-|-|-|-|-|
|Plan review|Keeps, drops or reorders the solver's moves for a zone, and writes a reason per move|The solver's order stands, marked `rules`|On, `PLAN_REVIEW`|`services/plan_reviewer.py`, wired in `__main__.py` `_plan_reviewer`|
|Trade winner|Picks which bid wins a contract-net call, and writes the reason|The nearest bid wins|On whenever a model is set|`services/trade_awards.py`, `services/asker_trade_advisor.py`|
|Bid sizing|How much of each spare station a zone offers to open calls, with a reason|Offers half of each spare|On, `AGENT_BID_ADVICE=model`|`services/asker_bid_advisor.py`, `services/bid_limits.py`|
|Truck lender|Which zone lends a truck to a zone whose stations are left unserved, or declines|The rules choose the lender|On, `AGENT_TRUCK_LOANS=model`|`services/asker_loan_advisor.py`, `services/truck_loans.py`|
|Zone alert|On a known event or a demand surge, how early a zone acts: the risk threshold times 1, 2 or 3|The usual threshold|On, `AGENT_ZONE_ALERTS`|`services/zone_alerts.py`|
|Station investigation|A loop of read-only tool calls that checks one suspect station and reports a verdict with a reason|The rules report the suspect alone|On, tried in the order of `LLM_ORDER`, hosted first|`services/anomaly_investigator.py`|

The same guardrails wrap all six (`services/guarded_chat_model.py`, `services/ai_budget.py`, `services/ai_queue.py`). Only the investigation is a loop of tool calls. The other five are one question with a fixed answer shape, run off the planning loop. Two more files use the model only for evaluation and write nothing live: `services/model_comparison.py` and `services/anomaly_judge.py`.

## What the results show

The numbers come from replays of real trips on a separate four-node evaluation cluster, not from the demo cluster. `docs/ai-usage.md` has the wording to use, and `report/design-decisions/design-decisions.tex` has the evidence.

|Over 20 replayed windows, against doing nothing|Fewer failed trips|
|-|-|
|5 August mornings|4.1% with agents, 5.3% with truck loans|
|5 afternoons, 3 of them event days|13.3% with agents, 14.4% with truck loans|
|10 fireworks nights|11.3% with agents, 12.7% with truck loans|

- The agents are not clearly different from a greedy rule on failed trips, since the paired 95% interval includes zero in every group. They beat an emulation of BIXI's own priority rule on mornings and nights, but not clearly on afternoons.
- Both baselines leave fewer empty-station minutes than the agents in every group. Truck loans decided by rules are the one addition that cut failed trips in every group, narrowly on afternoons.
- The model's requests did not fail, but its effect on outcomes is too small to measure with the windows we ran: about 1% fewer failed trips over 3 mornings. The cost cap cut the later model windows to rules.
- Replays start from a November snapshot and drift, because trips do not record starting bike counts or truck moves.
- The 6.8% figure from the 30 November single-morning run is out of date and must not be used.

Not yet run on the real multi-device cluster: the agents' newest features (chained routes, zone anomalies, truck loans, model bids), the leave under load, and the time of each demo step.

## Our setup

The demo on 14 December runs five nodes on three machines, joined by a private overlay network. Nodes 1, 2 and 5 run in Docker Desktop on one PC, node 3 in a VM on a home server, and node 4 in Docker on a laptop at school. Node 1 is the seed and runs the compute head. Node 5 offers Join and Leave because it is started with `CONTROL_ALLOW_LEAVE=true`. All five are in the ring before the talk, so nothing joins during it, and node 5 leaves live.

The words for each step, and for the talk and the questions, are in `docs/presenting.md`. The demo console at `/demo` has five buttons: the agents, sharding, horizontal scaling, replication and fault tolerance. The leave runs under everything else, so it starts first.

|Time|Step|What happens|
|-|-|-|
|0:00|Leave|Press node 5's switch, then press it again within 5 s to confirm. It reads Leaving, then Left the ring, finishing, then Out of ring. It streams its data out in about 80 s in three rehearsals on the five nodes, and node 5 is out of the ring after about 50 s|
|0:15|The agents|The map, the truck moves and the trades between zones|
|0:35|The model|The plan review, a reason beside each move, and who chose each trade|
|0:53|Sharding|Two station-days land on two different sets of 3 nodes|
|1:40|Horizontal scaling|Node 5 has left or is leaving, and the other shares grow from 60% to about 70 to 85% each|
|2:10|Replication|Quorum reads and failures counted over the last minute, and why a read sees the latest write|
|2:50|Fault tolerance|Stop node 3, kill an agent, stop node 2, then restart in reverse|
|4:30|Recap|One line per feature on the same screen|

Node control refuses a stop while a node joins or leaves, a leave unless every node is up and 3 would remain, and any stop of the seed node's store or compute worker. It also keeps at least 2 store nodes up unless overridden, and the stops in the fault-tolerance step wait until the leave has finished. The live feed lists only the stations BIXI keeps in winter, so the December map shows fewer than the 1,113 of the full season.

## Where to look

|Topic|File|
|-|-|
|Tasks, decisions, measurements|`CLAUDE.md`|
|How AI is used and what to say|`docs/ai-usage.md`|
|The talk, demo and question scripts|`docs/presenting.md`|
|Reasoning, alternatives and evidence|`report/design-decisions/design-decisions.tex`|
|Running things|`README.md`|
|Tables|`cassandra/schema.cql`|
|The node definition|`cluster/node.yml`|
|Agents' code|`dispatch-agents/`|
|Run reports|`results/`|

### Figure files

All sources are PlantUML in `report/artifacts/uml/report/<name>.puml`, rendered with `docker compose -f report/docker-compose.yml run --rm report-uml-renderer`.

|Name|UML type|Shows|
|-|-|-|
|`component`|Component|The components of one node and what they read and write|
|`deployment`|Deployment|Hosts, container engines, optional VM, nodes|
|`ingestion`|Activity|The batch pipeline for trip history|
|`sharding`|Sequence|A key hashed to its three nodes|
|`scaling`|Sequence|A node joining and leaving|
|`replication-write`, `replication-read`|Sequence|Quorum write with a hint, quorum read with repair|
|`fault-tolerance`|State machine|Reader at quorum or one, lease free or held|
|`lease-failover`|Sequence|Claim, renewal and takeover after a holder dies|
|`node-lifecycle`|State machine|Joining, normal, leaving, down, recovering|
|`zone-lease`|State machine|Dispatch agent states and the lease on a zone|
|`tender-lifecycle`|State machine|A call between zones from open to awarded|
|`agent-cycle`|Activity|One planning cycle of a dispatch agent|
|`contract-net`|Sequence|Call, bid, model pick or nearest bid, award|
