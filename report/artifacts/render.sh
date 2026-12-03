#!/bin/sh
# Renders the UML sources: report figures to SVG and EPS (the LaTeX build converts EPS to PDF),
# and every figure the slides use to PNG at 200 dpi. Runs in the UML renderer of report/docker-compose.yml.
set -eu
cd "$(dirname "$0")"
rm -rf out && mkdir -p out/report out/slides
java -jar /opt/plantuml.jar -tsvg -o ../../out/report uml/report/*.puml
java -jar /opt/plantuml.jar -teps -o ../../out/report uml/report/*.puml
# Slides reuse the report's feature figures and add the views of our own setup in uml/slides/.
java -jar /opt/plantuml.jar -tpng -Sdpi=200 -o ../../out/slides uml/report/*.puml uml/slides/*.puml
