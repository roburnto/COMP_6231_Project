#!/usr/bin/env bash
# The evaluation in one command: replays of real mornings, event afternoons and fireworks nights
# under each dispatch policy, with or without the model, then a model comparison on suspect
# stations and its judging.
#
#   bash scripts/eval/run.sh config              # print the settings, run nothing
#   bash scripts/eval/run.sh replay [flags]      # load a separate eval cluster and replay
#   bash scripts/eval/run.sh compare [flags]     # ask several models about suspects, on the live ring
#   bash scripts/eval/run.sh judge FILE [flags]  # score that comparison against BIXI's later flags
#
# Settings live in scripts/eval/eval.env, and everything is off by default (EVAL_ENABLED=false,
# EVAL_STOP_DEMO=false, EVAL_AI=false). Run from Git Bash or a Linux shell at the root of a
# checkout; it tests and runs the code checked out there. 1Password popups: none, since the
# model key is read from .env by the containers.
#
# Flags: --enable, --stop-demo, --ai, --no-ai, --days D1,D2, --ai-days D1,D2,
#        --windows GROUPS, --ai-windows GROUPS, --moves-per-truck N, --holdout DATE,
#        --policies P1,P2, --ai-policies review,trades,orchestrated,loans,bids,live,
#        --cost-cap USD,
#        --nodes N, --no-load, --forecast, --no-forecast, --no-tests, --push BRANCH,
#        --config FILE
set -euo pipefail
# Git Bash would otherwise rewrite container paths such as /data/raw/gtfs into Windows paths.
export MSYS_NO_PATHCONV=1

HERE=$(cd "$(dirname "$0")" && pwd)
CMD=${1:-help}
[ $# -gt 0 ] && shift
JUDGE_FILE=""
if [ "$CMD" = judge ] && [ $# -gt 0 ] && [ "${1#--}" = "$1" ]; then JUDGE_FILE=$1; shift; fi

# ---------- Settings: flags over the environment over eval.env ----------
declare -A FLAG=()
CONFIG="$HERE/eval.env"
while [ $# -gt 0 ]; do
  case $1 in
    --enable) FLAG[EVAL_ENABLED]=true ;;
    --stop-demo) FLAG[EVAL_STOP_DEMO]=true ;;
    --ai) FLAG[EVAL_AI]=true ;;
    --no-ai) FLAG[EVAL_AI]=false ;;
    --days) FLAG[EVAL_DAYS]=$2; shift ;;
    --ai-days) FLAG[EVAL_AI_DAYS]=$2; shift ;;
    --windows) FLAG[EVAL_WINDOWS]=$2; shift ;;
    --ai-windows) FLAG[EVAL_AI_WINDOWS]=$2; shift ;;
    --moves-per-truck) FLAG[EVAL_MOVES_PER_TRUCK]=$2; shift ;;
    --holdout) FLAG[EVAL_FORECAST_TEST_START]=$2; shift ;;
    --policies) FLAG[EVAL_POLICIES]=$2; shift ;;
    --ai-policies) FLAG[EVAL_AI_POLICIES]=$2; shift ;;
    --cost-cap) FLAG[EVAL_COST_CAP_USD]=$2; shift ;;
    --nodes) FLAG[EVAL_NODES]=$2; shift ;;
    --no-load) FLAG[EVAL_LOAD]=false ;;
    --forecast) FLAG[EVAL_FORECAST]=true ;;
    --no-forecast) FLAG[EVAL_FORECAST]=false ;;
    --no-tests) FLAG[EVAL_TESTS]=false ;;
    --push) FLAG[EVAL_PUSH_BRANCH]=$2; shift ;;
    --config) CONFIG=$2; shift ;;
    *) echo "Unknown flag $1 (see the top of $0)"; exit 2 ;;
  esac
  shift
done
[ -f "$CONFIG" ] || { echo "No settings file $CONFIG"; exit 2; }
while IFS='=' read -r key value; do
  case $key in EVAL_*) [ -z "${!key+set}" ] && export "$key=${value%$'\r'}" ;; esac
done < <(grep -E '^EVAL_[A-Z_]+=' "$CONFIG")
for key in "${!FLAG[@]}"; do export "$key=${FLAG[$key]}"; done
# Retraining and forecasting follow EVAL_LOAD unless set, so --no-load --forecast reuses the
# loaded trips and start state but trains and forecasts again.
export EVAL_FORECAST=${EVAL_FORECAST:-$EVAL_LOAD}

