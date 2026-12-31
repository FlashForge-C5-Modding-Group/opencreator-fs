#!/bin/sh
# Notes that the printer has to restart before an update is used, for the warning and the dialog
# of oc_plugin_menu.py. opencreator_updater.py notes it itself; this is for oc-tunneled, and for
# updaters from before that (moonraker-repo.sh live), with their process ID: Klipper has no such
# dialog yet then, so it is shown from here once that updater is done and nothing prints.
OC=$(cd "$(dirname "$0")/.." && pwd) || exit 0
[ -f "$OC/install.json" ] || exit 0
mkdir -p "$OC/plugins"
printf '{"boot": "%s", "reboot": %s}\n' "$(cat /proc/sys/kernel/random/boot_id)" "$(cut -d' ' -f1 /proc/uptime)" \
    > "$OC/plugins/.restart.json.new" && mv "$OC/plugins/.restart.json.new" "$OC/plugins/.restart.json"

# Tunneled: Klipper is on the SBC, which asks the printer (oc_pair.py)
[ -n "$1" ] && [ ! -x "$OC/tunneled/tunneled.sh" ] || exit 0
API=${OC_MOONRAKER_URL:-http://127.0.0.1:7125}
(
    while kill -0 "$1"; do sleep 5; done
    i=0
    until curl -s -m 5 "$API/printer/objects/query?print_stats=state" |
        grep -qE '"state": *"(standby|complete|cancelled|error)"'; do
        i=$((i + 1))
        [ "$i" -lt 1440 ] || exit 0
        sleep 60
    done
    curl -s -m 10 -G -X POST "$API/printer/gcode/script" --data-urlencode 'script=RESPOND TYPE=command MSG="action:prompt_end"
RESPOND TYPE=command MSG="action:prompt_begin Restart needed"
RESPOND TYPE=command MSG="action:prompt_text OpenCreator was updated. Switch the printer off and on with its power switch to finish the update."
RESPOND TYPE=command MSG="action:prompt_footer_button Later|RESPOND TYPE=command MSG=action:prompt_end"
RESPOND TYPE=command MSG="action:prompt_show"'
) > /dev/null 2>&1 < /dev/null &
