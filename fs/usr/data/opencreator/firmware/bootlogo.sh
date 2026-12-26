#!/bin/sh
# Boot progress on the screen until the touchscreen UI starts, from driver.sh's
# oc_boot. Draws bootlogo/stage-N.jpg (tools/gen-bootlogo.py) with the stock
# cmd_jpeg_display as each stage is reached, and never goes back a stage.

D=/usr/data/opencreator/firmware/bootlogo
LOG=/tmp/opencreator.log
[ -x /usr/bin/cmd_jpeg_display ] && [ -f "$D/stage-0.jpg" ] || exit 0

# The UI owns the screen once it runs; tunneled mode hands the boot to
# tunneled.sh, which brings no OpenCreator UI
ui_running() {
	pidof happyscreen grumpyscreen helix-screen c5video >/dev/null 2>&1 ||
		grep -q 'Launching Tunneled Script' "$LOG" 2>/dev/null
}

# Custom kernels show boot messages on the screen (framebuffer console); their
# text and cursor would draw over the frames
for v in /sys/class/vtconsole/vtcon*; do
	grep -q "frame buffer" "$v/name" 2>/dev/null && echo 0 > "$v/bind"
done

reached() {
	case $1 in
	1) grep -q ' /etc ' /proc/mounts ;;
	2) [ -d /tmp/opencreator.boot ] ;;
	3) grep -q 'Launching Startup Scripts' "$LOG" 2>/dev/null ;;
	4) grep -q 'Launched: 4[012]-' "$LOG" 2>/dev/null ;;
	esac
}

shown=-1
show() {
	[ "$1" -gt "$shown" ] || return 0
	ui_running && exit 0
	cmd_jpeg_display "$D/stage-$1.jpg" && shown=$1
}

show 0
# 0.25 s polls, at most 3 minutes (a disabled screen never takes over)
n=0
while [ $n -lt 720 ]; do
	ui_running && exit 0
	s=4
	while [ $s -gt "$shown" ] && ! reached $s; do s=$((s - 1)); done
	show $s
	sleep 0.25
	n=$((n + 1))
done