is_true() { case ${1,,} in true|1|yes) return 0 ;; *) return 1 ;; esac; }
has() { case ",$1," in *",$2,"*) return 0 ;; *) return 1 ;; esac; }
say() { echo "[$(date -u +%H:%M:%S)] $*"; }
winpath() { (cd "$1" && (pwd -W 2>/dev/null || pwd)); }

print_config() {
  echo "Settings ($CONFIG, then the environment, then flags):"
  env | grep -E '^EVAL_' | sort | sed 's/^/  /'
}

case $CMD in
  config) print_config; exit 0 ;;
  replay|compare|judge) ;;
  *) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac
print_config
is_true "$EVAL_ENABLED" || {
  echo "The evaluation is off. Set EVAL_ENABLED=true in scripts/eval/eval.env, or pass --enable."
  exit 1
}
[ -f cluster/node.yml ] && [ -f cluster/local.env ] || { echo "Run from the root of the COMP_6231_Project checkout"; exit 1; }

ROOT=$(pwd)
WORK="$HOME/comp6231-eval"
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$WORK" results/task-5
LOG="$WORK/$CMD-$STAMP.log"
MARK="$WORK/start-$STAMP"
: > "$MARK"
# tee ignores Ctrl-C, so the log stays open while the restore runs.
exec > >(trap '' INT TERM; exec tee -a "$LOG") 2>&1

# Commits the result files written since this run started to EVAL_PUSH_BRANCH, if set.
publish() {
  local files message=$1 extra=${2:-}
  files=$(find results/task-5 -maxdepth 1 -name '*.json' -newer "$MARK" | sort)
  [ -n "$extra" ] && files=$(printf '%s\n%s\n' "$files" "$extra" | sort -u | sed '/^$/d')
  [ -n "$files" ] || { say "No new result files"; return 0; }
  say "New result files:"; echo "$files" | sed 's/^/  /'
  [ -n "$EVAL_PUSH_BRANCH" ] || { say "EVAL_PUSH_BRANCH is empty, so they stay here uncommitted"; return 0; }
  local tree="$WORK/push-$STAMP"
  git fetch -q origin "$EVAL_PUSH_BRANCH"
  git worktree add -q --detach "$tree" FETCH_HEAD
  for f in $files; do mkdir -p "$tree/$(dirname "$f")"; cp "$f" "$tree/$f"; git -C "$tree" add "$f"; done
  git -C "$tree" commit -q -m "$message" -m "Refs: #110, #111, #20"
  git -C "$tree" push -q origin "HEAD:$EVAL_PUSH_BRANCH"
  git worktree remove --force "$tree"
  say "Pushed to $EVAL_PUSH_BRANCH"
}

# Runs a dispatch-agent tool (first argument) on the live ring, with docker run options after it,
# through a running agent's network and Cassandra settings.
live_tool() {
  local tool=$1 agent image envf net
  shift
  agent=$(docker ps --format '{{.Names}}' | grep -E '^comp6231-bixi-dispatch-agent-[0-9]+$' | sort | head -1)
  [ -n "$agent" ] || { echo "No dispatch agent runs on this machine"; exit 1; }
  image=comp6231-bixi/dispatch-agent:eval
  docker image inspect "$image" >/dev/null 2>&1 || image=$(docker inspect -f '{{.Config.Image}}' "$agent")
  envf=$(mktemp)
  # Only the Cassandra settings are copied from the agent, never its keys.
  docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$agent" | grep '^CASSANDRA_' > "$envf"
  net=$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$agent")
  say "Using $agent's network and image $image"
  docker run --rm --network "$net" --env-file "$envf" -e RESULTS_DIR=/results/task-5 \
    -v "$(winpath results/task-5):/results/task-5" "$@" "$image" "$tool"
  local rc=$?
  rm -f "$envf"
  return $rc
}

# ---------- compare ----------
if [ "$CMD" = compare ]; then
  grep -q '^HOSTED_LLM_API_KEY=.' .env 2>/dev/null || { echo "Need HOSTED_LLM_API_KEY in .env"; exit 1; }
  live_tool bixi-compare-models --env-file .env -e HOSTED_LLM_COMPARE_MODELS="$EVAL_COMPARE_MODELS" \
    -e COMPARE_SUSPECTS="$EVAL_COMPARE_SUSPECTS"
  publish "chore(anomaly): add a model comparison on suspect stations"
  say "Judge it at least $EVAL_JUDGE_HOURS h from now: bash scripts/eval/run.sh judge <that file> --enable"
  exit 0
