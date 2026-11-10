---
name: verify
description: Run a component's tests and Ruff checks in Docker. Use after changing code in collector/ or pipeline/, or before saying that code work is finished.
argument-hint: "[collector|pipeline]"
---

Check the component named in `$ARGUMENTS`. With no argument, use `git status` to find which components changed, and check each of them.

1. Run the component's tests and Ruff lint from the Checks table in `AGENTS.md`.
2. Run Ruff with `format --check` so that formatting is tested without changing files.
3. For `pipeline`, if the build fails because the worker image is missing, build the cluster's worker image first and say that you did.
4. Report each result with its real output. If a check fails, show the failure and do not describe the work as finished.
