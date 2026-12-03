#!/usr/bin/env bash
# COMP 6231: judge the model-compare verdicts against BIXI's own later flags (#111).
# Run from Git Bash in the main checkout, at least 24 h after eval-compare.sh, as
#   bash scripts/eval/eval-judge.sh model-compare-<stamp>.json
# Reads only from Cassandra. Commits the compare and judge JSONs to the PR branch and pushes them.
set -euo pipefail
export MSYS_NO_PATHCONV=1
REPORT=${1:?give the model-compare file name}
BRANCH=claude/project-thread-pkzoom
IMAGE=comp6231-bixi/dispatch-agent:eval
AGENT=comp6231-bixi-dispatch-agent-1
winpath() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }
[ -f "results/task-5/$REPORT" ] || { echo "No results/task-5/$REPORT"; exit 1; }
ENVF=$(mktemp)
trap 'rm -f "$ENVF"' EXIT
docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$AGENT" | grep '^CASSANDRA_' > "$ENVF"
NET=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$AGENT")
docker run --rm --network "$NET" --env-file "$ENVF" -e RESULTS_DIR=/results/task-5 -e JUDGE_REPORT="$REPORT" \
  -v "$(winpath results/task-5):/results/task-5" "$IMAGE" bixi-judge-anomalies
JUDGE=$(ls -t results/task-5/anomaly-judge-*.json | head -1)
WT=../COMP_6231_Project-eval
git fetch -q origin "$BRANCH"
[ -d "$WT" ] || git worktree add -q "$WT" "origin/$BRANCH"
git -C "$WT" checkout -q --detach "origin/$BRANCH"
cp "results/task-5/$REPORT" "$JUDGE" "$WT/results/task-5/"
git -C "$WT" add "results/task-5/$REPORT" "results/task-5/$(basename "$JUDGE")"
git -C "$WT" commit -q -m "chore(anomaly): add the model comparison and its judged verdicts" -m "Refs: #111, #20"
git -C "$WT" push -q origin "HEAD:$BRANCH"
echo "Pushed $REPORT and $(basename "$JUDGE")"
