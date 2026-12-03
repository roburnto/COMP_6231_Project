#!/bin/sh
# Fits each rendered PNG on a white 1920x1080 (16:9) canvas with a margin, for Google Slides.
# Runs inside the slide fitter in report/docker-compose.yml, after render.sh.
set -eu
cd "$(dirname "$0")/out"
for raw in *-raw.png; do
  name=${raw%-raw.png}
  magick "$raw" -resize 1800x980 -background white -gravity center -extent 1920x1080 "$name-slide.png"
  rm "$raw"
done
