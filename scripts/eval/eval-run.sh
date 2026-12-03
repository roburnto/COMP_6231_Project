#!/usr/bin/env bash
# COMP 6231 evaluation run on the PC (roburnto/comp_6231_project#112, issues #110 and #111).
#
# One script, one approval. Run it from Git Bash at the root of the main checkout, on any branch:
#   bash scripts/eval/eval-run.sh
#
# What it does, in order:
#   0. Read-only preflight. Nothing changes if any check fails.
#   1. A worktree of the PR branch: tests (Docker), Ruff, and image builds, while the demo keeps running.
#   2. Holds the PC's demo nodes 1, 2 and 5: drain, stop, and rename each running container to *-hold.
#      The containers themselves are kept, with their exact config and image, and nodes 3 and 4 keep running.
#   3. A separate 4-node eval cluster (projects comp6231-bixi-eval-N, its own volumes
#      comp6231-bixi-eval_cassandra-N-data, cluster name comp6231-bixi-eval): 2026 trip rows,
#      the 2026-11-11 start snapshot, and forecasts for 17-28 Aug 2026.
#   4. Replay 1: 5 weekday mornings, no model (nothing, greedy, bixi-priority, central, agents).
#   5. Replay 2: 3 of those mornings with the model's plan review and trade picks. The $1 replay cap applies.
#   6. Restore: removes the eval containers (their volumes are kept), renames the held containers back,
#      starts only the ones that were running, node by node (1, 2, 5), waits for 5 nodes UN, and puts the
#      demo's image tags back. From the first image build on, restore runs on any failure or Ctrl-C too.
#      Exits non-zero if the ring is not 5 UN afterwards.
#   7. Commits the result JSONs to the PR branch and pushes them.
#
# 1Password popups: 0 (the OpenRouter key is read from .env by the replay container). Expected time: 2 to 3 h,
# with the PC's demo nodes down for about 1.5 to 2 h of that.
set -euo pipefail
# Git Bash would otherwise rewrite container paths such as /data/raw/gtfs into Windows paths.
export MSYS_NO_PATHCONV=1

MAIN=$(pwd)
BRANCH=claude/project-thread-pkzoom
WT="$MAIN/../COMP_6231_Project-eval"
WORK="$HOME/comp6231-eval"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
LOG="$WORK/eval-run-$STAMP.log"
HELD_IDS="$WORK/held-$STAMP.txt"
DEMO_NODES=(1 2 5)
EVAL_NODES=(1 2 3 4)
DAYS_ALL=2026-08-18,2026-08-20,2026-08-24,2026-08-26,2026-08-27
DAYS_AI=2026-08-20,2026-08-26,2026-08-27
GTFS_URL=https://www.stm.info/sites/default/files/gtfs/gtfs_stm.zip
HELD=0
NETWORK_CREATED=0
HOLD_START=""
mkdir -p "$WORK"
# tee ignores Ctrl-C, so the log stays open while restore runs.
exec > >(trap '' INT TERM; exec tee -a "$LOG") 2>&1
say() { echo "[$(date -u +%H:%M:%S)] $*"; }
winpath() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }
ring_up() { docker exec comp6231-bixi-cassandra-1 nodetool status 2>/dev/null | grep -c '^UN' || true; }