fi

# ---------- judge ----------
if [ "$CMD" = judge ]; then
  [ -n "$JUDGE_FILE" ] || { echo "Give the model-compare file name: run.sh judge model-compare-<stamp>.json"; exit 2; }
  JUDGE_FILE=$(basename "$JUDGE_FILE")
  [ -f "results/task-5/$JUDGE_FILE" ] || { echo "No results/task-5/$JUDGE_FILE"; exit 1; }
  live_tool bixi-judge-anomalies -e JUDGE_REPORT="$JUDGE_FILE" -e JUDGE_WINDOW_HOURS="$EVAL_JUDGE_HOURS"
  publish "chore(anomaly): add the judged model comparison" "results/task-5/$JUDGE_FILE"
  exit 0
fi

# ---------- replay ----------
[ "$EVAL_NODES" -ge 3 ] || { echo "EVAL_NODES must be at least 3"; exit 1; }
EVAL_IDS=$(seq 1 "$EVAL_NODES")
# Days of name@HH:MM-HH:MM@day,day groups separated by ";", one per line.
window_days() { echo "$1" | tr ';' '\n' | sed -n 's/^[^@]*@[^@]*@//p' | tr ',' '\n' | tr -d ' \r'; }
# The same groups as local day-start/day-end ranges, one per line, for FORECAST_RANGES.
window_ranges() {
  local name hours days day
  echo "$1" | tr ';' '\n' | tr -d ' \r' | while IFS=@ read -r name hours days; do
    for day in $(echo "$days" | tr ',' ' '); do echo "${day}T${hours%-*}/${day}T${hours#*-}"; done
  done
}
# Named groups replace EVAL_DAYS and EVAL_HOURS, for the runs with and without the model.
if [ -n "${EVAL_WINDOWS:-}" ]; then
  plain_days=$(window_days "$EVAL_WINDOWS" | sed '/^$/d' | sort -u | paste -sd, -)
  ai_source=${EVAL_AI_WINDOWS:-$EVAL_WINDOWS}
  ai_days=$(window_days "$ai_source" | sed '/^$/d' | sort -u | paste -sd, -)
  plain_ranges=$(window_ranges "$EVAL_WINDOWS")
  ai_ranges=$(window_ranges "$ai_source")
else
  plain_days=$EVAL_DAYS
  ai_days=$EVAL_AI_DAYS
  plain_ranges=$(window_ranges "days@$EVAL_HOURS@$EVAL_DAYS")
  ai_ranges=$(window_ranges "days@$EVAL_HOURS@$EVAL_AI_DAYS")
fi
first_day=${plain_days%%,*}
all_days=$(echo "$plain_days,$(is_true "$EVAL_AI" && echo "$ai_days")" | tr ',' '\n' | sed '/^$/d' | sort -u)
window_first=$(echo "$all_days" | head -1)
# Forecasts only for the hours the replays read: each window's own hours, with no lead-in, since
# the replay reads the forecast of the hour each cycle falls in.
forecast_ranges=$(printf '%s\n%s\n' "$plain_ranges" "$(is_true "$EVAL_AI" && echo "$ai_ranges")" \
  | sed '/^$/d' | sort -u | paste -sd, -)
