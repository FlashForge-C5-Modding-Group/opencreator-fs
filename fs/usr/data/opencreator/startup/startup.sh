#!/bin/sh
# A more advanced version of LoopScript from OpenCreator Legacy
# Credits to https://github.com/FlashForge-C5-Modding-Group/Creator-5-Scripts/graphs/contributors
set -e
set -u

TARGET_DIR="/usr/data/opencreator/startup/scripts/"
LAUNCHER_LOG="/tmp/opencreator.log"

log_launcher() {
    echo "$1" >> "$LAUNCHER_LOG"
}

if [ ! -d "$TARGET_DIR" ]; then
    log_launcher "Error: Directory $TARGET_DIR does not exist."
    exit 1
fi

# Active Klipper/Moonraker/AFC logs go to tmpfs: /usr/data is mounted with
# sync, so every log line written there waits for the eMMC. 256 MB printers
# can't spare the RAM (only ~76-115 MB free), so they keep logs on eMMC.
LOG_DIR=/usr/data/opencreator/klipper/logs
RAM_LOG_DIR=/tmp/opencreator-logs
mem_kb=$(awk '/^MemTotal:/ { print $2; exit }' /proc/meminfo 2>/dev/null || echo 0)
if [ "${mem_kb:-0}" -lt 393216 ]; then
    if [ -L "$LOG_DIR" ]; then
        rm -f "$LOG_DIR"
        mkdir -p "$LOG_DIR"
    fi
else
    mkdir -p "$RAM_LOG_DIR"
    if [ -L "$LOG_DIR" ]; then
        if [ "$(readlink "$LOG_DIR")" != "$RAM_LOG_DIR" ]; then
            rm -f "$LOG_DIR"
            ln -s "$RAM_LOG_DIR" "$LOG_DIR"
        fi
    elif [ -e "$LOG_DIR" ]; then
        archive="${LOG_DIR}.emmc"
        [ -e "$archive" ] && archive="${LOG_DIR}.emmc.$(date +%s)"
        mv "$LOG_DIR" "$archive"
        ln -s "$RAM_LOG_DIR" "$LOG_DIR"
    else
        ln -s "$RAM_LOG_DIR" "$LOG_DIR"
    fi
fi

# MCU firmware the installer left for this power-on, before anything wakes the boards
PENDING=/usr/data/opencreator/mcu-flash-pending/flash.sh
if [ -f "$PENDING" ]; then
    log_launcher "Flashing pending MCU firmware"
    sh "$PENDING" > /tmp/mcu-flash-pending.log 2>&1 || true
fi

for script in $(ls "$TARGET_DIR"/*.sh 2>/dev/null | sort); do
    if [ -f "$script" ]; then

        script_name=$(basename "$script")
        log_file="/tmp/${script_name}.log"

        if [ -x "$script" ]; then
            EXEC_TYPE="has +x"
        else
            EXEC_TYPE="missing +x"
        fi

        log_launcher "Launched: $script_name ($EXEC_TYPE)"

        ( echo "=== Executed via sh ($EXEC_TYPE) ==="; sh "$script" ) > "$log_file" 2>&1 &
    fi
done

# Plugins' startup items (opencreator-plugin.json "startup"), after OpenCreator's own scripts
PLUGINS=/usr/data/opencreator/plugin-manager/oc-plugin
if [ -f "$PLUGINS" ]; then
    log_launcher "Starting plugin startup items"
    sh "$PLUGINS" boot > /tmp/oc-plugin-boot.log 2>&1 &
fi
