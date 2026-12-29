#!/bin/sh
# Keeps the kernel from holding 64 MB of RAM back. When memory gets fragmented,
# Linux raises a zone's reserve by one block of pages, and FlashForge's kernels
# make those blocks 64 MB. It can stay that way until the next reboot, and Fluidd
# and Mainsail count it as used. Only 512 MB printers have a zone big enough for
# it; on 256 MB ones this changes nothing. Runs on tunneled printers too
# (tunneled.sh).
VM=/proc/sys/vm
[ -e "$VM/watermark_boost_factor" ] || exit 0
echo 0 > "$VM/watermark_boost_factor" || exit 1

# Writing min_free_kbytes, even with the value it has, sets the reserves up
# again: that gives back a block that is already held.
keep=$(cat "$VM/min_free_kbytes") && [ -n "$keep" ] && echo "$keep" > "$VM/min_free_kbytes"
