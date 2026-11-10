---
name: build-proposal
description: Compile proposal/proposal.tex in its LaTeX container and check it against the proposal rules. Use after editing the proposal or when asked to recompile it.
---

1. Check `proposal/proposal.tex` against the Proposal section of `AGENTS.md`. Flag any implementation detail or mention of another team, and do not rewrite content that was not asked to change.
2. Build it with `docker compose -f proposal/docker-compose.yml run --rm --name comp6231-bixi-proposal-latex-builder proposal-latex-builder`.
3. Report LaTeX errors, undefined citations and the page count. The output is `proposal/build/proposal.pdf`.
