#!/bin/sh
# Prints each report figure's width and the size its 13 pt text prints at in the PVLDB layout:
# one column is 241 pt wide and two columns 506 pt. Aim for 7 pt or more at the planned width.
set -eu
cd "$(dirname "$0")/out/report"
printf '%-20s %6s %9s %9s\n' figure width_px column_pt full_pt
for svg in *.svg; do
  w=$(sed -n 's/.*<svg[^>]*width="\([0-9.]*\)px".*/\1/p' "$svg" | head -1)
  awk -v n="${svg%.svg}" -v w="$w" 'BEGIN { c = 13 * 241 / w; f = 13 * 506 / w; if (c > 13) c = 13; if (f > 13) f = 13; printf "%-20s %6d %9.1f %9.1f\n", n, w, c, f }'
done
