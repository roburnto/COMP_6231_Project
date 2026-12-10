# How the project works

What the project is, how its parts fit together and what each claim rests on. It is the one place to read before the talk, the demo or the report. It does not repeat the wording for AI use (`docs/ai-usage.md`), the reasoning and evidence behind each choice (`report/design-decisions/design-decisions.tex`), the tasks and measurements (`CLAUDE.md`) or the commands to run things (`README.md`). Every diagram is Mermaid.

## What it is

A live dispatch system for BIXI Montréal, the city's bike-share. Some stations run out of bikes and others out of free docks, and a few trucks rebalance them. The system reads every station's state from BIXI's public feed every 10 seconds, forecasts demand from two years of trips, and runs dispatch agents that plan truck moves before a station fails.

The agents are the story. The four course features are what keep them running:

|Feature|What it means here|
|-|-|
|Sharding|Cassandra hashes each key, such as a station and a day, to a place on a ring, so different keys live on different sets of nodes|
|Horizontal scaling|A node joins or leaves the running ring, and every other node's share of the data changes|
|Replication|Every row has 3 copies, and reads and writes at `QUORUM` need 2, so a read sees the latest write|
|Fault tolerance|One node down changes nothing. Two down fail some `QUORUM` reads, so readers fall back to `ONE` and say their data may be stale|

The dispatch agents are not a fifth feature. They are the application that uses the four, and they put real load on them: their memory, plans, bids and claims all live in the replicated store.

## Terms

The words "agent" and "AI" are easy to blur, so this project uses them in one way.

|Term|Meaning here|
|-|-|
|Dispatch agent|An autonomous software process, one per node, in the multi-agent-system sense. It holds leases on zones, plans truck moves with a solver, trades with the other agents by contract net, and keeps all its state in Cassandra. It is not a language model, and its planning needs none|
|Solver|The min-cost flow planner and the truck router inside a dispatch agent. Plain optimisation, no learning|
|Forecast model|A LightGBM gradient-boosted model, trained across the Ray workers on trip history, that predicts each station's demand. It is machine learning but not a language model|
|The model|The hosted language model (Gemini 3.5 Flash Lite through OpenRouter by default, or an optional local one). A dispatch agent may ask it to advise: review a plan, pick a trade winner or a lender, size a bid, choose how early a zone acts on an event, and investigate a suspect station. It never plans alone, and every role has a rule fallback|
|Model investigation|The one place the model runs a loop of tool calls, which is an LLM agent in the common sense of the word. It checks a suspect station with read-only tools and reports a verdict|
|AI|Used for the forecast model and the model. The dispatch agents are not called AI agents, because most of what they decide is made by the solver and the rules|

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

