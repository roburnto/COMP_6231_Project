# How AI is used in this project

The wording the team uses when it says how AI was used, in the talk, the report and questions. It covers two things: AI tools that helped build the project, and the AI inside the system. The report's section "How AI was used to build this" holds the detail behind the first, and the report's section "What the project shows" the evaluation behind the second.

## Built with AI tools

One line, for a slide or footer:

> We built this with AI coding tools (Claude Code and Codex), inside written rules: a person asks for each change, a separate reviewer checks it against the code and data, and a person merges it and approves anything that touches the real machines.

Three sentences, for the report or questions:

> Claude Code and Codex drafted most of the code, tests, documents and figures. The team made the design decisions, recorded in `CLAUDE.md` and the design decisions report, and every change went through a pull request, an independent review and a team member's merge. The numbers we show come from runs recorded in the repository, and we say when a run was a replay or on one device.

The rules the tools work under are in `AGENTS.md`: no commit or push unless asked, no secrets in chat or git, a plan request gets a plan only, the session that builds a change never approves it, and nothing changes on the real machines without a go-ahead typed by a person.

Counts of commits or pull requests go stale and `main` uses squash merges, so one pull request is one commit with its co-author lines inside the body. Recount on the day if someone asks for a number, and give the date with it.

## AI inside the system

The system calls a language model, a hosted one through OpenRouter (Gemini 3.5 Flash Lite by default) or an optional local one through Ollama. Its keys live only in `.env`, and a model call goes through shared guardrails: a timeout, a schema check, a token budget, daily cost caps and a breaker that falls back to the rules.

For the talk:

> The four features keep a set of dispatch agents running. A dispatch agent is an autonomous program, one per node, not a language model. A solver plans the truck moves, and agents trade moves by contract net. A hosted language model, which we call the model, advises: it reviews plans, picks between trade bids and lenders, and labels zone events. It never plans alone and never makes a truck wait, and if it fails, the rules carry on. The agents are our exploration of agents at scale, with the model as one optional part.

Say "dispatch agents" for the programs and "the model" for the language model, and do not call the dispatch agents AI agents. The forecast is a separate machine-learning model (LightGBM). `docs/how-it-works.md` defines the terms.

The results line, from the final evaluation in the report:

> In replays of 20 real windows, agents that could lend trucks between zones cut the most failed trips on average in every group against doing nothing: 5.3% on mornings, 14.4% on afternoons and 12.7% on nights, and more than a simple greedy rule on mornings and nights. Those loans were chosen by rules, not the model. The agents alone also had fewer failed trips than greedy on mornings and nights.

Keep the caveats for questions, not the spoken line: the paired intervals against greedy include zero for the agents alone and for loans on afternoons, greedy and BIXI's rule leave fewer empty-station minutes, the model's own effect is too small to measure, the cost cap cut the later model windows to rules, and the numbers come from replays on a separate four-node evaluation cluster, not from the live five-node ring. Do not call any difference significant or clearly better unless its interval excludes zero.

## Saying it aloud

For the system, about 45 seconds, when someone asks where the AI is:

> There are two kinds of AI in the system, and neither is a dispatch agent. The first is a forecast model, LightGBM, trained in parallel on hourly counts built from nearly twenty-four million real trips, which predicts demand for each station and hour. The second is a hosted language model, which we call the model, that advises the dispatch agents in six ways: it reviews a zone's plan, picks the winner of a trade, sizes bids, chooses which zone lends a truck, sets how early a zone acts on an event, and investigates suspect stations. Each of those has a rule that takes over when the model fails, is late or reaches its cost cap. The dispatch agent itself is a program: a solver plans the trucks, and the agent trades with the others by contract net.

For how the project was built, about 30 seconds:

> We built it with Claude Code, inside written rules. A person asks for each change, the tool works on a branch, and a separate reviewer checks the result against the code and the data before anyone merges it. Nothing touches the real machines without a go-ahead typed by a person, and every number we show comes from a run recorded in the repository.

## What the repository shows about how it was built

Facts to quote, with the date they were counted. They were counted on 13 December 2026 on `main` at commit 59704ef, so recount them if the date has moved on.

- `main` has 152 commits since the first on 9 November, all squash merges, so one pull request is one commit.
- 112 of those 152 commits carry a `Co-Authored-By` line naming Claude. No commit names Codex. Commits are made from team members' accounts, so the author field does not show who or what drafted the change, and the co-author line does. Do not give a share for Codex, and do not say that AI wrote everything.
- `AGENTS.md` holds the rules every tool follows: no commit or push unless asked, no keys in chat or git, a plan request gets a plan only, and nothing changes on the real machines without a person's go-ahead.
- Two review agents live in `.claude/agents/`, the Reviewer and a conventions check, with copies for Codex in `.codex/agents/`. The Reviewer is briefed with only the ask and the outputs, checks each claim against code or data, and renders every figure and page. The rule that the builder never approves its own work was added on 3 December 2026, after a self-check of the demo console missed three mismatches with the code that an independent review caught.
- Four skills in `.claude/skills/` run the routine checks: building the proposal, checking cluster status, starting a task and verifying a component's tests and Ruff in Docker. Everything runs in Docker, with nothing installed on the host.

## Things not to say

- That the model beats the greedy rule or BIXI's own rule, or that any difference is significant when its interval includes zero. State the numbers, say which policy had fewer failed trips, and say the model's own effect was too small to measure. Truck loans beat BIXI's rule on failed trips on mornings and nights, not afternoons, and both baselines leave fewer empty-station minutes.
- The 6.8% figure from the 30 November run. It predates the truck and bike-count fixes and is replaced by the final evaluation (20 windows, not one morning).
- That the model plans the trucks or that anything waits for it. The solver's plan is always written first.
- That the model ran in every evaluation window. The cluster's cost cap was reached partway through the fourth model window and later requests fell back to the rules.
- That the results come from the live five-node ring.
- That a person wrote everything by hand, or that the tools shipped anything unreviewed.

## Likely questions

- Did AI write your code? Most of the history was drafted with AI coding tools: 112 of the 152 commits on `main` on 13 December carry a Claude co-author line. We set the design, had every change reviewed independently, and merged it ourselves.
- Does the system need the model? No. Planning never depends on it, and every model role falls back to rules.
- Why trust the numbers? Each comes from a recorded run in the repository, and the report states the limits: few windows per group, replay drift, and the cost cap.