start_time=${EVAL_HOURS%-*}
end_time=${EVAL_HOURS#*-}
snap_start=${EVAL_STATE_SNAPSHOT%/*}
snap_end=${EVAL_STATE_SNAPSHOT#*/}
review=false; trades=false; orchestrated=false; loans=false; bids=false; live=false
if is_true "$EVAL_AI"; then
  has "$EVAL_AI_POLICIES" review && review=true
  has "$EVAL_AI_POLICIES" trades && trades=true
  has "$EVAL_AI_POLICIES" orchestrated && orchestrated=true
  has "$EVAL_AI_POLICIES" loans && loans=true
  has "$EVAL_AI_POLICIES" bids && bids=true
  has "$EVAL_AI_POLICIES" live && live=true
fi
# The model's loans are compared with the rules' loans on the same windows, so a gain is not
# only from moving trucks between zones.
ai_base=agents
[ "$loans" = true ] && ai_base=$ai_base,agents-loans
# The hold-back rule alone, beside agents, so the rule's own effect is known.
[ "$bids" = true ] && ai_base=$ai_base,agents-holdback
# --days with groups set would be ignored, so say so instead.
[ -n "${FLAG[EVAL_DAYS]:-}" ] && [ -n "${EVAL_WINDOWS:-}" ] && { echo "--days needs --windows \"\" while EVAL_WINDOWS is set"; exit 2; }
# A forecast holdout trains the demand model only on days before it, so it has never seen the
# days it forecasts. Empty keeps the forecasting default (training up to 2026-08-01).
HOLDOUT=()
if [ -n "${EVAL_FORECAST_TEST_START:-}" ]; then
  [[ ! "$EVAL_FORECAST_TEST_START" > "$window_first" ]] \
    || { echo "EVAL_FORECAST_TEST_START must be on or before the first replayed day, $window_first"; exit 1; }
  HOLDOUT=(-e FORECAST_TEST_START="$EVAL_FORECAST_TEST_START")
fi

say "0. Preflight (read-only)"
if is_true "$EVAL_LOAD"; then
  [ "$(ls data/raw/trip_history/*.csv 2>/dev/null | wc -l)" -ge 2 ] || { echo "Need both trip CSVs in data/raw/trip_history"; exit 1; }
  ls "data/raw/gbfs/station_information/date=$EVAL_STATIONS_DATE"/* >/dev/null || { echo "Missing station_information for $EVAL_STATIONS_DATE"; exit 1; }
  snap_hour=$(date -u -d "$snap_start" +%Y-%m-%d/hour=%H)
  ls "data/raw/gbfs/station_status/date=${snap_hour%%/*}/${snap_hour#*/}"* >/dev/null || { echo "Missing station_status for $snap_start"; exit 1; }
else
  for n in $EVAL_IDS; do
    docker volume inspect "comp6231-bixi-eval_cassandra-$n-data" >/dev/null 2>&1 \
      || { echo "EVAL_LOAD=false needs the eval volumes of an earlier run"; exit 1; }
  done
fi
if is_true "$EVAL_AI"; then
  grep -q '^HOSTED_LLM_API_KEY=.' .env 2>/dev/null && grep -q '^HOSTED_LLM_MODEL=.' .env \
    || { echo "EVAL_AI=true needs HOSTED_LLM_MODEL and HOSTED_LLM_API_KEY in .env"; exit 1; }
fi
mem=$(docker info --format '{{.MemTotal}}')
[ "$mem" -ge $(( EVAL_NODES * 5000000000 )) ] || { echo "Docker has $((mem / 1000000000)) GB; need about $((EVAL_NODES * 5)) GB"; exit 1; }
# Demo nodes running on this machine, by node number.
DEMO=$(docker ps --format '{{.Label "com.docker.compose.project"}}' | sed -n 's/^comp6231-bixi-node-\([0-9]*\)$/\1/p' | sort -un | tr '\n' ' ')
RING_BEFORE=0
if [ -n "$DEMO" ]; then
  is_true "$EVAL_STOP_DEMO" || {
    echo "Demo nodes $DEMO run on this machine, and EVAL_STOP_DEMO is false, so nothing was changed."
    echo "Set EVAL_STOP_DEMO=true, or pass --stop-demo, to stop them for the run and restart them after."
    exit 1
  }
  seed=${DEMO%% *}
  docker exec "comp6231-bixi-cassandra-$seed" nodetool status | tee "$WORK/ring-before-$STAMP.txt"
  RING_BEFORE=$(grep -c '^UN' "$WORK/ring-before-$STAMP.txt" || true)
fi
# Any other container with an eval container's name must not exist.
for n in $EVAL_IDS; do
  for name in "cassandra-$n" "ray-worker-$n"; do
    id=$(docker ps -aq --filter "name=^comp6231-bixi-$name$")
    [ -z "$id" ] && continue
    proj=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")
    case $proj in comp6231-bixi-node-*) [ -n "$DEMO" ] && continue ;; esac
    echo "comp6231-bixi-$name exists (project $proj); stop and remove it first"; exit 1
  done
done
docker images --format '{{.Repository}}:{{.Tag}} {{.ID}}' | grep '^comp6231-bixi/' > "$WORK/images-before-$STAMP.txt" || true

