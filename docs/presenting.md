# Presenting the project

What to say in the 5-minute talk and the 5-minute demo on 14 December 2026, and how to answer questions. The talk follows the Google Slides deck (https://docs.google.com/presentation/d/1Z6KqHxYx1G10LG34iTUBssG8bOt0wmaYq0lZxnbk2pQ/edit) slide by slide, and the demo follows the guided console at `/demo`. How AI was used, in the system and to build it, is in `docs/ai-usage.md`. What the system is and how its parts fit is in `docs/how-it-works.md`, and the commands to run things are in `README.md`.

Everything below is meant to be said aloud. Where a sentence quotes a number, its source is named in the checks at the end, so a number can be traced before it is spoken.

## Who presents

Each member presents one course feature, in the same order in the talk and the demo. Members were drawn at random on 11 December: Member 1 is Roberto Rodriguez, Member 2 is Mohamed Sanoko, Member 3 is Carlo Aldabi and Member 4 is Abdullah Itani.

|Feature|Talk slide|Demo step|
|-|-|-|
|Sharding|Member 1, slide 8|Member 1|
|Horizontal scaling|Member 2, slide 9|Member 2|
|Replication|Member 3, slide 10|Member 3|
|Fault tolerance|Member 4, slides 11 and 12|Member 4|

## Rules for what is said

- Say "dispatch agent" for the program that plans, and "the model" for the language model that advises it. Never call a dispatch agent an AI agent. The one exception is the model investigating a suspect station, which is a loop of tool calls.
- Say no machine names and nothing about the private network. Say "node 5", never the computer it runs on.
- Lead the results with where the agents did better. Do not say "significant" or "clearly better" for any difference whose paired interval includes zero. Caveats go in answers to questions, not in the talk.
- Do not use the 6.8% figure from the 30 November run, and do not say the results come from the live five-node ring. They come from replays on a separate evaluation cluster.

## The talk

About 281 seconds of speech across 13 slides, which fits 5 minutes with the pauses between members. The spoken words are the same as the speaker notes in the deck. A line in brackets is a stage direction, not spoken.

### Slide 1, title (Member 1, about 10 s)

Hi everyone, we're Team 7, and this is Keeping BIXI Moving.

We keep a bike-share network from running empty or full.

### Slide 2, the problem (Member 1, about 30 s)

At rush hour, a rider arrives at a station only to find no bikes available or no free docks to return one. In either case, we count that as a failed trip.

On a typical August morning, without any truck intervention, around twenty-nine hundred trips fail. We also measure how long stations remain empty, with a total of roughly thirty-five thousand station-minutes without bikes.

[Point at the two cards, the two ways a trip fails, and the two number cards, the two measures.]

If asked: both numbers are the mean of five August mornings, 06:00 to 10:00, replayed from real trips in the 4 December evaluation: 2,891 failed trips and 35,080 empty station-minutes. An empty station-minute is one station with no bikes for one minute, summed over all stations.

### Slide 3, the solution at a glance (Member 1, about 18 s)

So how do we fix that? Real trips and the live feed come in, and a forecast predicts demand.

Dispatch agents, advised by a hosted model, turn that into truck moves, all stored on a ring of identical nodes.

[Point left to right along the data flow, then at the model above the agents and the ring of nodes underneath. The red numbers are the three parts of the talk.]

### Slide 4, data and forecast (Member 4, about 16 s)

Let's start with the data. We have twenty-three point seven five million real trips, which Ray cleans in parallel, while a collector records the live feed.

LightGBM then forecasts demand for each station and hour.

[Point at the top diagram, the Ray cleaning steps, then the lower one, the collector, then the two numbers.]

If asked: the trips are two CSV files of 4.66 GB. The live feed recording is 206 files, 335 MB and about 110 hours, over 12 days from 9 November to 11 December.

### Slide 5, who decides what (Member 2, about 19 s)

Now, the agents. A dispatch agent is a program, one per node, that plans truck moves, holds zones through leases, and trades with other zones by contract net.

The model is a hosted language model that only advises, in six roles.

[Point at the left box, the dispatch agent, and the right box, the model with its six roles.]

### Slide 6, how the model works (Member 2, about 23 s)

On the left, five roles are one question and one answer: the model gets facts, picks a choice, and a rule steps in if it fails.

On the right, investigating a suspect is a loop: the model picks a tool, reads the result, and decides whether to look again.

[Point at the left panel, the advice call, and the right panel, the investigation loop with its four tools.]

If asked: suspects come from rules, such as a stuck report, an alert, or silence while a station should be busy.

### Slide 7, the agents together (Member 3, about 30 s)

There's no central orchestrator. Each agent runs this cycle on its own, and they coordinate only through Cassandra.

A zone is held by one agent through a lease that expires unless renewed. The solver plans, and the model may review.

If the zone is still short, it posts a call, other zones bid, and a Paxos transaction awards it, so at most one wins.

[Point at the top lane, planning, then the bottom lane, trading. The model's steps are the optional branches.]

If asked: the lease lasts thirty seconds and a cycle is ten seconds.

### Slide 8, feature 1, sharding (Member 1, about 23 s)

Now the four features, starting with sharding. Cassandra hashes each station-day to a token on the ring, and the node that owns that token stores it, so each node holds only a slice of the data.

Two station-days usually have different owners. Mohamed shows how the ring changes.

[Follow one write down the diagram: the key is hashed to a token, which also gives the nodes that hold its copies. Replication comes later.]

### Slide 9, feature 2, horizontal scaling (Member 2, about 21 s)

Next, scaling. When a node leaves, it first streams its data out, so each remaining share grows from three over N to three over N minus one.

In the demo one node leaves live, about eighty seconds in our rehearsal. Carlo will explain how reads stay current.

[Point at the join and the leave with their streaming steps, then at the shares and the rehearsed time.]

### Slide 10, feature 3, replication (Member 3, about 25 s)

Now replication, and every row has three copies.

A quorum write waits for two, and a quorum read asks two, so a quorum read always includes the latest write that was confirmed. That costs almost nothing: on one machine, a quorum write takes seventeen milliseconds, against sixteen at one copy. Abdullah shows what breaks.

[Point at a write and a read each touching two of the three replicas, with one replica down.]

### Slide 11, feature 4, fault tolerance (Member 4, about 28 s)

Finally, fault tolerance. With one node down, two copies of every row are still alive, so quorum reads carry on.

With two down, some rows have one copy left. In our four-node test, one thousand one hundred seventeen of two thousand two hundred twenty-seven quorum reads failed. So the board reads from just one copy and marks its data possibly stale.

[Point at the top diagram, a reader surviving a node loss, and the bottom one, the lease handover.]

### Slide 12, node and lease states (Member 4, about 19 s)

A crash is not the same as a leave. A crashed node can't stream its data, so the others keep hints and replay them when it returns.

A lease expires thirty seconds after its holder stops renewing. Carlo shows the results.

[Point at the left state machine, a node, and the right one, a lease.]

### Slide 13, results (Member 3, about 19 s)

So does it work? Yes. Letting zones lend trucks cut the most failed trips in every group: over five percent on mornings, fourteen on afternoons, nearly thirteen on nights. Those loans follow rules, not the model.

Now, the live demo.

[Point at the table: the loans row has the biggest cut in every group. The closing line is the signal to turn Demo mode on, and it is not in the deck's speaker note, so add it there or say it from this script.]

If asked: against greedy, loans are ahead on mornings and nights and level on afternoons, and the agents alone had fewer failed trips on mornings and nights, though the paired intervals include zero. Greedy and BIXI's rule leave fewer empty station-minutes. The model ran without failing, its effect was too small to measure, and the cost cap cut later model windows to rules. In the replays the rules chose the loans, while live the model chooses them by default. The replays ran on a separate evaluation cluster, and the numbers are in `results/task-5`.

## The demo

Five minutes on the console at `/demo`, started the moment slide 13 ends. The setup and the checks before the talk are in the run sheet (https://claude.ai/artifact/JPttrdQy79zKJkBmagWLMZ), and the buttons are explained in the walkthrough of the console. This section holds the words.

Before the talk, with every node in the ring, open the demo page on a board whose node is not stopped in the demo, which is node 1 or node 4. Keep Demo mode off during the talk so a stray click does nothing, and turn it on during the hand-off after slide 13, so the Leave step is only two presses. Presenter notes stay off, because the audience sees this screen.

The clock, from the run sheet and `docs/how-it-works.md`:

|Time|Step|Member|
|-|-|-|
|0:00|Leave node 5|2|
|0:15|The agents at work|3|
|0:35|The model reviews and explains|2|
|0:53|Sharding|1|
|1:40|Horizontal scaling|2|
|2:10|Replication|3|
|2:50|Fault tolerance|4|
|4:30|Recap|1|

### 0:00 Leave node 5 (Member 2)

Click: press node 5's switch in the Ring bar, then press it again within 5 seconds to confirm. It reads Leaving, then Left the ring, finishing, then Out of ring. Node 5 is the only node whose switch works.

Say: All five nodes are in the ring. I'm pressing Leave on node 5. It hands its data to the others, and we keep going while it does.

### 0:15 The agents at work (Member 3)

Click: tab 0 The agents. Press one move in the list, then zoom out.

Say: This is the application the cluster keeps running. One dispatch agent runs on every node, and it is a program, not a language model. The agents share the city's zones between them. The coloured stations are about to run out of bikes or docks, and each line is a truck move one agent has planned.

Watch for: coloured stations, move lines and, zoomed out, one bubble per zone.

### 0:35 The model reviews and explains (Member 2)

Click: nothing.

Say: The solver plans first and saves its plan. Then the model, Gemini, only advises: it reviews each plan, says why each move comes where it does, and picks the winner of each trade. If it fails or is late, the rules carry on, and at most one bid wins each trade.

Watch for: a reason beside each move, moves and trades marked AI or Rule, and who chose each trade. Read one move's reason aloud. If the badges say Rule, the model is unreachable or an agent reached its daily cost cap, and that is the guardrail working, so say so.

### 0:53 Sharding (Member 1)

Click: tab 1 Sharding, then Show where they're stored. The empty boxes use the suggested stations.

Say: Each station's day is hashed to a spot on the ring and stored by its owner, and replication copies it to the next two nodes. These two station-days land on two different sets of three nodes, so no node holds everything.

Watch for: two different sets of three nodes on the ring.

### 1:40 Horizontal scaling (Member 2)

Click: tab 2 Horizontal scaling.

Say: Node 5 hands its data to the others and leaves, and nothing stops. Every other node's share of the data grows from about sixty percent to about seventy-five percent.

Watch for: node 5 leaving with a counter, then four nodes and bigger shares. The leave took about 80 seconds in three rehearsals, and node 5 was out of the ring after about 50 seconds. If it is still running, carry on with replication and start the fault-tolerance step only once the page shows four nodes.

### 2:10 Replication (Member 3)

Click: tab 3 Replication. Point at the counters.

Say: A write goes to all three copies and succeeds on two. A read asks two. Two plus two is more than three, so a quorum read always includes the latest write that was confirmed. These are this board's quorum reads over the last minute, and this is how many of them failed, even while a node was leaving.

Watch for: thousands of quorum reads and the failed count. In the rehearsal leaves of 11 December, node 1's board counted no failed quorum reads, though no log of that is committed, so say what the screen shows now and not a promise.

### 2:50 Fault tolerance (Member 4)

Click: tab 4 Fault tolerance. Wait until the leave has finished, because the page refuses a stop while a node is joining or leaving.

First, a node fails. Click Stop Cassandra on node 3. It takes 25 to 35 seconds, and node 3's own buttons and every other stop wait for it, while the start and agent buttons stay available.

Say: One node is down, so every key still has at least two copies and quorum holds. The board stays at quorum.

Then an agent dies. Once node 3 shows down, click Kill agent on node 4.

Say: Each zone is a lease. The dead agent's leases stop being renewed and count down, and the other agents claim its zones, in about thirty seconds. This comes before the second stop because claiming a lease needs a quorum.

Then a second node fails. Once all of node 4's zones have changed colour, click Stop Cassandra on node 2.

Say: Two nodes are down, so some keys have only one copy. Some quorum reads now fail, so the board drops to one copy and marks its data as possibly stale, and new plans are marked the same way.

Then recovery. Click Start Cassandra on node 2, then on node 3, then Start agent on node 4.

Say: The nodes rejoin, the writes they missed are replayed, and the board returns to quorum. The updates written during the outage are present.

Watch for: the board staying at quorum with one node down, node 4's zones changing colour within about 30 seconds, then failures, one copy and the stale banner with two down, and everything back after the restarts. The board is back at quorum about 15 seconds after the restart and all nodes are up in about 25 seconds, so start the recap over that.

Never stop node 1, which is the seed. The page shows its stop button disabled.

### 4:30 Recap (Member 1)

Click: nothing. The screen shows one line per feature and the log of buttons pressed.

Say: To recap, on the same screen. Sharding put each station-day on its own set of three nodes. Scaling let node 5 leave while everything kept running. Replication kept every read current through quorum. And fault tolerance carried us through one node down with no change, and through two down with an honest fallback. The dispatch agents ran on top of all four the whole time. Thank you.

### If something goes wrong

- The page does not load: open the same page on node 4 or node 1. Never use node 2 or 3, because the demo stops them.
- A button does nothing: check that Demo mode is on, and that node 5's switch got its second press within 5 seconds. The last action and its result show under the top bar.
- No internet at school: switch the laptop to a phone hotspot. Without internet the map stays plain and the model cannot answer, but the rules keep planning, so say that is the fallback.
- Before leaving the room: start every stopped node and the killed agent, then press node 5's switch once so the next run starts with five nodes.

## Questions

Answers are short enough to say in about 20 seconds. Each says what was measured and where, and what was not.

### The system

Q: Is a dispatch agent an AI agent?
A: No. It is an autonomous program, one per node. A min-cost-flow solver plans its truck moves and the rules trade between zones. The language model, which we call the model, only advises, and its planning role is a review, never the plan itself. The one place the model runs a loop of tool calls is investigating a suspect station.

Q: Why Cassandra?
A: Every node is the same and any node can answer, so there is no master to lose. We choose how many copies must answer, quorum for fresh data and one for availability, and lightweight transactions give the agents a safe claim on a zone. The course allows other distributed stores, and MongoDB is not accepted, so Cassandra with Ray for the parallel work was our choice.

Q: What does quorum mean here?
A: Every row has three copies. A quorum write succeeds once two acknowledge, and a quorum read asks two. Two plus two is more than three, so a read always overlaps the latest confirmed write.

Q: What does replication cost?
A: Almost nothing. On one machine, the median write took 17 milliseconds at quorum and 16 at one copy, and the median read 22 against 20.

Q: Why does the board stop trading when two nodes are down?
A: With two of five nodes down, some keys have only one copy left, so a quorum read can fail. The board then reads one copy and marks its data possibly stale, and the agents stop trading, because stale state could promise the same bikes twice. A lease claim needs a quorum too, so a zone may go unplanned for a while, but it is never planned by two agents. That favours safety over availability.

Q: How many reads failed with two nodes down?
A: In the four-node test on one machine, 1,117 of 2,227 quorum reads failed, and the board switched to one copy. The test did not run on the five-node ring.

Q: What happens when an agent dies?
A: Its leases stop being renewed and expire after thirty seconds, then other agents claim its zones. On one machine the zones were taken 28.7 seconds after the kill. In the demo it takes about thirty seconds.

Q: What happens when the collector dies?
A: One node is the elected collector, with a standby on every node. When it stops renewing, a standby takes over after the lease expires, about 30 seconds in our test on one machine, and carries on from the last stored snapshot.

Q: What is the single point of failure?
A: The Ray head, which runs on one node, so losing it stops batch jobs until it returns. Only the batch work, the data load and the forecast training, uses Ray. The live path, the collector, board, agents and trades, never touches it.

Q: How long does a join or a leave take?
A: A join took about 70 seconds on the real devices and 108 seconds on one machine, which includes Cassandra's fixed 30-second wait. A leave took about 80 seconds in three rehearsals on five nodes, with the node out of the ring after about 50 seconds, and 72 seconds on one machine.

Q: Why does each node hold about sixty percent with five nodes?
A: With three copies of every row, each node holds about three over N of the data. That is 60 percent with five nodes and 75 percent with four. After the leave, the measured shares were 70 to 85 percent.

Q: Does the ring hold the whole 4.7 GB?
A: No. The trips were processed once, in parallel, into hourly counts, demand, station-pair flows and forecasts, which is about 90 to 120 MiB per node. The raw trip rows are not kept on the ring, and the replay evaluation loads them on its own cluster.

Q: How good is the forecast?
A: On August 2026, which the model never saw, LightGBM beat the weekday-and-hour average: mean absolute error 1.47 against 1.55 for departures and 1.44 against 1.54 for arrivals, in the 11 December run on the five-node ring. The earlier one-device run gave 1.466 against 1.550 and 1.439 against 1.534.

Q: Did the data fit the course's size?
A: The two trip files are 4.66 GB and 23,753,414 trips, and all rows reconciled to loaded, skipped and unmatched counts. The match rate to stations was 95.7 percent for 2026 and 90.9 percent for 2025.

### The model

Q: What does the model do, and what if it fails?
A: It advises in six roles: it reviews a zone's plan, picks the winner of a trade, sizes bids, chooses which zone lends a truck, sets how early a zone acts on an event or a demand surge, and investigates suspect stations. Each has a rule fallback: the solver's order stands, the nearest bid wins, half of each spare is offered, and so on. Nothing waits for the model, and the solver's plan is always written first.

Q: How do you control its cost and its mistakes?
A: Every call has a timeout, a schema check, a token budget, a breaker, and daily cost caps of $1 per agent and $3 for the cluster. An answer that fails the schema check is replaced by the rules. The hosted model was Gemini 3.5 Flash Lite, the fastest of five we compared: about 2.8 seconds per suspect, against 6.6 for Claude Haiku 5.5.

Q: Is the model's advice better than the rules?
A: We could not show that. Its requests did not fail, but its effect on outcomes was too small to measure in the windows we ran, about one percent fewer failed trips over three mornings, and the cost cap cut the later model windows to rules. So we say the agents are our exploration of agents at scale, with the model as one optional part.

Q: How accurate are the anomaly findings?
A: We compared the verdicts of five models on the same eight suspects, and they mostly agreed. Agreement is not precision, and we have not checked the findings against ground truth, so we make no precision claim.

### The results

Q: Did the agents beat the baselines?
A: Against doing nothing, the agents had 4.1 percent fewer failed trips on five August mornings, 13.3 percent on five afternoons and 11.3 percent on ten fireworks nights. Letting zones lend trucks cut the most failed trips on average in every group, 5.3, 14.4 and 12.7 percent, and more than a greedy rule on mornings and nights. Those loans were chosen by rules.

Q: What are the limits?
A: The paired 95 percent intervals against greedy include zero for the agents alone, and for loans on afternoons, so we do not call those differences significant. Greedy and BIXI's priority rule leave fewer empty station-minutes in every group. The replays start from a November snapshot of bike counts, so they drift, and they ran on a separate four-node evaluation cluster, not the live ring.

Q: Why are the replay numbers different from your earlier ones?
A: The 6.8 percent figure came from one morning before we fixed how trucks load bikes and how failed trips are counted. The final numbers come from twenty windows in three groups.

Q: Where are the results?
A: In the repository under `results/`, as the JSON reports each run wrote, and in the report's tables.

### How it was built

Q: Did AI write your code?
A: Most of it was drafted by AI coding tools. We set the design, every change went through a pull request and an independent review, and a team member merged it. `docs/ai-usage.md` has the details.

## Checks

Each number above comes from one place, so a changed number can be fixed there.

|Claim|Source|
|-|-|
|2,891 failed trips and 35,080 empty station-minutes, mean of five mornings, no trucks|`results/task-5/replay-summary-mornings-20261204T180921Z.json`, policy `nothing`|
|Cuts of 2.4, 13.7, 10.6 (greedy), 4.1, 13.3, 11.3 (agents), 5.3, 14.4, 12.7 (loans) percent in failed trips|The three `replay-summary-*-20261204T180921Z.json` files, and `report/artifacts/tables.tex`|
|Empty-minute cuts, greedy 14, 22, 21 percent and agents 7, 15, 13 percent|The same files, and `report/artifacts/tables.tex`|
|Write p50 17 ms at quorum and 16 ms at one, read p50 22 and 20 ms|`results/task-2/consistency-benchmark-20261113T202754Z.json`|
|1,117 of 2,227 quorum reads failed with two nodes down|`CLAUDE.md`, Task 2 status of 17 November, and `report/artifacts/tables.tex`|
|Trips 23,753,414, 4.66 GB, match rates 95.7 and 90.9 percent, 206 live-feed files, 335 MB|`report/artifacts/tables.tex`, `CLAUDE.md` Task 1|
|MAE 1.4673 against 1.5501 and 1.4406 against 1.5356|`results/task-3/training-20261211T172122Z.json`|
|Node join about 70 s on real devices and 108 s on one machine, leave 72 s on one machine|`report/artifacts/tables.tex`|
|Leave about 80 s and out of the ring after about 50 s in three rehearsals, stop of node 3 25 to 35 s, takeover about 30 s|`CLAUDE.md` Demo Plan, `docs/how-it-works.md`, and the run sheet|
|Zones taken 28.7 s after an agent kill|`report/artifacts/tables.tex`|
|Guardrails and caps of $1 per agent and $3 per cluster|`docs/how-it-works.md`, "How the agents work"|
|Model comparison, 2.8 s against 6.6 s per suspect|`CLAUDE.md` Task 5, 1 December, from `results/task-5/model-compare-20261201T141503Z.json`|
|Console actions, the 5 s confirmation, at least two nodes up|`dispatch-board/src/bixi_dispatch_board/static/demo.html`, `node-control/src/bixi_node_control/services/node_controller.py`|
