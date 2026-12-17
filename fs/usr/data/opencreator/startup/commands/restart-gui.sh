#!/bin/sh
# 40-grumpyscreen.sh, 41-helixscreen.sh and 42-c5screen.sh start the screen again
kill $(pidof grumpyscreen) $(pidof helix-watchdog) $(pidof helix-screen) $(pidof c5screen) 2>/dev/null
