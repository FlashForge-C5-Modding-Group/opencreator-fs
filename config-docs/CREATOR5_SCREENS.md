# Touchscreen: HappyScreen, GrumpyScreen or HelixScreen

The installer puts one touchscreen UI on the printer: HappyScreen (recommended), GrumpyScreen or
HelixScreen. All can be installed, but only one runs: `startup/scripts/40-grumpyscreen.sh`,
`41-helixscreen.sh` and `42-happyscreen.sh` each start their screen only when its binary is
executable, so the others are kept on the printer, not executable.

HappyScreen lives in `/usr/data/happyscreen` and comes from
[its releases](https://github.com/FlashForge-C5-Modding-Group/HappyScreen/releases). Its settings are
`happyscreen.cfg` in the config folder (tunneled: next to its binary), apart from GrumpyScreen's
`grumpyscreen.cfg`.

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
oc-switchscreen happy      # HappyScreen on; downloads it first if it isn't installed
oc-switchscreen grumpy     # GrumpyScreen on
oc-switchscreen helix      # HelixScreen on (--force on a 256 MB printer)
oc-switchscreen update     # HappyScreen to its latest release, whether it's on or off
```

Moonraker's update manager updates HappyScreen when Klipper runs on the printer. On a tunneled printer
`oc-tunneled` does, through `oc-switchscreen update`. The running screen restarts itself.

It switches right away, no reboot needed, and the choice stays after a reboot. It:

1. refuses HelixScreen on a 256 MB printer unless given `--force`, and any switch while a print
   is running or paused (HelixScreen needs about 60 MB more memory);
2. makes the chosen screen's binary executable and the others' not;
3. stops the screens and their startup loops, then starts the chosen one's startup script;
4. records the choice in `/usr/data/opencreator/install.json` (`"touchscreen"`), so a later install or
   update keeps it.

Except for HappyScreen, a screen that was never installed can't be switched to: install it with the OpenCreator Installer's
touchscreen setting. Each screen's installer also adds it to Moonraker's update manager.

`startup/scripts/10-klipper.sh` (SoC) and `tunneled/tunneled.sh` (tunneled) link the command into
`/opt/bin` at boot. Until a printer has booted once with it, run it as
`sh /usr/data/opencreator/startup/commands/oc-switchscreen`.
