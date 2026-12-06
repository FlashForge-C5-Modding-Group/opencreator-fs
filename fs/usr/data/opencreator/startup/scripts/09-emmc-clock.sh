#!/bin/sh
# eMMC at 100 MHz instead of 25 on FlashForge's kernels (../emmc_clock.py),
# with FlashForge's Python, which every stock printer has.
PY=/usr/prog/Python-3.8.2
LD_LIBRARY_PATH=$PY/lib:/usr/prog/openssl-1.0.2d/lib:/usr/prog/libffi-3.4.4/lib \
    exec "$PY/bin/python3" "$(dirname "$0")/../emmc_clock.py"
