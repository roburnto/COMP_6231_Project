#!/usr/bin/env bash
# COMP 6231: model comparison on the restored demo ring, for the anomaly judge (#111).
# Run from Git Bash at the root of the main checkout (bash scripts/eval/eval-compare.sh), at least 3 h after eval-run.sh restored the ring,
# so the outage no longer makes stations look stuck. One approval, 0 1Password popups.
# Reads only, writes one JSON to results/task-5. Uses node 1's own network and Cassandra settings.
set -euo pipefail
export MSYS_NO_PATHCONV=1
MODELS='anthropic/claude-haiku-5.5,openai/gpt-6-luna,qwen/qwen3.8-flash,google/gemini-3.5-flash-lite,z-ai/glm-5.3-flash'
IMAGE=comp6231-bixi/dispatch-agent:eval
AGENT=comp6231-bixi-dispatch-agent-1
winpath() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }
[ -f .env ] && grep -q '^HOSTED_LLM_API_KEY=.' .env || { echo "Need HOSTED_LLM_API_KEY in .env"; exit 1; }
docker image inspect "$IMAGE" >/dev/null || { echo "Run eval-run.sh first (it builds $IMAGE)"; exit 1; }
[ "$(docker exec comp6231-bixi-cassandra-1 nodetool status | grep -c '^UN')" -eq 5 ] || { echo "Ring is not 5 UN"; exit 1; }
ENVF=$(mktemp)
trap 'rm -f "$ENVF"' EXIT
# Only the Cassandra settings are copied from node 1's agent, never its keys.
docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$AGENT" | grep '^CASSANDRA_' > "$ENVF"
NET=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$AGENT")
mkdir -p results/task-5
docker run --rm --network "$NET" --env-file "$ENVF" --env-file .env \
  -e RESULTS_DIR=/results/task-5 -e HOSTED_LLM_COMPARE_MODELS="$MODELS" -e COMPARE_SUSPECTS=10 \
  -v "$(winpath results/task-5):/results/task-5" "$IMAGE" bixi-compare-models
ls -t results/task-5/model-compare-*.json | head -1
echo "Run eval-judge.sh with this file name at least 24 h from now."
