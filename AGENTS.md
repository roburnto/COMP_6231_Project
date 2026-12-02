# Agent Instructions

Rules for any AI coding tool working in this repository. Read `CLAUDE.md` before changing anything, because it holds the project context, decisions, data findings and task definitions. `README.md` explains how to run things.

## Rules That Always Apply

- Never run `git commit` or `git push` unless explicitly asked, including the first commit in this repo.
- Never read, print or commit `.env` or `cluster/lan.env`, and never put keys in chat.
- All tooling runs in Docker. Install nothing on the host, and do not change shell profiles or the persistent `PATH`.
- Treat `data/raw/` as read-only input.
- Ask before stopping `gbfs-feed-collector` or `gbfs-archive-uploader`, and before deleting Docker volumes. Volumes hold loaded data, and a stopped collector leaves a permanent gap in the recording.
- Only one machine runs the collector at a time.
- The `images` workflow, which builds the node images, runs only when started by hand, to save Roberto's Actions minutes. Never give it `push`, `pull_request` or `schedule` triggers, and never start it unless Roberto asks.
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
- **Asks for Roberto** go to the coordinator, which batches them. Check the decisions already recorded in this repo before asking.
- Inside this repo, its own rules and agents decide how the work is done.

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
