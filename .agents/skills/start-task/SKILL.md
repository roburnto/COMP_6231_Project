---
name: start-task
description: Begin or resume one of the four project tasks defined in CLAUDE.md, following the team's rules and checking its completion list. Use when asked to work on Task 1, 2, 3 or 4.
argument-hint: "[task number]"
disable-model-invocation: true
---

Work on Task `$ARGUMENTS` from `CLAUDE.md`.

1. Read the task, its "Done when" list, "Rules for Every Task" and `cassandra/schema.cql`.
2. List which "Done when" items are already met, with their evidence, and which remain.
3. If on `main`, create a branch for the task before editing. Do not assign the task to a team member.
4. Build only what the "Done when" list requires. If the schema must change, stop and ask, because the tables are the contract between tasks.
5. Develop on the one-device cluster, and insert a small sample of rows when another task's data is not available yet.
6. Run the `verify` skill for the changed components, then test each "Done when" item that you claim is met.
7. Update the task's status in `CLAUDE.md` and the run instructions in `README.md`, saying what was only tested on one device. Do not commit unless asked.
