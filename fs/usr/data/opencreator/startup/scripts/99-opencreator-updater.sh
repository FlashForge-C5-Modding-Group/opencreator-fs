#!/bin/sh
# OpenCreator Updater: merges opencreator-fs config updates into the live
# config and keeps OpenCreator's own files current, watching the
# opencreator-fs checkout Moonraker's update manager pulls. The work is in
# ../opencreator_updater.py (shared with tunnel SBCs); see
# config-docs/UPDATER.md. Logs to /tmp/opencreator-updater.log.
#
# This loop is the watcher: it checks cheaply every minute and starts Python
# (soc --tick) only when something the updater acts on changed, OC_UPDATE asked,
# or a put-off step is due. A resident Python costs ~17 MB, and 256 MB printers
# often have less than that free.
LOG=/tmp/opencreator-updater.log
HERE=$(cd "$(dirname "$0")/.." && pwd)
SELF=$HERE/scripts/99-opencreator-updater.sh
UPDATER=$HERE/opencreator_updater.py
REPO=/usr/data/opencreator/opencreator-fs
CONFIG=/usr/data/opencreator/klipper/config
REQUEST=/tmp/opencreator-update.request
STATE=/tmp/opencreator-updater.state
export PATH=$PATH:/opt/bin
# FlashForge's startup passes on its LD_LIBRARY_PATH, whose old libraries
# break Entware's git and curl; nothing here needs it.
unset LD_LIBRARY_PATH
# Temporary files (a history clone of opencreator-fs, MCU flash copies) on the
# eMMC: /tmp is RAM.
export TMPDIR=/usr/data/opencreator/tmp
mkdir -p "$TMPDIR"

PY=
for py in /usr/data/python-hf/bin/python3 /usr/data/opencreator/klipper/klippy-env/bin/python /opt/bin/python3; do
    if [ -x "$py" ]; then
        PY=$py
        break
    fi
done
if [ -z "$PY" ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') no Python found; updater not running" >>"$LOG"
    exit 1
fi

# Moonraker listening on 7125 (0x1BD5), up to 10 minutes, so the first check
# can report to the console.
i=0
while [ "$i" -lt 120 ] && ! grep -qs ':1BD5 0*:0000 0A' /proc/net/tcp /proc/net/tcp6; do
    sleep 5
    i=$((i + 1))
done

# Everything a check acts on: the checkout's commit, the MCU firmware list,
# updates.conf, and the configs and their bases. Not other files in the config
# folder, nor the save_variables file: Klippy and AFC rewrite those during
# prints, and each write would start Python.
fingerprint() {
    ref=$(sed -n 's/^ref: //p' "$REPO/.git/HEAD" 2>/dev/null)
    {
        cat "$REPO/.git/HEAD" "$REPO/.git/$ref" "$REPO/.git/packed-refs" \
            "$REPO/mcu-firmware/SHA256SUMS" "$REPO/mcu-firmware/VERSION" "$CONFIG/updates.conf"
        { ls -lRa --full-time "$CONFIG" || ls -lRa "$CONFIG"; } |
            grep '\.cfg$' | grep -v ' c5_misc_variables\.cfg$'
    } 2>/dev/null | cksum
}

# A step put off for a print ("busy" in the state file) waits for the print to
# end with a curl to Moonraker, instead of 17 MB of Python every minute.
printing() {
    grep -q '"busy": true' "$STATE" 2>/dev/null && command -v curl >/dev/null || return 1
    case "$(curl -s -m 5 'http://127.0.0.1:7125/printer/objects/query?print_stats=state' 2>/dev/null)" in
        *'"printing"'* | *'"paused"'*) return 0 ;;
    esac
    return 1
}

self_sum=$(cksum <"$SELF")
last=
while :; do
    now=$(cut -d. -f1 /proc/uptime)
    due=$(sed -n 's/.*"due": \([0-9][0-9]*\).*/\1/p' "$STATE" 2>/dev/null)
    if [ -e "$REQUEST" ] || [ "$(fingerprint)" != "$last" ] ||
        { [ -n "$due" ] && [ "$now" -ge "$due" ] && ! printing; }; then
        "$PY" "$UPDATER" soc --tick
        last=$(fingerprint)
        # An update replaced this script: carry on in the new one.
        if [ -f "$SELF" ] && [ "$(cksum <"$SELF")" != "$self_sum" ]; then
            exec sh "$SELF"
        fi
    fi
    # A minute, but back early for OC_UPDATE
    i=0
    while [ "$i" -lt 30 ] && [ ! -e "$REQUEST" ]; do
        sleep 2
        i=$((i + 1))
    done
done
