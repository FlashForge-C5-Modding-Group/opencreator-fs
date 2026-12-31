#!/bin/sh
# Notes in install.json which USB installer this OpenCreator is as new as (../installer-version).
# Without it a printer updated from Fluidd or Mainsail keeps the version it was installed with, and
# the installer offers an update that is already there. Runs at boot, also on tunneled printers
# (tunneled.sh), and right after an update brought new startup files (moonraker-repo.sh live).
OC=$(cd "$(dirname "$0")/../.." && pwd) || exit 0
STATE=$OC/install.json
[ -f "$STATE" ] || exit 0       # not installed with the installer, or rolled back to stock

new=$(cat "$OC/startup/installer-version" 2>/dev/null)
case $new in "" | *[!0-9.]*) exit 0 ;; esac
old=$(sed -n 's/^ *"installer_version": *"\([^"]*\)".*/\1/p' "$STATE" | head -n 1)
[ -n "$old" ] && [ "$old" != "$new" ] || exit 0
# A newer installer keeps its own number
newest=$(printf '%s\n%s\n' "$old" "$new" | sort -t. -k1,1n -k2,2n -k3,3n -k4,4n | tail -n 1)
[ "$newest" = "$new" ] || exit 0

sed 's/^\( *"installer_version": *"\)[^"]*/\1'"$new/" "$STATE" > "$STATE.version" &&
    [ -s "$STATE.version" ] && mv "$STATE.version" "$STATE" &&
    echo "installer version: $old -> $new"
