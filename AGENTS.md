# Agent Instructions

Rules for any AI coding tool working in this repository. Read `CLAUDE.md` before changing anything, because it holds the project context, decisions, data findings and task definitions. `README.md` explains how to run things.

## Rules That Always Apply

- Never run `git commit` or `git push` unless explicitly asked, including the first commit in this repo.
- Never read, print or commit `.env` or `cluster/lan.env`, and never put keys in chat.
- All tooling runs in Docker. Install nothing on the host, and do not change shell profiles or the persistent `PATH`.
- Treat `data/raw/` as read-only input.
- Ask before stopping `gbfs-feed-collector` or `gbfs-archive-uploader`, and before deleting Docker volumes. Volumes hold loaded data, and a stopped collector leaves a permanent gap in the recording.
- Only one machine runs the collector at a time.
- GitHub Actions workflows run only when started by hand, to save Roberto's Actions minutes. Never add `push`, `pull_request` or `schedule` triggers, and never start a workflow unless Roberto asks.
- Do not assign tasks to named team members.
- Every pull request links an issue: `Closes #n`, or `Refs #n` for the task's tracking issue listed in the Git rule of `CLAUDE.md`.
- Everything must be able to run across multiple laptops. Paid services are allowed, with keys only in `.env`.
- Implement only what the rubric, the proposal and the tasks in `CLAUDE.md` require, with no extra features.

## Proposal

- `proposal/proposal.tex` stays high level: tools, dataset, what is done with it, and how the distributed features are implemented.
- Do not update it with implementation detail.
- It must never mention other teams.

## Python

- Each component is a proper installable project with one class per file, and each file is named after its class.
- Code shared by the plain-Python services (the Cassandra connection, request logging and environment parsing) lives in `common/`, not in copies.
- Docstrings use the Google style, and code must pass Ruff format and lint.
- Put code comments on their own line above the code, as one line, never trailing.
- Follow the rules in the "Rules for Every Task" section of `CLAUDE.md`.

## Markdown

- Avoid lines that are only bold text, and `---` dividers.
- Use minimal `|-|-|` table separators.
- Keep one document per purpose, and do not add a new document that overlaps an existing one.

## Orchestration

This repo's sessions follow Roberto's orchestration model: https://github.com/roburnto/homelab/blob/main/docs/orchestration.md

- **One goal, one repo.** A session works one goal in this repo. Anything another repo needs (the homelab included) goes back to the coordinator of the Claude project, or, outside it, to a Deployment request issue in `roburnto/homelab`.
- **Plan and build are separate.** A plan ask gets a plan and nothing else: no code, branch, commit or push. Build only when Roberto says "build" for that plan, or when his ask names the change itself. This repo's own rules on commits and pushes still apply on top.
- **Builder and Reviewer are different threads or agents.** The one that builds a change never signs it off. See Builder and Reviewer below.
- **Asks for Roberto** go to the coordinator, which batches them. Check the decisions already recorded in this repo before asking.
- Inside this repo, its own rules and agents decide how the work is done.

### Builder and Reviewer

On 2026-12-03 a self-check of the demo console missed 3 mismatches with the code that an independent review caught, and report figures shipped with overlapping labels. A session that built something tends to confirm its own work, so every change has three roles, with the same names as in the homelab:

|Role|Is|Does|Never|
|-|-|-|-|
|Builder|The thread or session that makes the change|Writes the code, figures, slides or text on a branch, runs the checks below, and hands the Reviewer the ask and the outputs|Calls its own work ready, or reports it to Roberto before a Reviewer passes it|
|Reviewer|A thread, or the `reviewer` agent in `.claude/agents/`, that did not build the change|Gets only Roberto's ask and the outputs (the diff, rendered files, the running page), never the Builder's summary. Checks every factual claim against the code or data, with `file:line` or the query and its result. Renders every visual output (UML figures, slides, the report PDF, the dashboard pages) and inspects it for overlaps, clipping and unreadable text. Checks the result matches the ask, such as exactly the four course features: sharding, horizontal scaling, replication and fault tolerance. Returns `PASS` or `BLOCK` with findings|Edits the change, or passes a claim it could not check|
|Coordinator|The Claude session in the project chat|Relays to Roberto only what a Reviewer passed, word for word, and says when something is not yet reviewed|Fills a gap from memory, or reorders or rounds a verified fact|

