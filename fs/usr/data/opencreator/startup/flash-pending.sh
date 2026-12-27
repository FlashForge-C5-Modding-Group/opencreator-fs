#!/bin/sh
# Flashes the boards' firmware that the updater or the installer left for this
# power-on. Run by startup.sh and tunneled.sh before anything wakes the boards.
#
# Everything else waits for this, and FlashForge's flashers can wait for a board
# forever. A board takes 5 to 15 s: one that takes longer than LIMIT is stopped,
# and flash.sh goes on as after any other failure.
FLASH=/usr/data/opencreator/mcu-flash-pending/flash.sh
LOG=/usr/data/logs/oc-mcu-flash-pending.log
SHOWN=/tmp/opencreator-flashing	# firmware/bootlogo.sh says so on the screen
LIMIT=60
[ -f "$FLASH" ] || exit 0

echo "Flashing pending MCU firmware" >> /tmp/opencreator.log
: > "$SHOWN"
(
    last= seconds=0
    while sleep 1; do
        pid=$(pidof IAPCommand ISPCommand)
        [ "$pid" = "$last" ] || seconds=0
        last=$pid
        seconds=$((seconds + 1))
        if [ -n "$pid" ] && [ "$seconds" -gt "$LIMIT" ]; then
            echo "$(date '+%F %T') no end after $LIMIT s: stopped the flasher" >> "$LOG"
            kill -9 $pid
        fi
    done
) > /dev/null 2>&1 &
guard=$!
sh "$FLASH" > /tmp/mcu-flash-pending.log 2>&1
kill "$guard"
rm -f "$SHOWN"
exit 0