GTFS_DIR="$WORK/gtfs"
REF="$WORK/gbfs-ref-$EVAL_STATIONS_DATE"
mkdir -p "$GTFS_DIR" "$REF/station_information"
export TRIP_DATA_HOST_DIR GBFS_DATA_HOST_DIR GTFS_DATA_HOST_DIR
TRIP_DATA_HOST_DIR=$(winpath data/raw/trip_history)
GBFS_DATA_HOST_DIR=$(winpath data/raw/gbfs)
GTFS_DATA_HOST_DIR=$(winpath "$GTFS_DIR")
cat > "$WORK/eval-compose.yml" <<'YML'
services:
  cassandra:
    environment:
      CASSANDRA_CLUSTER_NAME: comp6231-bixi-eval
volumes:
  cassandra-data:
    name: comp6231-bixi-eval_cassandra-${NODE_NUMBER}-data
YML
OVERRIDE=$(winpath "$WORK")/eval-compose.yml
EVAL() { local n=$1; shift; NODE_NUMBER=$n docker compose -p "comp6231-bixi-eval-$n" -f cluster/node.yml \
  -f cluster/one-device.yml -f "$OVERRIDE" --env-file cluster/local.env "$@"; }
# The eval cluster must never resolve to a demo volume or cluster name.
for n in $EVAL_IDS; do
  cfg=$(EVAL "$n" --profile '*' config)
  echo "$cfg" | grep -q "name: comp6231-bixi-eval_cassandra-$n-data" || { echo "Eval node $n volume is not comp6231-bixi-eval_*"; exit 1; }
  ! echo "$cfg" | grep -q 'comp6231-bixi-cluster_cassandra\|comp6231-bixi-tailnet_cassandra' || { echo "Eval node $n names a demo volume"; exit 1; }
  echo "$cfg" | grep -q 'CASSANDRA_CLUSTER_NAME: comp6231-bixi-eval' || { echo "Eval node $n cluster name is not comp6231-bixi-eval"; exit 1; }
done
say "Preflight passed"

