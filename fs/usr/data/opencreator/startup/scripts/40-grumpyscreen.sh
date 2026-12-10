#!/bin/sh
GRUMPY=/usr/data/grumpyscreen/grumpyscreen
[ -f "$GRUMPY" ] || exit 0
# The touchscreen chosen at install or with oc-switchscreen (install.json).
# An update from Moonraker's update manager makes a turned-off screen's binary
# executable again, so the exec bit alone can't keep it off.
choice=$(sed -n 's/^ *"touchscreen": *"\([^"]*\)".*/\1/p' /usr/data/opencreator/install.json 2>/dev/null | head -n 1)
# HelixScreen needs a 512 MB Creator 5 (41-helixscreen.sh won't start it on a
# 256 MB one): GrumpyScreen stays the screen there.
if [ "$choice" = helix ] && [ "$(awk '/^MemTotal:/ { print $2; exit }' /proc/meminfo)" -lt 393216 ]; then
    choice=yes
    chmod 755 "$GRUMPY"
fi
case $choice in
    "" | yes) ;;
    *) chmod 644 "$GRUMPY"; exit 0 ;;
esac
[ -x "$GRUMPY" ] || exit 0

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
CONFIG=$CONFIG_DIR/grumpyscreen.cfg
if [ -d "$CONFIG_DIR" ]; then
    [ -f "$CONFIG" ] || cp "${GRUMPY}.cfg" "$CONFIG"
    [ -f "$CONFIG" ] && export CONFIG_FILE="$CONFIG"
fi

# Custom kernels can show boot messages on the screen (framebuffer console):
# hand the screen to the UI, or the console's text and cursor draw over it
for v in /sys/class/vtconsole/vtcon*; do
    grep -q "frame buffer" "$v/name" 2>/dev/null && echo 0 > "$v/bind"
done

while true; do
    "$GRUMPY" >> /tmp/grumpyscreen.log 2>&1
    sleep 3
done
