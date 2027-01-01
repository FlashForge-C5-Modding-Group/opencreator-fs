#!/bin/sh
LAUNCHER_LOG="/tmp/opencreator.log"
OC=/usr/data/opencreator/klipper
MOONRAKER=/usr/prog/moonraker/moonraker
MPY=/usr/prog/moonraker/moonraker-env/bin/python
export PATH=$PATH:/opt/bin
# pip (Moonraker's update manager) never builds a package: that takes more
# memory than a 256 MB printer has. One without a ready-made wheel stays as it
# is. It keeps its own cache: Entware's soft-float wheels carry the same tag.
export PIP_ONLY_BINARY=:all:
export PIP_CACHE_DIR=/usr/data/opencreator/home/.cache/pip-hf
# HOME is the read-only / at boot; Moonraker's update manager runs pip.
if [ -z "${HOME:-}" ] || [ "$HOME" = / ]; then
    export HOME=/usr/data/opencreator/home
    mkdir -p "$HOME"
fi

log_launcher() {
    echo "$1" >> "$LAUNCHER_LOG"
}

REPO=/usr/data/opencreator/startup/moonraker-repo.sh
[ -f "$REPO" ] && sh "$REPO" repair >> "$LAUNCHER_LOG" 2>&1

# Timelapse's ffmpeg. Copied, not linked: the installer writes to this path,
# and through a link it would overwrite ours.
FFMPEG_WRAPPER=/usr/data/opencreator/startup/timelapse-ffmpeg.sh
TIMELAPSE_FFMPEG=/usr/data/opencreator/timelapse/ffmpeg
if [ -f "$FFMPEG_WRAPPER" ] && [ -f "$TIMELAPSE_FFMPEG" ] && ! cmp -s "$FFMPEG_WRAPPER" "$TIMELAPSE_FFMPEG"; then
    cp "$FFMPEG_WRAPPER" "$TIMELAPSE_FFMPEG.new" && chmod 755 "$TIMELAPSE_FFMPEG.new" &&
        mv "$TIMELAPSE_FFMPEG.new" "$TIMELAPSE_FFMPEG"
fi

for component in opencreator_3mf opencreator_machine opencreator_cancel opencreator_updates opencreator_usb opencreator_history; do
    ln -sf "/usr/data/opencreator/moonraker/$component.py" \
        "$MOONRAKER/moonraker/components/$component.py"
    grep -q "^\[$component\]" "$OC/config/moonraker.conf" ||
        printf '\n[%s]\n' "$component" >> "$OC/config/moonraker.conf"
done
# 0.1.1 and earlier shipped trusted_clients 0.0.0.0/0: every IPv4 host,
# including ones routed in from outside the LAN, got root through the API.
# Narrow the untouched default to private ranges once; a file that lists
# anything else, or contains "oc-keep-trusted-clients", is left alone.
MRCONF=$OC/config/moonraker.conf
if ! grep -q 'oc-keep-trusted-clients' "$MRCONF" 2>/dev/null &&
    awk '/^trusted_clients:/{t=1;next} t&&/^[ \t]+[^ \t#]/{n++;if($1!="0.0.0.0/0")bad=1;next} t{t=0} END{exit !(n==1&&!bad)}' "$MRCONF"; then
    tmp=$MRCONF.oc-new
    awk '/^trusted_clients:/{print;t=1;next}
         t&&/^[ \t]+0\.0\.0\.0\/0[ \t]*$/{
             n=split("10.0.0.0/8 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16 FE80::/10 ::1/128",r," ")
             for(i=1;i<=n;i++)print "  " r[i]; next}
         {t=0;print}' "$MRCONF" > "$tmp" &&
        grep -q '^  192\.168\.0\.0/16$' "$tmp" && mv "$tmp" "$MRCONF" &&
        log_launcher "moonraker.conf: trusted_clients narrowed from 0.0.0.0/0 to private ranges"
    rm -f "$tmp"