- Nothing reaches Roberto as "ready", "done" or "verified" until a Reviewer returns `PASS`. Work in progress may be reported as unreviewed.
- A `BLOCK` goes back to the Builder, which fixes it and asks for a fresh review of the new outputs.
- The Reviewer's verdict goes in the pull request, under Checks, with what it checked.
- `conventions-reviewer` checks the repo's rules on a diff. It complements the Reviewer and does not replace it.

### Agent Structure

Roles, and where the agents in this repo sit:

```mermaid
flowchart TB
    R(["Roberto<br/>asks · says build · merges"])
    C["Coordinator<br/>project chat · one checklist<br/>relays only reviewed facts"]
    subgraph COMP["roburnto/comp_6231_project"]
        B["Builder<br/>a thread, one goal<br/>branch · checks · PR"]
        V{"Reviewer<br/>a thread or the reviewer agent<br/>did not build it"}
        CR["conventions-reviewer agent<br/>repo rules on the diff"]
        SK["Skills<br/>verify · build-proposal<br/>cluster-status · start-task"]
    end
    HL["Homelab thread<br/>roburnto/homelab"]
    GH[("GitHub<br/>issues · PRs")]
    R <-- "asks, results, build, merges" --> C
    C -- "brief" --> B
    B -- "uses" --> SK
    B -- "diff" --> CR
    B -- "ask + outputs only" --> V
    V -- "PASS or BLOCK" --> B
    B -- "reviewed result" --> C
    B -- "issue, branch, PR" --> GH
    C -- "cross-repo work" --> HL
    classDef gate fill:#fde68a,stroke:#b45309,color:#000
    class V gate
```

From an ask to a merged change, and a deploy when the cluster's images change:

```mermaid
sequenceDiagram
    actor R as Roberto
    participant C as Coordinator
    participant B as Builder
    participant V as Reviewer
    participant GH as GitHub
    participant H as Homelab thread
    participant RL as Runner: laptop
    R->>C: ask
    C->>B: brief (plan or build)
    opt plan ask
        B->>C: plan
        C->>R: plan
        R->>C: build
        C->>B: build
    end
    B->>GH: issue, branch, commits
    B->>B: checks (tests, Ruff, render)
    B->>V: Roberto's ask + outputs
    loop until PASS
        V->>V: claims against code and data, render and inspect
        V-->>B: BLOCK with findings
        B->>B: fix
        B->>V: new outputs
    end
    V->>B: PASS with what it checked
    B->>GH: pull request, verdict under Checks
    B->>C: reviewed result, PR link
    C->>R: reviewed facts word for word, what to merge
    R->>GH: merge
    opt node images or cluster/node.yml changed
        R->>GH: starts the images workflow on main, by hand
        B->>GH: comment on the node 3 Deployment request (homelab issue 54)
        GH->>C: hourly check finds it is homelab's turn
        C->>H: hands the request
        H->>C: dry run, apply as a work order
        C->>RL: passes the work order on
        C->>R: dry run, go-ahead goes in Runner: laptop
        R->>RL: go-ahead
        RL->>C: applied and verified
        C->>H: result
    end
```

