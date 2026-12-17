#!/bin/sh
C5_DIR=/usr/data/c5screen
C5=$C5_DIR/c5screen
[ -x "$C5" ] || exit 0
# The touchscreen chosen at install or with oc-switchscreen (install.json).
# An update from Moonraker's update manager makes a turned-off screen's binary
# executable again, so the exec bit alone can't keep it off.
choice=$(sed -n 's/^ *"touchscreen": *"\([^"]*\)".*/\1/p' /usr/data/opencreator/install.json 2>/dev/null | head -n 1)
case $choice in
    "" | c5) ;;
    *) chmod 644 "$C5"; exit 0 ;;
esac
# Static binary; the stack's library path is not for it.
unset LD_LIBRARY_PATH

TOUCH=$(awk '
    /^N: Name=/ { name = tolower($0) }
    /^H: Handlers=/ && name ~ /goodix|touch/ {
        for (i = 2; i <= NF; i++)
            if ($i ~ /^event[0-9]+$/) { print "/dev/input/" $i; exit }
    }' /proc/bus/input/devices 2>/dev/null)
export LVGL_EVDEV_DEV=${TOUCH:-/dev/input/event2}

# Kept across updates; More > System saves to it. Without one the screen
# would sleep after 5 minutes, so a missing one starts with sleep off.
CONFIG=$C5_DIR/c5screen.cfg
[ -f "$CONFIG" ] || printf '[screen]\nsleep_sec = 0\n' > "$CONFIG"

# The printer has no timezone: timezone (yours) or timezone.auto (04-timezone.sh)
# holds a POSIX TZ string or a zone name; read at every start of the screen.
OC=/usr/data/opencreator
screen_tz() {
    for f in "$OC/timezone" "$OC/timezone.auto"; do
        [ -s "$f" ] || continue
        v=$(head -n 1 "$f")
        case $v in */*) v=$(awk -v z="$v" '$1 == z { print $2; exit }' "$OC/startup/timezones.txt") ;; esac
        [ -n "$v" ] && { echo "$v"; return; }
    done
}

# Custom kernels can show boot messages on the screen (framebuffer console):
# hand the screen to the UI, or the console's text and cursor draw over it
for v in /sys/class/vtconsole/vtcon*; do
    grep -q "frame buffer" "$v/name" 2>/dev/null && echo 0 > "$v/bind"
done

while true; do
    # Light the panel: a screen that was blanked before a restart stays dark
    for b in /sys/class/backlight/*; do
        [ -f "$b/max_brightness" ] && cat "$b/max_brightness" > "$b/brightness" 2>/dev/null
    done
    TZ=$(screen_tz)
    if [ -n "$TZ" ]; then export TZ; else unset TZ; fi
    # It writes and rotates /tmp/c5screen.log itself
    "$C5" "$CONFIG" > /dev/null 2>> /tmp/c5screen.err
    sleep 3
done