fi
# 0.1.8 and earlier checked for updates once a week, only between 0 and 5 am.
# Check daily, whenever the printer is on; a changed refresh_interval is left alone.
if grep -q '^refresh_interval: 168$' "$MRCONF" 2>/dev/null &&
    ! grep -q '^refresh_window:' "$MRCONF"; then
    tmp=$MRCONF.oc-new
    awk '/^refresh_interval: 168$/{print "refresh_interval: 24"; print "refresh_window: 0-23"; next} {print}' \
        "$MRCONF" > "$tmp" && grep -q '^refresh_window: 0-23$' "$tmp" && mv "$tmp" "$MRCONF" &&
        log_launcher "moonraker.conf: update checks now daily"
    rm -f "$tmp"
fi
[ -e "$OC/gcodes" ] || [ -L "$OC/gcodes" ] || ln -s /usr/data/gcodes "$OC/gcodes"
mkdir -p "$OC/tmp"

# The stock site gives the API location 600 s; large uploads and copies need
# more (see /usr/data/nginx/conf.d/creator5-timeouts.conf).
SITE=/usr/data/nginx/sites-available/mainsail
grep -q 'proxy_read_timeout 600;' "$SITE" 2>/dev/null &&
    sed -i 's/proxy_read_timeout 600;/proxy_read_timeout 3600;/' "$SITE"
# Cameras: nginx redirects to mjpg-streamer's own port instead of relaying
# every frame (see config-docs/CREATOR5_CPU_PRIORITY.md). This nginx has no
# rewrite module: the redirect is the 404 of a root that doesn't exist.
for n in 1 2 3 4; do
    grep -q "proxy_pass http://mjpgstreamer$n/;" "$SITE" 2>/dev/null &&
        sed -i "s#proxy_pass http://mjpgstreamer$n/;#root /nonexistent; error_page 403 404 =302 http://\$host:$((8079 + n))/\$is_args\$args;#" "$SITE"