HELD=0
HELD_IDS="$WORK/held-$STAMP.txt"
NETWORK_CREATED=0
HOLD_START=""
restore() {
  set +e
  trap '' PIPE INT TERM
  local ok=0 n ids id name side
  say "Restore"
  cd "$ROOT"
  for n in $(echo "$EVAL_IDS" | sort -rn); do EVAL "$n" --profile '*' down >/dev/null 2>&1; done
  # Leftover eval containers (one-off runs included) are removed so their names are free; volumes stay.
  for n in $EVAL_IDS; do
    ids=$(docker ps -aq --filter "label=com.docker.compose.project=comp6231-bixi-eval-$n")
    [ -n "$ids" ] && docker rm -f $ids >/dev/null
  done
  [ "$NETWORK_CREATED" = 1 ] && docker network rm comp6231-bixi-cluster >/dev/null 2>&1
  if [ "$HELD" = 1 ]; then
    for n in $DEMO; do
      for id in $(docker ps -aq --filter "label=com.docker.compose.project=comp6231-bixi-node-$n"); do
        name=$(docker inspect -f '{{.Name}}' "$id"); name=${name#/}
        [ "${name%-hold}" != "$name" ] && docker rename "$id" "${name%-hold}"
      done
      # Only what was running at hold time, the Tailscale sidecar first.
      ids=$(awk -v n="$n" '$1 == n {print $2}' "$HELD_IDS")
      side=$(docker ps -aq --no-trunc --filter "name=^comp6231-bixi-tailscale-$n$")
      if [ -n "$side" ] && echo "$ids" | grep -q "^$side$"; then docker start "$side" >/dev/null; sleep 5; fi
      [ -n "$ids" ] && docker start $ids >/dev/null
      say "Started node $n; waiting for its Cassandra"
      SECONDS=0
      until docker exec "comp6231-bixi-cassandra-$n" nodetool status 2>/dev/null | grep -q '^UN'; do
        [ $SECONDS -gt 600 ] && { say "Node $n Cassandra not up after 10 min"; break; }
        sleep 10
      done
    done
    SECONDS=0
    until [ "$(docker exec "comp6231-bixi-cassandra-$seed" nodetool status 2>/dev/null | grep -c '^UN')" -ge "$RING_BEFORE" ]; do
      [ $SECONDS -gt 900 ] && break
      sleep 15
    done
    docker exec "comp6231-bixi-cassandra-$seed" nodetool status | tee "$WORK/ring-after-$STAMP.txt"
    [ "$(grep -c '^UN' "$WORK/ring-after-$STAMP.txt")" -ge "$RING_BEFORE" ] \
      || { say "THE RING HAS FEWER NODES UN THAN BEFORE ($RING_BEFORE); check nodetool status above"; ok=1; }
    HELD=0
  fi
  # The demo's image tags go back, so a later start of a demo node uses the same images.
  while read -r ref id; do docker tag "$id" "$ref" 2>/dev/null; done < "$WORK/images-before-$STAMP.txt"
  if [ -n "$HOLD_START" ]; then
    local down=$(( ($(date +%s) - HOLD_START) / 60 ))
    say "Demo nodes $DEMO were down for about $down min"
    [ "$down" -gt 170 ] && say "Over the 3 h hint window: run nodetool repair on nodes $DEMO before the next rehearsal"
  fi
  return $ok
}
on_exit() { local rc=$?; restore || rc=1; exit $rc; }
trap on_exit EXIT

if is_true "$EVAL_TESTS"; then
  say "1. Tests and Ruff, while the demo still runs"
  docker build -q -f common/Dockerfile --target test . >/dev/null
  docker build -q -f dispatch-agents/Dockerfile --target test . >/dev/null
  docker run --rm -v "$(winpath dispatch-agents):/io" ghcr.io/astral-sh/ruff:0.17.2 check
  docker run --rm -v "$(winpath dispatch-agents):/io" ghcr.io/astral-sh/ruff:0.17.2 format --check
  say "Tests and Ruff passed"
fi
if has "$EVAL_POLICIES" bixi-priority && [ ! -s "$GTFS_DIR/gtfs_stm.zip" ]; then
  # A Windows-style path, since Git Bash may run Windows' own curl, which reads /c/... wrongly.
  curl -fsSL -o "$(winpath "$GTFS_DIR")/gtfs_stm.zip" "$EVAL_GTFS_URL"
  [ -s "$GTFS_DIR/gtfs_stm.zip" ] || { echo "Could not download the metro GTFS to $GTFS_DIR"; exit 1; }
fi
cp -r "data/raw/gbfs/station_information/date=$EVAL_STATIONS_DATE" "$REF/station_information/" 2>/dev/null || true
EVAL 1 --profile '*' build cassandra ray-worker ray-head trip-data-pipeline demand-forecasting \
  gbfs-snapshot-replay dispatch-replay-scorer
docker tag comp6231-bixi/dispatch-agent:0.1 comp6231-bixi/dispatch-agent:eval
say "Images built (the agent image is also tagged :eval for compare and judge)"

if [ -n "$DEMO" ]; then
  say "2. Stopping demo nodes $DEMO for the run"
  HOLD_START=$(date +%s)
  HELD=1
  : > "$HELD_IDS"
  for n in $(echo "$DEMO" | tr ' ' '\n' | sed '/^$/d' | sort -rn); do
    ids=$(docker ps -q --no-trunc --filter "label=com.docker.compose.project=comp6231-bixi-node-$n")
    for id in $ids; do echo "$n $id" >> "$HELD_IDS"; done
    docker exec "comp6231-bixi-cassandra-$n" nodetool drain || true
    docker stop -t 120 $ids >/dev/null
    # Renamed, so the eval cluster can use the names while these keep their exact config.
    for id in $(docker ps -aq --filter "label=com.docker.compose.project=comp6231-bixi-node-$n"); do
      name=$(docker inspect -f '{{.Name}}' "$id"); name=${name#/}
      [ "${name%-hold}" = "$name" ] && docker rename "$id" "$name-hold"
    done
  done
fi

say "3. Eval cluster of $EVAL_NODES nodes"
docker network inspect comp6231-bixi-cluster >/dev/null 2>&1 || { docker network create comp6231-bixi-cluster >/dev/null; NETWORK_CREATED=1; }
EVAL 1 --profile seed up -d --wait cassandra ray-head ray-worker
for n in $(echo "$EVAL_IDS" | tail -n +2); do EVAL "$n" up -d --wait cassandra ray-worker; done
docker exec comp6231-bixi-cassandra-1 nodetool status
if is_true "$EVAL_LOAD"; then
  EVAL 1 --profile seed run --rm --no-deps cassandra-init
  say "Loading 2026 trips (about 16 to 25 min)"
  GBFS_DATA_HOST_DIR=$(winpath "$REF") EVAL 1 --profile jobs run --rm -e PIPELINE_TRIP_WRITE_YEARS=2026 trip-data-pipeline
  say "Start state from $snap_start"
  EVAL 1 --profile tools run --rm -e REPLAY_START="$snap_start" -e REPLAY_END="$snap_end" gbfs-snapshot-replay
fi
if is_true "$EVAL_FORECAST"; then
  say "Training and forecasts for $(echo "$forecast_ranges" | tr ',' '\n' | wc -l) windows, holdout from ${EVAL_FORECAST_TEST_START:-the default}"
  EVAL 1 --profile jobs run --rm -e FORECAST_RANGES="$forecast_ranges" "${HOLDOUT[@]}" demand-forecasting
fi

# Every policy, the baselines included, routes its moves through the same truck router, so
# chaining stops changes every policy alike.
REPLAY=(-e REPLAY_START="${first_day}T$start_time" -e REPLAY_END="${first_day}T$end_time"
        -e REPLAY_STATE_AT="$EVAL_STATE_AT" -e AGENT_MOVES_PER_TRUCK="${EVAL_MOVES_PER_TRUCK:-3}")
has "$EVAL_POLICIES" bixi-priority && REPLAY+=(-e REPLAY_METRO_GTFS=/data/raw/gtfs/gtfs_stm.zip)
if [ -n "$EVAL_POLICIES" ]; then
  say "4. Replay of ${EVAL_WINDOWS:-$EVAL_DAYS} without a model: $EVAL_POLICIES"
  EVAL 1 --profile tools run --rm "${REPLAY[@]}" -e REPLAY_DAYS="$EVAL_DAYS" \
    -e REPLAY_WINDOWS="${EVAL_WINDOWS:-}" -e REPLAY_POLICIES="$EVAL_POLICIES" dispatch-replay-scorer
fi
if [ "$review" = true ] || [ "$trades" = true ] || [ "$orchestrated" = true ] || [ "$loans" = true ] \
  || [ "$bids" = true ] || [ "$live" = true ]; then
  ai_windows=""
  [ -n "${EVAL_WINDOWS:-}" ] && ai_windows=$ai_source
  say "5. Replay of ${ai_windows:-$EVAL_AI_DAYS} with the model ($EVAL_AI_POLICIES), capped at \$$EVAL_COST_CAP_USD"
  EVAL 1 --profile tools run --rm "${REPLAY[@]}" -e REPLAY_DAYS="$EVAL_AI_DAYS" -e REPLAY_WINDOWS="$ai_windows" \
    -e REPLAY_POLICIES="$ai_base" -e REPLAY_PLAN_REVIEW="$review" -e REPLAY_TRADE_ADVICE="$trades" \
    -e REPLAY_ZONE_ALERTS="$orchestrated" -e REPLAY_LOAN_ADVICE="$loans" \
    -e REPLAY_BID_ADVICE="$bids" -e REPLAY_LIVE="$live" \
    -e AI_COST_CAP_USD="$EVAL_COST_CAP_USD" -e AI_CLUSTER_COST_CAP_USD="$EVAL_COST_CAP_USD" \
    dispatch-replay-scorer
  # Any summary of the model's run holds the whole run's spend in its "ai" part.
  summary=$(grep -l '"ai": {' $(find results/task-5 -maxdepth 1 -name 'replay-summary-*.json' -newer "$MARK") /dev/null 2>/dev/null | head -1 || true)
  if [ -n "$summary" ]; then
    # The model's spend for the run, from the summary's "ai" counters.
    echo "  Model use for the run (from $summary):"
    for field in calls fallbacks prompt_tokens completion_tokens cost_usd; do
      printf '  %s: %s\n' "$field" "$(grep -o "\"$field\": *[0-9.e+-]*" "$summary" | head -1 | sed 's/.*: *//')"
    done
  fi
fi

trap - EXIT
RING_BAD=0
restore || RING_BAD=1
set -e
publish "chore(replay): add replay results"
say "Done. Log: $LOG"
[ "$RING_BAD" = 0 ] || { say "The ring has fewer nodes UN than before: fix that before the demo"; exit 1; }
