# Touchscreen: GrumpyScreen, HelixScreen or c5screen

The installer puts one touchscreen UI on the printer, GrumpyScreen, HelixScreen or c5screen. More
than one can be installed, but only one runs: `startup/scripts/40-grumpyscreen.sh`,
`41-helixscreen.sh` and `42-c5screen.sh` each start their screen only when install.json names it and
its binary is executable, so the others are kept on the printer, not executable.

**c5screen** ([source and releases](https://github.com/zanchovi/c5screen)) is a small static binary
made for the Creator 5 (`/usr/data/c5screen/c5screen`, about 2 MB of memory). It talks to Klipper on
the printer, so the installer offers it in SoC mode. Its settings are in
`/usr/data/c5screen/c5screen.cfg`, kept across updates. Screen sleep (`sleep_sec`, seconds) only
turns the backlight off, never blanks the framebuffer: on this panel a blank also cuts touch and the
LCD until a reboot. It ships with sleep off (`sleep_sec = 0`). It logs to `/tmp/c5screen.log`.

**HelixScreen is meant for 512 MB printers.** Some Creator 5 units have 512 MB of RAM and some
256 MB (`MemTotal` about 470 MB or 225 MB in `/proc/meminfo`); HelixScreen needs about 60 MB
more than GrumpyScreen, which a 256 MB unit running Klipper and Moonraker can barely spare. Under
384 MB, the installer labels HelixScreen *not recommended* and shows a stronger warning (freezes,
MCU shutdowns, no support) with a countdown before *Install anyway*; it still installs it if you
insist. `oc-switchscreen helix` needs `--force` there. Nothing blocks it at boot.

## Switching

Over SSH on the printer:

```sh
oc-switchscreen            # which screen is on, and whether it's running
oc-switchscreen grumpy     # GrumpyScreen on, the others off
oc-switchscreen helix      # HelixScreen on, the others off (--force on a 256 MB printer)
oc-switchscreen c5         # c5screen on, the others off
```

It switches right away, no reboot needed, and the choice stays after a reboot. It:

1. refuses HelixScreen on a 256 MB printer unless given `--force`, and either switch while a print
   is running or paused (HelixScreen needs about 60 MB more memory);
2. makes the chosen screen's binary executable and the others' not;
3. stops all screens and their startup loops, then starts the chosen one's startup script;
4. records the choice in `/usr/data/opencreator/install.json` (`"touchscreen"`), so a later install or
   update keeps it.

A screen that was never installed can't be switched to: install it with the OpenCreator Installer's
touchscreen setting. GrumpyScreen's and HelixScreen's installers also add them to Moonraker's
update manager; running the installer again updates c5screen.

`startup/scripts/10-klipper.sh` (SoC) and `tunneled/tunneled.sh` (tunneled) link the command into
`/opt/bin` at boot. Until a printer has booted once with it, run it as
`sh /usr/data/opencreator/startup/commands/oc-switchscreen`.
