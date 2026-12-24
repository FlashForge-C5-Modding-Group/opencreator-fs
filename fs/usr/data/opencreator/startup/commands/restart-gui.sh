#!/bin/sh
# 40-grumpyscreen.sh, 41-helixscreen.sh and 42-happyscreen.sh start the screen again
kill $(pidof happyscreen) $(pidof grumpyscreen) $(pidof helix-watchdog) $(pidof helix-screen) 2>/dev/null