The same guardrails wrap all six: a timeout, a schema check on the answer, a per-minute token budget, daily cost caps of $1 per agent and $3 for the cluster, and a breaker that hands every decision to the rules after repeated failures (`services/guarded_chat_model.py`, `services/ai_budget.py`, `services/ai_queue.py`). Only the investigation is a loop of tool calls. The other five are one question with a fixed answer shape, run off the planning loop. Two more files use the model only for evaluation and write nothing live: `services/model_comparison.py` (the model comparison) and `services/anomaly_judge.py` (scoring verdicts against BIXI's own later flags).

## The pieces on one node

Every node runs the same containers, defined once in `cluster/node.yml`. There is no master and no separate service host.

```mermaid
flowchart LR
    subgraph NODE["One node (same on every node)"]
        CAS[("Cassandra<br/>one ring, 3 copies")]
        COL["Collector<br/>polls the feeds<br/>only the elected one is active"]
        AGT["Dispatch agent<br/>claims zones and suspects"]
        BRD["Dispatch board<br/>/, /cluster, /agents, /demo"]
        RAY["Ray worker<br/>batch jobs"]
        CTL["Node control<br/>demo buttons, optional"]
    end
    GBFS(["Station data feeds"])
    LLM(["Hosted model API"])
    GBFS --> COL
    COL -- "writes at QUORUM" --> CAS
    AGT <-- "reads and writes at QUORUM" --> CAS
    BRD -- "reads at QUORUM, else ONE" --> CAS
    AGT -. "reviews, picks, explains" .-> LLM
    CTL -. "starts and stops this node's containers" .-> CAS
    RAY -. "batch jobs write aggregates" .-> CAS
```

Services are roles that announce themselves in `node_registry` and are placed by what they need:

|Role|Placement|Why|
|-|-|-|
|Cassandra, Ray workers, boards|Active on every node|Peer to peer, or read only, so any node's address works|
|Zones and anomaly suspects|One lease each, spread over every agent|No planning master, and a dead agent loses only its share|
|Collector (`role:collector`)|One elected holder, a standby on every node|Two pollers would write every snapshot twice|
|Schema init and Ray head|Pinned to one node, no election|Known limit: the head has no failover, but nothing live uses Ray|

The code reads only `CASSANDRA_CONTACT_POINTS`, `RAY_ADDRESS` and `TRIP_DATA_DIR`, so it never knows whether the nodes share a machine.

## Where it runs

The demo on 14 December runs five nodes on three machines: nodes 1, 2 and 5 in Docker Desktop on the PC, node 3 in a VM on the Proxmox server, and node 4 in Docker on the laptop. An overlay network (Tailscale) joins them, and each node has its own address through a sidecar.

```mermaid
flowchart TB
    subgraph A["Host A: container engine"]
        N1["Node 1<br/>seed, Ray head"]
        N2["Node 2"]
        N5["Node 5<br/>offers Join and Leave"]
    end
    subgraph B["Host B: container engine"]
        N4["Node 4"]
    end
    subgraph C["Host C: VM with a container engine"]
        N3["Node 3"]
    end
    NET{{"Overlay network, one address per node"}}
    N1 --- NET
    N2 --- NET
    N5 --- NET
    N3 --- NET
    N4 --- NET
```

All five are in the ring before the talk. Node 5 leaves live during the demo and node 3 stays in. Which node leaves does not matter to the design: the node that offers Leave is the one started with `CONTROL_ALLOW_LEAVE=true`, which is node 5 in our deployment.

## Data and how it flows

Two sources feed the cluster. The tables are all in `cassandra/schema.cql`, and the keyspace has replication factor 3.

```mermaid
flowchart LR
    CSV["2 trip CSVs<br/>4.66 GB, 23.75 M trips"] --> PIPE["Ray pipeline<br/>map per chunk, reduce per station group"]
    PIPE --> AGG[("Aggregates<br/>hourly counts and demand<br/>station-pair flows")]
    AGG --> FC["Forecasting<br/>LightGBM trained across the Ray workers"]
    FC --> FT[("station_demand_forecast")]
    FEED["5 GBFS feeds<br/>every 10 s"] --> COLL["Elected collector"]
    COLL --> LIVE[("station_status_latest<br/>station_status_history")]
    LIVE --> BOARD["Board: stations at risk"]
    FT --> BOARD
    LIVE --> AG["Agents"]
    FT --> AG
    AGG --> AG
    AG --> MEM[("Agents' shared memory<br/>dispatch_plans, dispatch_tenders<br/>agent_leases, station_anomalies<br/>truck_loans, agent_ai_metrics")]
    MEM --> BOARD
```

- The pipeline splits each CSV at line boundaries, cleans rows, adds IDs and durations, matches trip endpoints to stations by name and then within 100 m, and writes final counts once, so a rerun cannot double count. It matched 95.7% of 2026 and 90.9% of 2025 endpoints.
- The ring holds only the aggregates (hourly counts, demand, station-pair flows, forecasts), not the raw trip rows, which keeps each node near 90 to 120 MiB. The replay needs the trip rows, so evaluation runs load them on their own cluster, and the tailnet ring does not hold them.
- On a one-device check on 13 November, the forecast model beat the weekday-and-hour average on August 2026: MAE 1.466 against 1.550 for departures and 1.439 against 1.534 for arrivals. Forecasts exist only for the hours the last forecasting run covered, so they are retrained before a demo.
- The live feed lists only the stations BIXI keeps in winter, so the December map shows fewer than the 1,113 of the full season.

## How the four features work

Sharding and scaling:

- A row's partition key is hashed to a token. The node that owns the token holds the row, and the next two nodes on the ring hold the other two copies. Any node can coordinate a request.
- With N nodes, each holds about 3/N of the data: 60% with five, 75% with four. A node that joins takes token ranges and streams their data from the current owners, and a node that leaves streams its ranges to their new owners. Nothing else restarts.
- The agents shard their work the same way. Each zone and each anomaly suspect has its own lease, so the work spreads over the agents with no master.

Replication and fault tolerance:

```mermaid
stateDiagram-v2
    direction LR
    state "Reader" as R {
        [*] --> Q
        Q: QUORUM, fresh data
        O: ONE, marked stale, no trades
        Q --> O: a QUORUM read fails (fewer than 2 replicas)
        O --> Q: a QUORUM read works again
    }
    state "Zone lease" as L {
        [*] --> Free
        Free --> Held: claim by lightweight transaction (needs quorum)
        Held --> Held: renewed every cycle
        Held --> Free: TTL of 30 s runs out
    }
```

- Every row has 3 copies. A write goes to all three and succeeds on 2 acknowledgements, and a read asks 2. Since 2 + 2 > 3, a `QUORUM` read overlaps the last `QUORUM` write.
- With one node down, every key still has 2 copies, so `QUORUM` holds and nothing visible changes. With two of four nodes down, a key loses 2 copies half the time, so some reads fail: 1,117 of 2,227 on the one-device cluster. The board then reads at `ONE` and marks its output stale, and the agents label their plans stale and stop trading.
- A lease claim is a Paxos lightweight transaction, so without quorum nobody can claim. A zone may go unplanned for a while but is never planned by two agents, which favours safety over availability. That is why the demo kills an agent while only one node is down.
- When nodes return, Cassandra replays the writes they missed (hinted handoff) and readers go back to `QUORUM`. The demo checks that the updates written during the outage are present.

## How the agents work

Each agent holds some of the nine zones, which are groups of arrondissements. Every 10 seconds it runs this cycle on the zones it holds. The plan is stored before any model is asked, so the model can only refine a plan that already exists.

```mermaid
flowchart TD
    A["Read status and forecast<br/>at QUORUM, else ONE marked stale"] --> B["Solver plans truck moves<br/>min-cost flow, within truck capacity"]
    B --> C["Router gives moves to trucks<br/>up to 3 chained stops per truck"]
    C --> D["Store the plan at QUORUM"]
    D --> E{"Model answers<br/>in time?"}
    E -- yes --> F["Keep, drop or reorder moves<br/>with a reason for each"]
    E -- "no, late or cost cap hit" --> G["Solver's order stands"]
    D --> H["Zone still short: post a call"]
    H --> I["Other zones bid from a spare station"]
    I --> J{"Model picks a bid<br/>in time?"}
    J -- yes --> K["Model's pick, with a reason"]
    J -- no --> L["Nearest bid wins"]
    K --> M["Award by lightweight transaction"]
    L --> M
```

- Planning never depends on the model, and nothing waits for it. Every model role has a rule fallback.
- Zones trade by contract net, with no coordinator, through `dispatch_tenders`: a call, bids, then an award. The model chooses which bid wins and writes a reason, and the nearest bid wins when it does not answer. The award is a lightweight transaction (`IF posted_by = ? AND awarded_to = null`), which is Paxos, so it only guarantees that one award succeeds, and the model does not do that.
- Zones also lend trucks for an hour, claimed by a lightweight transaction in `truck_loans`, and act on events and demand surges as zone anomalies. These and truck chaining are on by default live.
- The anomaly agent takes up to 3 suspect stations per cycle, one lease each. A model investigates each with read-only tools and writes a verdict to `station_anomalies`. With no model it reports the rules' verdict alone.
- Every model call has a timeout, a schema check, a token budget, daily cost caps of $1 per agent and $3 per cluster, and a breaker. The default model is Gemini 3.5 Flash Lite through OpenRouter, and a local model through Ollama is optional.

```mermaid
sequenceDiagram
    participant Z1 as Zone A agent
    participant T as dispatch_tenders (Cassandra)
    participant Z2 as Zone B agent
    participant M as Model
    Z1->>T: post call for a station still short
    Z2->>T: bid from a spare station
    Z1->>M: bids, pick one with a reason
    alt answers in time
        M-->>Z1: chosen bid and reason
    else fails, late or capped
        Z1->>Z1: nearest bid
    end
    Z1->>T: award, IF awarded_to = null
    T-->>Z2: both zones store the move
```

## What the results show

The numbers come from replays of real trips on a separate four-node evaluation cluster on one PC, not from the five-node ring. `docs/ai-usage.md` has the wording to use, and `report/design-decisions/design-decisions.tex` has the evidence.

|Over 20 replayed windows, against doing nothing|Fewer failed trips|
|-|-|
|5 August mornings|4.1% with agents, 5.3% with truck loans|
|5 afternoons, 3 of them event days|13.3% with agents, 14.4% with truck loans|
|10 fireworks nights|11.3% with agents, 12.7% with truck loans|

- The agents are not clearly different from a greedy rule on failed trips, since the paired 95% interval includes zero in every group. They beat an emulation of BIXI's own priority rule on mornings and nights, but not clearly on afternoons.
- Both baselines leave fewer empty-station minutes than the agents in every group. Truck loans decided by rules are the one addition that cut failed trips in every group, narrowly on afternoons.
- The model ran without a failure, but its effect on outcomes is too small to measure with the windows we ran: about 1% fewer failed trips over 3 mornings. The cost cap cut the later model windows to rules.
- Replays start from a November snapshot and drift, because trips do not record starting bike counts or truck moves.
- The 6.8% figure from the 30 November single-morning run is out of date and must not be used.

Not yet run on the real ring: the agents' newest features (chained routes, zone anomalies, truck loans, model bids), the leave under load, and the time of each demo step.

## The demo in one view

The demo at `/demo` has five buttons: the agents, sharding, horizontal scaling, replication and fault tolerance. The leave runs under everything else, so it starts first.

|Time|Step|What happens|
|-|-|-|
|0:00|Leave|Press Leave the cluster on node 5. It streams its data out in about 100 s|
|0:15|The agents|The map, truck moves and one move's reason|
|0:50|Sharding|Two station-days land on two different sets of 3 nodes|
|1:40|Horizontal scaling|Node 5 has left or is leaving, and the other shares grow from 60% to 75%|
|2:10|Replication|`QUORUM` reads and failures counted over the last minute, and why a read sees the latest write|
|2:50|Fault tolerance|Stop one node, kill an agent, stop a second node, then restart in reverse|
|4:30|Recap|One line per feature on the same screen|

Node control refuses a stop while a node joins or leaves, a leave unless every node is up and 3 would remain, and any stop of the seed node's Cassandra or Ray worker. It also keeps at least 2 Cassandra nodes up unless overridden, and the stops in the fault-tolerance step wait until the leave has finished.

## Where to look

|Topic|File|
|-|-|
|Tasks, decisions, measurements|`CLAUDE.md`|
|How AI is used and what to say|`docs/ai-usage.md`|
|Reasoning, alternatives and evidence|`report/design-decisions/design-decisions.tex`|
|Running things|`README.md`|
|Tables|`cassandra/schema.cql`|
|The node definition|`cluster/node.yml`|
|Agents' code|`dispatch-agents/`|
|Run reports|`results/`|
