#!/bin/sh
# Loads the driver for the X2600's 2D graphics engine (/dev/c5_2d) into
# FlashForge's kernel. Runs on tunneled printers too (tunneled.sh).
# See config-docs/CREATOR5_2D_ENGINE.md.
#
# The printer has to stay reachable whatever the driver does: STATE holds the
# checksum of a module while it's being loaded. When a start finds its own
# module's there, the one before didn't get through that, and it's left alone
# until an update brings another. The hardware watchdog restarts a printer that
# hangs meanwhile.
DIR=/usr/data/opencreator/startup/2d-engine
STATE=/usr/data/opencreator/2d-engine.state
LOG=/usr/data/logs/2d-engine.log
say() { echo "$(date '+%F %T') $*" >> "$LOG"; }

grep -q '^c5_2d ' /proc/modules && exit 0
if [ -e /proc/config.gz ]; then
    # a custom kernel comes with its own build of the driver, and "off" for
    # FlashForge's (needed before a kexec) isn't meant for it
    MODULE=$DIR/c5_2d-$(uname -r).ko
    STATE=/usr/data/opencreator/2d-engine-$(uname -r).state
    if [ ! -f "$MODULE" ]; then
        say "custom kernel $(uname -r): it has no $MODULE, not loaded"
        exit 0
    fi
    sum=$(sha256sum "$MODULE" | cut -d ' ' -f 1)
else
    MODULE=$DIR/c5_2d.ko
    if ! (cd "$DIR" && sha256sum -c -s SHA256SUMS); then
        say "c5_2d.ko doesn't match SHA256SUMS: not loaded"
        exit 0
    fi
    sum=$(cut -d ' ' -f 1 "$DIR/SHA256SUMS")
fi
case "$(cat "$STATE" 2>/dev/null)" in
    off) exit 0 ;;
    "$sum")
        say "the printer stopped while loading this version: not loaded. To try again: rm $STATE"
        exit 0
        ;;
esac

echo "$sum" > "$STATE"
sync
(
    # without the watchdog this ends here, before anything is loaded
    exec 3> /dev/watchdog
    echo 1 >&3
    insmod "$MODULE" 2>> "$LOG"
    loaded=$?
    # V: closed on purpose, so it stops
    printf V >&3
    exit $loaded
)
result=$?
rm -f "$STATE"
sync
if [ $result -ne 0 ]; then
    # insmod refuses a module that is for another kernel
    say "kernel $(uname -r): not loaded"
elif grep -q ' c5_2d$' /proc/misc; then
    say "kernel $(uname -r): loaded"
else
    say "kernel $(uname -r): loaded, but the engine doesn't answer: $(dmesg | grep c5_2d | tail -n 1)"
fi
