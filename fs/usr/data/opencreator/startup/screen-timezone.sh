# Sourced by the touchscreens' start scripts. The printer has no timezone:
# timezone (yours) or timezone.auto (scripts/04-timezone.sh) holds a POSIX TZ
# string or a zone name. Call use_screen_timezone at every start of the screen.
OC=${OC:-/usr/data/opencreator}
screen_tz() {
    for f in "$OC/timezone" "$OC/timezone.auto"; do
        [ -s "$f" ] || continue
        v=$(head -n 1 "$f")
        # a rule can have a slash as well (CET-1CEST,M3.5.0,M10.5.0/3), after a comma
        case $v in *,*) ;; */*) v=$(awk -v z="$v" '$1 == z { print $2; exit }' "$OC/startup/timezones.txt") ;; esac
        [ -n "$v" ] && { echo "$v"; return; }
    done
}
use_screen_timezone() {
    TZ=$(screen_tz)
    if [ -n "$TZ" ]; then export TZ; else unset TZ; fi
}
