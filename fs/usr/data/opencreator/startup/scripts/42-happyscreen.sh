#!/bin/sh
HAPPY=/usr/data/happyscreen/happyscreen
[ -x "$HAPPY" ] || exit 0
# The touchscreen chosen at install or with oc-switchscreen (install.json).
# An update from Moonraker's update manager makes a turned-off screen's binary
# executable again, so the exec bit alone can't keep it off.
choice=$(sed -n 's/^ *"touchscreen": *"\([^"]*\)".*/\1/p' /usr/data/opencreator/install.json 2>/dev/null | head -n 1)
case $choice in
    "" | happy) ;;
    *) chmod 644 "$HAPPY"; exit 0 ;;
esac

TOUCH=$(awk '
    /^N: Name=/ { name = tolower($0) }
    /^H: Handlers=/ && name ~ /goodix|touch/ {
        for (i = 2; i <= NF; i++)
            if ($i ~ /^event[0-9]+$/) { print "/dev/input/" $i; exit }
    }' /proc/bus/input/devices 2>/dev/null)
export LVGL_EVDEV_DEV=${TOUCH:-/dev/input/event2}

# The config folder's copy wins, so it can be edited from Fluidd or Mainsail.
# A tunneled SoC has no config folder and keeps the one next to the binary.
CONFIG_DIR=/usr/data/opencreator/klipper/config
export CONFIG_FILE=$HAPPY.cfg
if [ -d "$CONFIG_DIR" ]; then
    [ -f "$CONFIG_DIR/happyscreen.cfg" ] || cp "$CONFIG_FILE" "$CONFIG_DIR/happyscreen.cfg"
    [ ! -f "$CONFIG_DIR/happyscreen.cfg" ] || CONFIG_FILE=$CONFIG_DIR/happyscreen.cfg
fi

. "$(dirname "$0")/../screen-timezone.sh"

# Custom kernels can show boot messages on the screen (framebuffer console):
# hand the screen to the UI, or the console's text and cursor draw over it
for v in /sys/class/vtconsole/vtcon*; do
    grep -q "frame buffer" "$v/name" 2>/dev/null && echo 0 > "$v/bind"
done

sh /usr/data/opencreator/firmware/bootlogo.sh done
while true; do
    use_screen_timezone
    "$HAPPY" >> /tmp/happyscreen.log 2>&1
    sleep 3
done