# ---------- 0. Preflight (read-only) ----------
say "0. Preflight"
[ -f cluster/node.yml ] && [ -f cluster/local.env ] || { echo "Run from the COMP_6231_Project checkout"; exit 1; }
[ "$(ls data/raw/trip_history/*.csv 2>/dev/null | wc -l)" -ge 2 ] || { echo "Need both trip CSVs in data/raw/trip_history"; exit 1; }
ls data/raw/gbfs/station_information/date=2026-11-13/* >/dev/null || { echo "Missing 2026-11-13 station_information"; exit 1; }
ls data/raw/gbfs/station_status/date=2026-11-11/hour=11* >/dev/null || { echo "Missing 2026-11-11 hour 11 station_status"; exit 1; }
grep -q '^HOSTED_LLM_API_KEY=.' .env && grep -q '^HOSTED_LLM_MODEL=.' .env || { echo "Need HOSTED_LLM_MODEL and HOSTED_LLM_API_KEY in .env"; exit 1; }
mem=$(docker info --format '{{.MemTotal}}')
[ "$mem" -ge 20000000000 ] || { echo "Docker has $((mem / 1000000000)) GB; need 20 GB for 4 eval nodes"; exit 1; }
for n in "${DEMO_NODES[@]}"; do
  [ "$(docker ps -q --filter label=com.docker.compose.project=comp6231-bixi-node-$n | wc -l)" -gt 0 ] \
    || { echo "Demo node $n is not running on this PC"; exit 1; }
done
docker exec comp6231-bixi-cassandra-1 nodetool status | tee "$WORK/ring-before-$STAMP.txt"
[ "$(grep -c '^UN' "$WORK/ring-before-$STAMP.txt")" -eq 5 ] || { echo "The ring is not 5 nodes UN now; stopping"; exit 1; }
# Containers the eval cluster will create must not exist yet, other than the demo's own (which get renamed).
for name in cassandra-3 cassandra-4 ray-worker-3 ray-worker-4 cassandra-init trip-data-pipeline demand-forecasting \
            gbfs-snapshot-replay dispatch-replay-scorer; do
  id=$(docker ps -aq --filter "name=^comp6231-bixi-$name$")
  if [ -n "$id" ]; then
    proj=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")
    case " ${DEMO_NODES[*]} " in *" ${proj##*-} "*) ;; *) echo "comp6231-bixi-$name exists (project $proj); remove it first"; exit 1 ;; esac
  fi
done
docker images --format '{{.Repository}}:{{.Tag}} {{.ID}}' | grep '^comp6231-bixi/' > "$WORK/images-before-$STAMP.txt" || true
say "Preflight passed"

# ---------- Worktree and eval compose settings ----------
git fetch -q origin "$BRANCH"
[ -d "$WT" ] || git worktree add -q "$WT" "origin/$BRANCH"
git -C "$WT" checkout -q --detach "origin/$BRANCH"
cd "$WT"
export TRIP_DATA_HOST_DIR GBFS_DATA_HOST_DIR GTFS_DATA_HOST_DIR
TRIP_DATA_HOST_DIR=$(winpath "$MAIN/data/raw/trip_history")
GBFS_DATA_HOST_DIR=$(winpath "$MAIN/data/raw/gbfs")
mkdir -p "$WORK/gtfs" "$WORK/gbfs-ref/station_information"
GTFS_DATA_HOST_DIR=$(winpath "$WORK/gtfs")
cat > "$WORK/eval-volumes.yml" <<'YML'
services:
  cassandra:
    environment:
      CASSANDRA_CLUSTER_NAME: comp6231-bixi-eval
volumes:
  cassandra-data:
    name: comp6231-bixi-eval_cassandra-${NODE_NUMBER}-data
YML
OVERRIDE=$(winpath "$WORK")/eval-volumes.yml
EVAL() { local n=$1; shift; NODE_NUMBER=$n docker compose -p "comp6231-bixi-eval-$n" -f cluster/node.yml \
  -f cluster/one-device.yml -f "$OVERRIDE" --env-file cluster/local.env "$@"; }
# The eval config must never resolve to the demo's volumes or cluster name.
for n in "${EVAL_NODES[@]}"; do
  cfg=$(EVAL "$n" --profile '*' config)
  echo "$cfg" | grep -q "name: comp6231-bixi-eval_cassandra-$n-data" || { echo "Eval node $n volume is not comp6231-bixi-eval_*"; exit 1; }
  echo "$cfg" | grep -q 'comp6231-bixi-cluster_cassandra\|comp6231-bixi-tailnet_cassandra' && { echo "Eval node $n config names a demo volume"; exit 1; }
  echo "$cfg" | grep -q 'CASSANDRA_CLUSTER_NAME: comp6231-bixi-eval' || { echo "Eval node $n cluster name is not comp6231-bixi-eval"; exit 1; }
done

# ---------- 6. Restore (defined here, armed before the first image build) ----------
restore() {
  set +e
  trap '' PIPE INT TERM
  local ok=0
  say "6. Restore"
  cd "$WT"
  for n in 4 3 2 1; do EVAL "$n" --profile '*' down >/dev/null 2>&1; done
  # Leftover eval containers (one-off runs included) are removed so their names are free; volumes stay.
  for n in "${EVAL_NODES[@]}"; do
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=comp6231-bixi-eval-$n")
    [ -n "$ids" ] && docker rm -f $ids >/dev/null
  done
  [ "$NETWORK_CREATED" = 1 ] && docker network rm comp6231-bixi-cluster >/dev/null 2>&1
  if [ "$HELD" = 1 ]; then
    for n in "${DEMO_NODES[@]}"; do
      for id in $(docker ps -aq --filter label=com.docker.compose.project=comp6231-bixi-node-$n); do
        name=$(docker inspect -f '{{.Name}}' "$id"); name=${name#/}
        [ "${name%-hold}" != "$name" ] && docker rename "$id" "${name%-hold}"
      done
      # Start only what was running at hold time, the Tailscale sidecar first.
      ids=$(awk -v n="$n" '$1 == n {print $2}' "$HELD_IDS")
      side=$(docker ps -aq --filter "name=^comp6231-bixi-tailscale-$n$")
      if [ -n "$side" ] && echo "$ids" | grep -q "^${side}"; then docker start "$side" >/dev/null; sleep 5; fi
      [ -n "$ids" ] && docker start $ids >/dev/null
      say "Started node $n; waiting for its Cassandra"
      SECONDS=0
      until docker exec "comp6231-bixi-cassandra-$n" nodetool status 2>/dev/null | grep -q '^UN'; do
        [ $SECONDS -gt 600 ] && { say "Node $n Cassandra not up after 10 min"; break; }
        sleep 10
      done
    done
    SECONDS=0
    until [ "$(ring_up)" -eq 5 ]; do
      [ $SECONDS -gt 900 ] && break
      sleep 15
    done
    docker exec comp6231-bixi-cassandra-1 nodetool status | tee "$WORK/ring-after-$STAMP.txt"
    [ "$(ring_up)" -eq 5 ] || { say "RING NOT 5 UN after restore; check nodetool status above"; ok=1; }
    HELD=0
  fi
  # Put the demo's image tags back, so a later start of a demo node uses the same images as before.
  while read -r ref id; do docker tag "$id" "$ref" 2>/dev/null; done < "$WORK/images-before-$STAMP.txt"
  if [ -n "$HOLD_START" ]; then
    down_minutes=$(( ($(date +%s) - HOLD_START) / 60 ))
    say "Demo nodes 1, 2 and 5 were down for about $down_minutes min"
    [ "$down_minutes" -gt 170 ] && say "Over the 3 h hint window: run nodetool repair on nodes 1, 2 and 5 before the next rehearsal"
  fi
  return $ok
}
on_exit() { local rc=$?; restore || rc=1; exit $rc; }
trap on_exit EXIT

# ---------- 1. Tests and builds (demo still running) ----------
say "1. Tests and builds on $BRANCH"
docker build -q -f common/Dockerfile --target test . >/dev/null
docker build -f dispatch-agents/Dockerfile --target test . 2>&1 | grep -E "passed|failed" || true
docker build -q -f dispatch-agents/Dockerfile --target test . >/dev/null
docker run --rm -v "$(winpath dispatch-agents):/io" ghcr.io/astral-sh/ruff:0.17.2 check
docker run --rm -v "$(winpath dispatch-agents):/io" ghcr.io/astral-sh/ruff:0.17.2 format --check
say "Tests and Ruff passed"
[ -s "$WORK/gtfs/gtfs_stm.zip" ] || curl -fsSL -o "$WORK/gtfs/gtfs_stm.zip" "$GTFS_URL"
cp -r "$MAIN/data/raw/gbfs/station_information/date=2026-11-13" "$WORK/gbfs-ref/station_information/"
REF_DIR=$(winpath "$WORK/gbfs-ref")
EVAL 1 --profile '*' build cassandra ray-worker ray-head trip-data-pipeline demand-forecasting \
  gbfs-snapshot-replay dispatch-replay-scorer
docker tag comp6231-bixi/dispatch-agent:0.1 comp6231-bixi/dispatch-agent:eval
say "Images built (agent image also tagged :eval for the compare and judge scripts)"

# ---------- 2. Hold the demo nodes ----------
say "2. Holding demo nodes 5, 2, 1"
HOLD_START=$(date +%s)
HELD=1
: > "$HELD_IDS"
for n in 5 2 1; do
  ids=$(docker ps -q --no-trunc --filter label=com.docker.compose.project=comp6231-bixi-node-$n)
  for id in $ids; do echo "$n $id" >> "$HELD_IDS"; done
  docker exec "comp6231-bixi-cassandra-$n" nodetool drain || true
  docker stop -t 120 $ids >/dev/null
  for id in $(docker ps -aq --filter label=com.docker.compose.project=comp6231-bixi-node-$n); do
    name=$(docker inspect -f '{{.Name}}' "$id"); name=${name#/}
    [ "${name%-hold}" = "$name" ] && docker rename "$id" "$name-hold"
  done
done

# ---------- 3. Eval cluster and data ----------
say "3. Eval cluster"
docker network inspect comp6231-bixi-cluster >/dev/null 2>&1 || { docker network create comp6231-bixi-cluster >/dev/null; NETWORK_CREATED=1; }
EVAL 1 --profile seed up -d --wait cassandra ray-head ray-worker
for n in 2 3 4; do EVAL "$n" up -d --wait cassandra ray-worker; done
EVAL 1 --profile seed run --rm --no-deps cassandra-init
docker exec comp6231-bixi-cassandra-1 nodetool status
say "Loading trips (about 16 to 25 min)"
GBFS_DATA_HOST_DIR=$REF_DIR EVAL 1 --profile jobs run --rm -e PIPELINE_TRIP_WRITE_YEARS=2026 trip-data-pipeline
say "Start snapshot"
EVAL 1 --profile tools run --rm -e REPLAY_START=2026-11-11T11:00:00Z -e REPLAY_END=2026-11-11T11:15:00Z gbfs-snapshot-replay
say "Forecasts for 17-28 Aug"
EVAL 1 --profile jobs run --rm -e FORECAST_WINDOW_START=2026-08-17T00:00 -e FORECAST_WINDOW_HOURS=288 demand-forecasting

# ---------- 4 and 5. Replays ----------
REPLAY=(-e REPLAY_START=2026-08-18T06:00 -e REPLAY_END=2026-08-18T10:00 -e REPLAY_STATE_AT=2026-11-11T06:15
        -e REPLAY_METRO_GTFS=/data/raw/gtfs/gtfs_stm.zip)
say "4. Replay, 5 mornings, no model"
EVAL 1 --profile tools run --rm "${REPLAY[@]}" -e REPLAY_DAYS=$DAYS_ALL dispatch-replay-scorer
say "5. Replay, 3 mornings, with the model's review and trade picks"
EVAL 1 --profile tools run --rm "${REPLAY[@]}" -e REPLAY_DAYS=$DAYS_AI -e REPLAY_PLAN_REVIEW=true \
  -e REPLAY_TRADE_ADVICE=true dispatch-replay-scorer

# ---------- 6. Restore ----------
trap - EXIT
RING_BAD=0
restore || RING_BAD=1
set -e

# ---------- 7. Results to the PR branch ----------
say "7. Committing results"
mkdir -p results/task-5/eval-run
cp "$WORK"/ring-*-"$STAMP".txt results/task-5/eval-run/
git fetch -q origin "$BRANCH"
# Detached, so this works even when the main checkout has the branch checked out.
git checkout -q --detach FETCH_HEAD
git add results/task-5/replay-score-*.json results/task-5/replay-summary-*.json results/task-5/eval-run/
git commit -q -m "chore(replay): add the evaluation runs over August mornings" -m "Refs: #110, #20"
git push -q origin "HEAD:$BRANCH"
say "Done. Log: $LOG"
[ "$RING_BAD" = 0 ] || { say "Results pushed, but the ring is NOT 5 UN: fix that before the demo"; exit 1; }