done
# Sites without a camera location (new installs) get the same redirect for
# the default camera, so the relative /webcam/ URL in moonraker.conf works.
if [ -f "$SITE" ] && ! grep -q 'location /webcam' "$SITE"; then
    awk '
        !done && /^[[:space:]]*server[[:space:]]*\{/ {
            print
            print "    location /webcam/ { root /nonexistent; error_page 403 404 =302 http://$host:8080/$is_args$args; }"
            done = 1
            next
        }
        { print }
    ' "$SITE" > "$SITE.tmp" && mv "$SITE.tmp" "$SITE"
fi

# Cameras in moonraker.conf (the default one) stream straight from the printer's
# IP, not through the /webcam/ redirect above: the stream is one long request,
# and a webcam switched to an adaptive mode fetches every frame as a snapshot,
# each one a redirect through nginx. URLs on the
# /webcamN/ path or on this printer's previous IP get its current one; other
# cameras are left alone. Redone before each Moonraker start, so a new IP is
# picked up by the next one. With no IP yet, the redirect still works.
CAMERA_IP=/usr/data/opencreator/.camera-ip
printer_ip() {
    ip=$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)
    [ -n "$ip" ] || ip=$(ip -4 addr show scope global 2>/dev/null | sed -n 's/.*inet \([0-9.]*\).*/\1/p' | head -n 1)
    echo "$ip"
}
point_cameras() {
    conf=$OC/config/moonraker.conf
    grep -q '^\[webcam' "$conf" 2>/dev/null || return 0
    ip=$(printer_ip)
    [ -n "$ip" ] || return 0
    old=$(cat "$CAMERA_IP" 2>/dev/null)
    awk -v ip="$ip" -v old="$old" '
        /^\[/ { cam = ($0 ~ /^\[webcam[] ]/) }
        cam && /^[[:space:]]*(stream_url|snapshot_url)[[:space:]]*[:=]/ {
            i = match($0, /[:=][[:space:]]*/)
            key = substr($0, 1, i + RLENGTH - 1)
            url = substr($0, i + RLENGTH)
            if (url ~ /^\/webcam[2-4]?\//) {
                n = substr(url, 8, 1)
                port = (n ~ /[2-4]/) ? 8079 + n : 8080
                sub(/^\/webcam[2-4]?\//, "", url)
                $0 = key "http://" ip ":" port "/" url
            } else if (old != "" && old != ip && url ~ ("^http://" old ":808[0-3]/")) {
                sub("^http://" old ":", "http://" ip ":", url)
                $0 = key url
            }
        }
        { print }
    ' "$conf" > "$conf.tmp" && { cmp -s "$conf" "$conf.tmp" || cat "$conf.tmp" > "$conf"; } && rm -f "$conf.tmp"
    echo "$ip" > "$CAMERA_IP"
}
# A LAN on a public range (30.30.30.x and such) isn't in the private ranges
# trusted_clients lists, and Fluidd/Mainsail would ask for a login nobody
# has. Trust the /24 this printer is on, before each Moonraker start; a file
# with "oc-keep-trusted-clients" is left alone.
trust_own_subnet() {
    conf=$OC/config/moonraker.conf
    grep -q 'oc-keep-trusted-clients' "$conf" 2>/dev/null && return 0
    grep -q '^trusted_clients:' "$conf" 2>/dev/null || return 0
    ip=$(printer_ip)
    case $ip in
        ''|10.*|127.*|169.254.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) return 0 ;;
    esac
    net=${ip%.*}.0/24
    awk -v net="$net" '/^trusted_clients:/{t=1;next} t&&/^[ \t]+[^ \t#]/{if($1==net)f=1;next} t{t=0} END{exit !f}' \
        "$conf" && return 0
    awk -v net="$net" '{print} /^trusted_clients:/{print "  " net}' "$conf" > "$conf.tmp" &&
        cat "$conf.tmp" > "$conf" && log_launcher "moonraker.conf: trusting this printer's network $net"
    rm -f "$conf.tmp"
}
# Your own Moonraker config: every .conf in custom/moonraker is included at the
# end, after the plugins, so its values win. Moonraker refuses an include that
# matches no files, so the folder always keeps one file of comments; it also
# refuses the same include twice. Checked before each start, after the plugin
# manager has added its own line; replaced in one go, in case the power goes.
custom_moonraker() {
    conf=$OC/config/moonraker.conf
    dir=$OC/config/custom/moonraker
    inc='[include custom/moonraker/*.conf]'
    mkdir -p "$dir"
    [ -f "$dir/00-keep.conf" ] || printf '%s\n' \
        "# Keeps [include custom/moonraker/*.conf] in moonraker.conf matching while" \
        "# this folder has nothing else. Put your own Moonraker settings in a file" \
        "# of your own next to this one, ending in .conf." > "$dir/00-keep.conf"
    [ -f "$conf" ] || return 0
    grep -q '^[[:space:]]*\[include  *custom/moonraker/\*\.conf *\]' "$conf" && return 0
    cp -p "$conf" "$conf.oc-new" && printf '\n%s\n' "$inc" >> "$conf.oc-new" &&
        [ "$(tail -n 1 "$conf.oc-new")" = "$inc" ] && sync && mv "$conf.oc-new" "$conf" &&
        log_launcher "moonraker.conf: added $inc"
    rm -f "$conf.oc-new"
}

log_launcher "Launching WebUI..."
/usr/prog/nginx/sbin/nginx -p /usr/prog/nginx -c /usr/prog/nginx/conf/nginx.conf

# Wi-Fi is joined before the startup scripts; its address can take a moment,
# and the cameras and trusted_clients need it
i=0
while [ -z "$(printer_ip)" ] && [ "$i" -lt 20 ]; do sleep 1; i=$((i + 1)); done

while true; do
    if [ -x "$MPY" ]; then
        [ -f /usr/data/opencreator/plugin-manager/oc-plugin ] &&
            sh /usr/data/opencreator/plugin-manager/oc-plugin sync --only moonraker >> "$LAUNCHER_LOG" 2>&1
        custom_moonraker
        [ -f "$REPO" ] && sh "$REPO" exclude >> "$LAUNCHER_LOG" 2>&1
        point_cameras
        trust_own_subnet
        log_launcher "Launching Moonraker..."
        rm -rf "$OC/tmp"/*
        TMPDIR="$OC/tmp" "$MPY" "$MOONRAKER/moonraker/moonraker.py" -d "$OC"
        log_launcher "Moonraker exited; restarting in 3 s."
        log_launcher "ERR CODE 1 - Moonraker"
    fi
    sleep 3
done
