#!/bin/sh
# This deployment's OA route uses the LAN interface, not the jumbo-frame exit.
set -eu

attempt=0
while [ "$attempt" -lt 30 ]; do
    gateway=$(ip -4 -o route show default dev eth0 | awk '$1 == "default" && $2 == "via" { print $3; exit }')
    if [ -n "$gateway" ]; then
        ip -4 route replace 58.58.113.220/32 via "$gateway" dev eth0 proto static
        exit 0
    fi
    attempt=$((attempt + 1))
    sleep 1
done

echo "Fanwei OA route: eth0 default gateway unavailable" >&2
exit 1
