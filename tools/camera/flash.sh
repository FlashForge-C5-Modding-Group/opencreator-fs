#!/bin/sh
# On the printer: flashes a camera firmware, older or newer. The stream waits.
#   sh flash.sh x1268.bin 1268      the tuned one
#   sh flash.sh x1226.bin 1226      back to FlashForge's
# fwupdate-any (build.py makes it) has to be next to this script.
HERE=$(cd "$(dirname "$0")" && pwd)
IMAGE=$1
VERSION=$2
die() { echo "flash: $1" >&2; exit 1; }

[ -f "$IMAGE" ] && [ -n "$VERSION" ] || die "usage: flash.sh IMAGE VERSION"
[ -f "$HERE/fwupdate-any" ] || die "no fwupdate-any next to this script"
case "$(sha256sum "$IMAGE" | cut -c1-64)" in
    cd254e0aab9a7f5edb086b07c21322e243c20e25a368ad141a1e2344e1478443) [ "$VERSION" = 1268 ] ;;
    18224291a322dab0b1b03ad28bcd2389ffd8f5f9952aa0ed21b8a6c67d77a3cd) [ "$VERSION" = 1226 ] ;;
    *) false ;;
esac || die "$IMAGE is not firmware $VERSION"
case "$(wget -q -O - 'http://127.0.0.1:7125/printer/objects/query?print_stats=state')" in
    *'"printing"'* | *'"paused"'*) die "a print is running" ;;
esac

version() {
    for d in /sys/bus/usb/devices/*; do
        [ "$(cat "$d/idVendor" 2>/dev/null)" = 05a3 ] && cat "$d/bcdDevice"
    done
}
pids_of() {
    for d in /proc/[0-9]*; do
        tr '\0' ' ' 2>/dev/null < "$d/cmdline" | grep -q "$1" && echo "${d#/proc/}"
    done
}
[ -n "$(version)" ] || die "no camera of this kind (USB 05a3) found"

# from RAM: nothing it needs is read while the camera is without firmware
cp "$HERE/fwupdate-any" /tmp/fwupdate-any && cp "$IMAGE" /tmp/camera.bin || die "no room in /tmp"
chmod 755 /tmp/fwupdate-any

# the loop that starts the streamer again is paused, the streamer ended
STREAM="$(pids_of '^[^ ]*mjpg_streamer -i') $(pids_of '^[^ ]*ustreamer --device')"
LOOPS=
for p in $STREAM; do LOOPS="$LOOPS $(awk '{print $4}' "/proc/$p/stat")"; done
trap 'for p in $LOOPS; do kill -CONT $p; done; rm -f /tmp/fwupdate-any /tmp/camera.bin' EXIT
trap 'exit 1' INT TERM HUP
for p in $LOOPS; do kill -STOP "$p"; done
for p in $STREAM; do kill "$p"; done
sleep 2

/tmp/fwupdate-any -D 0 -d /tmp/camera.bin -V "$VERSION" > /tmp/camera-flash.log 2>&1
sleep 5
[ "$(version)" = "$VERSION" ] || die "the camera reports $(version), see /tmp/camera-flash.log"
echo "flash: the camera has $VERSION"
