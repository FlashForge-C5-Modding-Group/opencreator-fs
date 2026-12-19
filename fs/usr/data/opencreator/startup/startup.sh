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

# Undo a brief tmpfs-log layout if an earlier update left it: restore the
# saved eMMC directory (or create one) so all logs live in one place again.
LOG_DIR=/usr/data/opencreator/klipper/logs
if [ -L "$LOG_DIR" ]; then
    rm -f "$LOG_DIR"
    if [ -d "${LOG_DIR}.emmc" ]; then
        mv "${LOG_DIR}.emmc" "$LOG_DIR"
    else
        mkdir -p "$LOG_DIR"
    fi
fi

# MCU firmware the installer left for this power-on, before anything wakes the boards
PENDING=/usr/data/opencreator/mcu-flash-pending/flash.sh
if [ -f "$PENDING" ]; then
    log_launcher "Flashing pending MCU firmware"
    sh "$PENDING" > /tmp/mcu-flash-pending.log 2>&1 || true
fi


# Local time for every service and log (timezone: yours, timezone.auto: 04-timezone.sh).
# A zone name (Europe/Rome) goes through timezones.txt; a POSIX string (has a comma, or no /) is used as is.
TZ=$(cat /usr/data/opencreator/timezone 2>/dev/null || cat /usr/data/opencreator/timezone.auto 2>/dev/null || true)
case $TZ in *,*) ;; */*) TZ=$(awk -v z="$TZ" '$1 == z { print $2; exit }' /usr/data/opencreator/startup/timezones.txt 2>/dev/null || true) ;; esac
if [ -n "$TZ" ]; then
    export TZ
    log_launcher "Timezone: $TZ"
else
    unset TZ
    log_launcher "Timezone: none (UTC)"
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
