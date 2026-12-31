#!/bin/sh
# The ffmpeg Moonraker Timelapse renders with, at the lowest priority.
# 20-msmr.sh copies it to /usr/data/opencreator/timelapse/ffmpeg.
FF=/usr/prog/ffmpeg-402

# Timelapse's own settings (two threads, x264's medium preset) take about 80 MB,
# nearly all a 256 MB printer has free. These take about 40 MB and less than half
# the time, for a somewhat larger file. Timelapse's extraoutputparams come later
# in the command, so they still win.
prev=
for arg; do
    shift
    case "$prev $arg" in
        "-threads "*) set -- "$@" 1 ;;
        "-vcodec libx264") set -- "$@" libx264 -preset superfast -bf 0 ;;
        *) set -- "$@" "$arg" ;;
    esac
    prev=$arg
done

# FlashForge's ffmpeg needs its library folders; Entware's is the fallback
if [ -x "$FF/bin/ffmpeg" ]; then
    export LD_LIBRARY_PATH="$FF/lib:/usr/prog/x264/lib"
    exec nice -n 19 "$FF/bin/ffmpeg" "$@"
fi
exec nice -n 19 /opt/bin/ffmpeg "$@"
