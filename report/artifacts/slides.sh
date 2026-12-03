#!/bin/sh
# Fits each slide PNG on a white 1920x1080 (16:9) canvas with a margin, for Google Slides.
# Runs in the slide fitter of report/docker-compose.yml, after render.sh.
set -eu
cd "$(dirname "$0")/out/slides"
for png in *.png; do
  magick "$png" -resize 1800x980 -background white -gravity center -extent 1920x1080 "$png"
done
