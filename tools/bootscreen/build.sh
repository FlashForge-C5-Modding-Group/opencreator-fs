#!/bin/sh
# Builds firmware/bootscreen for the printer with Ingenic's toolchain:
#   INGENIC_SDK=/path/to/mips-xburst2-linux-toolchain-r6.0.0 sh tools/bootscreen/build.sh
set -e
cd "$(dirname "$0")"
OUT=../../fs/usr/data/opencreator/firmware/bootscreen
CC=${INGENIC_SDK:?set INGENIC_SDK to the toolchain}/bin/mips-xburst2-linux-gnu-gcc
"$CC" -O2 -Wall -Wextra -s -o "$OUT" bootscreen.c
chmod 755 "$OUT"
ls -l "$OUT"
