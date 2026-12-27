#!/bin/sh
# The boot screen until the touchscreen's program starts, from driver.sh's
# oc_boot. This decides what it says; bootscreen (tools/bootscreen) draws it.
#   bootlogo.sh         follow the boot
#   bootlogo.sh done    the touchscreen's program starts now: bootscreen says so,
#                       and ends by itself once that program draws

D=/usr/data/opencreator/firmware
LOG=/tmp/opencreator.log
FLASHING=/tmp/opencreator-flashing	# startup/flash-pending.sh

if [ "${1:-}" = done ]; then
	pid=$(pidof bootscreen) && kill -USR1 $pid
	exit 0
fi

[ -f "$D/bootscreen" ] || exit 0
[ -x "$D/bootscreen" ] || chmod 755 "$D/bootscreen"

# The UI owns the screen once it runs
ui_running() {
	pidof happyscreen grumpyscreen helix-screen c5video >/dev/null 2>&1
}

# Custom kernels show boot messages on the screen (framebuffer console); their
# text and cursor would draw over it
for v in /sys/class/vtconsole/vtcon*; do
	grep -q "frame buffer" "$v/name" 2>/dev/null && echo 0 > "$v/bind"
done

# Where the bar starts, where it creeps to during the step, and the text
step() {
	if [ -e "$FLASHING" ]; then
		echo "55 78 Updating board firmware, don't switch the printer off"
	elif grep -q 'Launched: 4[012]-' "$LOG" 2>/dev/null; then
		echo "85 98 Starting the touchscreen"
	elif grep -qE 'Launching (Startup|Tunneled) Script' "$LOG" 2>/dev/null; then
		echo "55 85 Starting services"
	elif [ -d /tmp/opencreator.boot ]; then
		echo "30 55 Starting OpenCreator"
	elif grep -q ' /etc ' /proc/mounts; then
		echo "15 30 Preparing the system"
	else
		echo "4 15 Starting up"
	fi
}

follow() {
	shown=
	# 0.25 s polls. A printer without a touchscreen UI never takes over: enough
	# after 3 minutes, not counting a flash
	n=0
	while [ $n -lt 720 ]; do
		ui_running && return
		now=$(step)
		if [ "$now" != "$shown" ]; then
			# fails once bootscreen has ended
			echo "$now" || return
			shown=$now
		fi
		sleep 0.25
		[ -e "$FLASHING" ] || n=$((n + 1))
	done
	echo "100 100 OpenCreator is running"
	sleep 1
}

follow | "$D/bootscreen"
