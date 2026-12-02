#!/bin/sh
# Healthy once chrony is synchronised and the clock is within 0.5 s of NTP time.
tracking=$(chronyc -n tracking) || exit 1
echo "$tracking" | grep -q '^Leap status *: Normal' || { echo "not synchronised"; exit 1; }
offset=$(echo "$tracking" | awk '/^System time/ {print $4}')
echo "offset ${offset} s"
awk -v o="$offset" 'BEGIN { exit !(o < 0.5) }'
