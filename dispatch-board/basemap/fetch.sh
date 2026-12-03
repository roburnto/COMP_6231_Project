#!/usr/bin/env bash
# Downloads the street map of Montréal for the demo console's map page, once, before building the
# board image. It cuts the island and Longueuil out of Protomaps' daily OpenStreetMap basemap with
# the pmtiles tool in Docker, so nothing is installed on the host, and writes montreal.pmtiles
# beside this script. The file is not tracked by git; the board image copies it in, and the map
# then works with no internet. Map data (c) OpenStreetMap contributors, ODbL.
#
# Usage: dispatch-board/basemap/fetch.sh [MAXZOOM]   (default 14, about street level)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
maxzoom="${1:-14}"
# West, south, east, north: the island of Montréal, Laval's shore and Longueuil.
bbox="-73.99,45.40,-73.45,45.72"
image="protomaps/go-pmtiles:v1.31.2"

# Protomaps keeps the daily builds of the past week, so try the newest first.
for days_ago in 1 2 3 4 5 6 7; do
  day="$(date -u -d "-${days_ago} day" +%Y%m%d)"
  echo "Trying the ${day} build"
  # Git Bash on Windows would rewrite the /out paths into Windows paths, so path conversion is off.
  if MSYS_NO_PATHCONV=1 docker run --rm -v "${here}:/out" "${image}" extract \
      "https://build.protomaps.com/${day}.pmtiles" /out/montreal.pmtiles.part \
      --bbox="${bbox}" --maxzoom="${maxzoom}"; then
    mv "${here}/montreal.pmtiles.part" "${here}/montreal.pmtiles"
    echo "Wrote ${here}/montreal.pmtiles ($(du -h "${here}/montreal.pmtiles" | cut -f1))"
    exit 0
  fi
  rm -f "${here}/montreal.pmtiles.part"
done
echo "No Protomaps build of the past week could be read" >&2
exit 1