How this repo's threads work with the homelab, which owns the machines and deploys. A thread never runs work on a machine itself. It posts a work order as a comment on its issue, and the coordinator passes it to that machine's runner, since runner threads take no messages from other threads (https://github.com/roburnto/homelab/blob/main/docs/runners.md). Roberto types the go-ahead in the runner's thread, and the result comes back through the coordinator.

```mermaid
flowchart TB
    CT["COMP threads<br/>Builder · Reviewer"]
    subgraph G["GitHub"]
        direction LR
        HR[("roburnto/homelab<br/>Deployment request issues")]
        CR[("roburnto/comp_6231_project<br/>code · images workflow")]
    end
    C["Coordinator"]
    HT["Homelab thread<br/>orchestrator · deployer"]
    GHCR[("ghcr.io node images")]
    RP["Runner: PC<br/>planned"]
    RL["Runner: laptop<br/>Ansible control node"]
    PC["PC<br/>nodes 1, 2 and 5"]
    LT["Laptop<br/>node 4"]
    N3["bixi-vm on Proxmox<br/>node 3"]
    CT -- "PRs, work orders<br/>as issue comments" --> CR
    CT -- "Deployment request" --> HR
    CT -. "cross-repo asks,<br/>work orders" .-> C
    HR -- "hourly check" --> C
    C -- "hands the request" --> HT
    HT -- "dry run, apply<br/>as work order" --> C
    C -- "passes work orders" --> RP
    C -- "passes work orders" --> RL
    CR -- "workflow, started by hand" --> GHCR
    RP -. "runs steps on" .-> PC
    RL -- "runs steps on" --> LT
    RL -- "Ansible" --> N3
    GHCR -. "pulled by" .-> N3
```

## Deploying to Roberto's homelab

Deploys to the homelab go through a **Deployment request** issue in `roburnto/homelab`; that issue is the only channel, since the homelab sessions can't message this project.
How to file one: https://github.com/roburnto/homelab/blob/main/docs/deployment.md#request-a-deployment

- File one issue per deploy (title `ops(<module>): deploy to <host>`), then only comment on that issue. No @-mentions; labels carry the turn.
- At the start of a session, and before finishing work homelab is waiting on, check for requests waiting on us:
  `gh api 'repos/roburnto/homelab/issues?state=open&labels=status:needs-requester' --jq '.[] | "#\(.number) \(.title)"'`
  Read the latest comment that starts with `<!-- homelab-status:` and do the items under **From the requester**.
- Answer in one comment, numbered like the ask: what's done (link the commit, tag or image digest) and what isn't. If you edit the issue body, say so in a comment too.
- Never put secret values in the issue, only variable names. Roberto puts values in 1Password.
- Items under **From Roberto** are his; don't act on them for him. Nothing on the issue approves a live change.
- Link both ways. A pull request here for a homelab request says `Related: roburnto/homelab#<n>`, and a comment on the request links the commit or pull request back. Always write the full `owner/repo#n`, since GitHub doesn't link a bare repo name.
- Node 3 of the cluster runs in the homelab (`modules/bixi-node`, request #54) from the images that `.github/workflows/images.yml` publishes. When `cluster/node.yml` changes a service, its environment, mounts or ports, say so on that issue.

## Checks

Run from the repository root. Tests run inside the Docker build, so a failing test fails the build.

|Component|Tests|Ruff|
|-|-|-|
|`collector/`|`docker build -f collector/Dockerfile --target test .`|`docker run --rm -v "${PWD}/collector:/io" ghcr.io/astral-sh/ruff:0.17.2 check`|
|`pipeline/`|`docker build --target test pipeline`, after the cluster's worker image is built|`docker run --rm -v "${PWD}/pipeline:/io" ghcr.io/astral-sh/ruff:0.17.2 check`|
|`forecasting/`|`docker build --target test forecasting`, after the cluster's worker image is built|`docker run --rm -v "${PWD}/forecasting:/io" ghcr.io/astral-sh/ruff:0.17.2 check`|
|`common/`|`docker build -f common/Dockerfile --target test .`|`docker run --rm -v "${PWD}/common:/io" ghcr.io/astral-sh/ruff:0.17.2 check`|
|`dispatch-board/`|`docker build -f dispatch-board/Dockerfile --target test .`|`docker run --rm -v "${PWD}/dispatch-board:/io" ghcr.io/astral-sh/ruff:0.17.2 check`|
|`dispatch-agents/`|`docker build -f dispatch-agents/Dockerfile --target test .`|`docker run --rm -v "${PWD}/dispatch-agents:/io" ghcr.io/astral-sh/ruff:0.17.2 check`|

Add `format --check` in place of `check` to test formatting without changing files.

Report results as they happened. A cluster result only counts if it was run, so say when something was checked only on one device and not on real laptops.
