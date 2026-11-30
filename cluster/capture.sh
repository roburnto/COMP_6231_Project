#!/usr/bin/env bash
# Records the state of the Cassandra nodes on this machine every few seconds during an
# experiment, with event markers, for the fault-tolerance and scaling figures.
#   cluster/capture.sh start [NAME] [INTERVAL_SECONDS]   start recording (defaults: run, 5)
#   cluster/capture.sh mark "node 2 stopped"             add an event marker
#   cluster/capture.sh stop                              stop and finish the capture
# Each tick saves nodetool status, proxyhistograms and netstats for every local Cassandra
# container, and docker stats for every project container, under results/task-4/.
# Across devices, run it on every VM, since all but nodetool status are per node.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT=results/task-4
PID_FILE=$ROOT/.capture.pid
DIR_FILE=$ROOT/.capture.dir
NODE_PATTERN='^comp6231-bixi-cassandra-[0-9]+$'

now() {
  date -u +%Y-%m-%dT%H:%M:%S.%3NZ
}

json_string() {
  # Escapes backslashes and quotes, enough for names and marker text.
  printf '"%s"' "$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')"
}

cassandra_containers() {
  docker ps --format '{{.Names}}' | grep -E "$NODE_PATTERN" | sort || true
}

active_dir() {
  if [[ ! -f $PID_FILE ]] || ! kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "No capture is running. Start one with: $0 start [NAME]" >&2
    exit 1
  fi
  cat "$DIR_FILE"
}

capture_node() {
  local dir=$1 container=$2 time=$3 command
  for command in status proxyhistograms netstats; do
    {
      echo "### sample $time"
      # The container's own heap setting would otherwise apply to nodetool's JVM too.
      docker exec -e MAX_HEAP_SIZE=128m "$container" nodetool "$command" 2>&1 \
        || echo "(nodetool $command failed)"
    } >>"$dir/$container-$command.log"
  done
}

tick() {
  local dir=$1 time container
  time=$(now)
  local running
  running=$(cassandra_containers)
  while read -r container; do
    if ! grep -qx "$container" <<<"$running"; then
      printf '### sample %s\n(container not running)\n' "$time" >>"$dir/$container-status.log"
    fi
  done <"$dir/.containers"
  for container in $running; do
    grep -qx "$container" "$dir/.containers" || echo "$container" >>"$dir/.containers"
    capture_node "$dir" "$container" "$time" &
  done
  docker stats --no-stream --format '{{json .}}' \
    | grep '"Name":"comp6231-bixi-' \
    | sed "s/^{/{\"time\":\"$time\",/" >>"$dir/docker-stats.jsonl" || true
  wait
  echo $(($(cat "$dir/.ticks") + 1)) >"$dir/.ticks"
}

loop() {
  local dir=$1 interval=$2 started elapsed
  while true; do
    started=$(date +%s)
    tick "$dir"
    elapsed=$(($(date +%s) - started))
    if ((elapsed < interval)); then
      sleep $((interval - elapsed))
    fi
  done
}

start() {
  local name=${1:-run} interval=${2:-5}
  if [[ -f $PID_FILE ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    echo "A capture is already running in $(cat "$DIR_FILE"). Stop it first." >&2
    exit 1
  fi
  local stamp dir containers
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  dir=$ROOT/capture-$name-$stamp
  mkdir -p "$dir"
  containers=$(cassandra_containers)
  if [[ -z $containers ]]; then
    echo "No Cassandra containers are running on this machine." >&2
    exit 1
  fi
  echo "$containers" >"$dir/.containers"
  echo 0 >"$dir/.ticks"
  : >"$dir/markers.jsonl"
  local list
  list=$(while read -r container; do json_string "$container" && echo; done <<<"$containers" \
    | paste -sd, -)
  cat >"$dir/capture.json" <<EOF
{
  "name": $(json_string "$name"),
  "deployment": $(json_string "${BIXI_DEPLOYMENT:-one-device}"),
  "host": $(json_string "$(hostname)"),
  "interval_seconds": $interval,
  "started_at": "$(now)",
  "ended_at": null,
  "samples": null,
  "markers": null,
  "cassandra_containers": [$list]
}
EOF
  nohup "$0" _loop "$dir" "$interval" >"$dir/capture.log" 2>&1 &
  echo $! >"$PID_FILE"
  echo "$dir" >"$DIR_FILE"
  echo "Capturing to $dir every ${interval}s"
}

mark() {
  local dir event=${1:?give the event text}
  dir=$(active_dir)
  printf '{"time":"%s","event":%s}\n' "$(now)" "$(json_string "$event")" >>"$dir/markers.jsonl"
  echo "Marked: $event"
}

stop() {
  local dir
  dir=$(active_dir)
  kill "$(cat "$PID_FILE")"
  rm -f "$PID_FILE" "$DIR_FILE"
  local samples markers
  samples=$(cat "$dir/.ticks")
  markers=$(wc -l <"$dir/markers.jsonl" | tr -d ' ')
  sed -i \
    -e "s/\"ended_at\": null/\"ended_at\": \"$(now)\"/" \
    -e "s/\"samples\": null/\"samples\": $samples/" \
    -e "s/\"markers\": null/\"markers\": $markers/" \
    "$dir/capture.json"
  rm -f "$dir/.ticks" "$dir/.containers"
  echo "Stopped after $samples samples and $markers markers: $dir"
}

case "${1:-}" in
  start) start "${2:-}" "${3:-}" ;;
  mark) mark "${2:-}" ;;
  stop) stop ;;
  _loop) loop "$2" "$3" ;;
  *)
    echo "usage: $0 start [NAME] [INTERVAL_SECONDS] | mark EVENT | stop" >&2
    exit 2
    ;;
esac
