#!/bin/sh
# Renders every diagrams/*.mmd to SVG (viewing), PDF (the LaTeX report) and a PNG at 3x (input to slides).
# Runs inside the diagram renderer in report/docker-compose.yml.
set -eu
cd "$(dirname "$0")"
mkdir -p out
for src in diagrams/*.mmd; do
  name=$(basename "$src" .mmd)
  mmdc -p puppeteer.json -c mermaid.json -b white -i "$src" -o "out/$name.svg"
  mmdc -p puppeteer.json -c mermaid.json -b white -f -i "$src" -o "out/$name.pdf"
  mmdc -p puppeteer.json -c mermaid.json -b white -s 3 -i "$src" -o "out/$name-raw.png"
done
