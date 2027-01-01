#!/bin/sh
LAUNCHER_LOG="/tmp/opencreator.log"
OC=/usr/data/opencreator/klipper
KPY=$OC/klippy-env/bin/python
# python-hf/cc/bin/gcc rebuilds c_helper.so (hard-float) after Kalico updates.
export PATH=/usr/data/python-hf/cc/bin:$PATH:/opt/bin

log_launcher() {
    echo "$1" >> "$LAUNCHER_LOG"
}

# AFC stops with an error while its variables file is missing or empty; it
# fills the file in itself once it has state to save.
AFC_VARS=$OC/config/AFC/AFC.var.unit
if [ ! -s "$AFC_VARS" ]; then
    mkdir -p "$OC/config/AFC"
    echo '{}' > "$AFC_VARS"
fi

# printer.base.cfg gets the Pro-only hardware (chamber heater, chamber and aux
# fans: printer.pro.cfg) through printer.model.cfg. The model is read from the
# stock boot script, as the installer does.
MODEL_CFG=$OC/config/printer.model.cfg
MACHINE=$(sed -n 's/^[[:space:]]*MACHINE=\([A-Za-z0-9]*\).*/\1/p' \
    /usr/prog/app_startup.sh /usr/prog/PROGRAM/runFirmwareExe.sh 2>/dev/null | head -n 1)
case $MACHINE in
    Creator5Pro) MODEL_TEXT='# Written at boot: Creator 5 Pro
[include printer.pro.cfg]' ;;
    Creator5) MODEL_TEXT='# Written at boot: Creator 5 (no chamber heater, chamber fans or aux fan)' ;;
    *) MODEL_TEXT= ;;
esac
if [ -n "$MODEL_TEXT" ]; then
    [ "$(cat "$MODEL_CFG" 2>/dev/null)" = "$MODEL_TEXT" ] || printf '%s\n' "$MODEL_TEXT" > "$MODEL_CFG"
elif [ ! -f "$MODEL_CFG" ]; then
    log_launcher "Printer model unknown; keeping the Creator 5 Pro hardware in the config"
    printf '# Written at boot: model unknown, assumed Creator 5 Pro\n[include printer.pro.cfg]\n' > "$MODEL_CFG"
fi

# Klippy ahead of the camera, screen and web services (see
# config-docs/CREATOR5_CPU_PRIORITY.md)
NICE=
nice -n -20 true 2>/dev/null && NICE="nice -n -20"
# Pin Klippy to core 0 so the 600mm/s toolchange step generation is never
# preempted by camera/UI/moonraker on the other core (X2600 has 2 cores).
command -v taskset >/dev/null 2>&1 && NICE="$NICE taskset -c 0"

PLUGINS=/usr/data/opencreator/plugin-manager/oc-plugin
[ -d /opt/bin ] && [ -f "$PLUGINS" ] && ln -sf "$PLUGINS" /opt/bin/oc-plugin
[ -d /opt/bin ] && ln -sf /usr/data/opencreator/startup/commands/oc-switchscreen /opt/bin/oc-switchscreen
[ -d /opt/bin ] && ln -sf /usr/data/opencreator/startup/commands/oc-switchhost /opt/bin/oc-switchhost

# A build of Klipper's C code that was cut short can leave a c_helper.so that
# does not load but is newer than its sources, so Klipper never builds it again.
C_HELPER=$OC/klipper/klippy/chelper/c_helper.so
remove_broken_c_helper() {
    [ -f "$C_HELPER" ] || return 0
    "$KPY" -c 'import ctypes, sys; ctypes.CDLL(sys.argv[1])' "$C_HELPER" && return 0
    log_launcher "c_helper.so is broken; deleting it so Klipper builds it again"
    rm -f "$C_HELPER"
}
uptime_s() { cut -d. -f1 /proc/uptime; }  # the clock can jump at boot

# Your own Klipper config: every .cfg in custom/klipper is included last, after
# the plugins, so its values win over the shipped files without editing them.
# Checked before every start, after the plugin manager has added its own line,
# so ours stays below it. Nothing else in printer.cfg is changed: the new file
# only replaces it once it's complete and on the disk, in case the power goes.
custom_klipper() {
    cfg=$OC/config/printer.cfg
    inc='[include custom/klipper/*.cfg]'
    mkdir -p "$OC/config/custom/klipper"
    [ -f "$cfg" ] || return 0
    grep -q '^\[include  *custom/klipper/\*\.cfg *\]' "$cfg" && return 0
    # Above the SAVE_CONFIG block, as oc-plugin does; at the end without one
    cp -p "$cfg" "$cfg.oc-new" && awk -v inc="$inc" '
        !done && /^#\*# </ { if (prev !~ /^[[:space:]]*$/) print ""; print inc; print ""; done = 1 }
        { print; prev = $0 }
        END { if (!done) { if (prev !~ /^[[:space:]]*$/) print ""; print inc } }
    ' "$cfg" > "$cfg.oc-new" &&
        grep -qxF "$inc" "$cfg.oc-new" &&
        [ "$(grep -vxF "$inc" "$cfg.oc-new" | grep .)" = "$(grep . "$cfg")" ] &&
        sync && mv "$cfg.oc-new" "$cfg" &&
        log_launcher "printer.cfg: added $inc"
    rm -f "$cfg.oc-new"
}

QUICK_EXITS=0
while true; do
    if [ -x "$KPY" ]; then
        # Plugin modules and configs, redone before every start (Fluidd updates plugins with git pull)
        [ -f "$PLUGINS" ] && sh "$PLUGINS" sync --only klipper >> "$LAUNCHER_LOG" 2>&1
        custom_klipper
        log_launcher "Klippy is starting..."
        STARTED=$(uptime_s)

        # Out of memory, the kernel ends the largest program, which is Klippy:
        # anything else goes first.
        (
            echo -900 > /proc/self/oom_score_adj
            exec $NICE "$KPY" "$OC/klipper/klippy/klippy.py" "$OC/config/printer.cfg" -l "$OC/logs/printer.log" -a /tmp/uds
        )

        log_launcher "Klippy exited; see $OC/logs/printer.log. Restarting in 3 s."
        log_launcher "ERR CODE 0 - Klippy"

        if [ $(($(uptime_s) - STARTED)) -lt 60 ]; then
            QUICK_EXITS=$((QUICK_EXITS + 1))
        else
            QUICK_EXITS=0
        fi
        if [ "$QUICK_EXITS" -ge 3 ]; then
            QUICK_EXITS=0
            remove_broken_c_helper
        fi
    fi
    sleep 3
done
