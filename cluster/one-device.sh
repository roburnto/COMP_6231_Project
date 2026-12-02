#!/usr/bin/env bash
# Starts or stops the one-device cluster: every node as its own Compose project on one shared
# Docker network. Volumes are never deleted, so loaded data survives a stop.
#   cluster/one-device.sh up [COUNT]   start nodes 1..COUNT (default 4), node 1 with the seed profile
#   cluster/one-device.sh down         stop every running node, newest first, and remove the network
set -euo pipefail

cd "$(dirname "$0")/.."
NETWORK=comp6231-bixi-cluster
NODE=(docker compose -f cluster/node.yml -f cluster/one-device.yml --env-file cluster/local.env)

up() {
  local count=${1:-4}
  docker network inspect "$NETWORK" >/dev/null 2>&1 || docker network create "$NETWORK"
  # Node N's board is published on host port 8080 + N, and its node control on 8180 + N. Node 1
  # runs the Ray head and seed, so its node control never stops it.
  NODE_NUMBER=1 BOARD_HOST_PORT=8081 CONTROL_HOST_PORT=8181 \
    CONTROL_PUBLIC_URL=http://127.0.0.1:8181 CONTROL_PROTECTED=true \
    "${NODE[@]}" --profile seed --profile control up -d --build
  for ((n = 2; n <= count; n++)); do
    NODE_NUMBER=$n BOARD_HOST_PORT=$((8080 + n)) CONTROL_HOST_PORT=$((8180 + n)) \
      CONTROL_PUBLIC_URL=http://127.0.0.1:$((8180 + n)) \
      "${NODE[@]}" --profile control up -d --wait
  done
  # The schema init can time out while fewer than three nodes are up, and it is safe to repeat.
  NODE_NUMBER=1 "${NODE[@]}" --profile seed run --rm --no-deps cassandra-init
  docker exec comp6231-bixi-cassandra-1 nodetool status
}

down() {
  local projects
  projects=$(docker ps -a --filter label=com.docker.compose.project \
    --format '{{.Label "com.docker.compose.project"}}' \
    | grep '^comp6231-bixi-node-' | sort -u -t- -k4 -nr || true)
  for project in $projects; do
    NODE_NUMBER=${project##*-} "${NODE[@]}" --profile '*' down
  done
  docker network rm "$NETWORK" >/dev/null 2>&1 || true
}

case "${1:-}" in
  up) up "${2:-4}" ;;
  down) down ;;
  *)
    echo "usage: $0 up [COUNT] | down" >&2
    exit 2
    ;;
esac
