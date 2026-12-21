# Touchscreen: GrumpyScreen or HelixScreen

The installer puts one touchscreen UI on the printer, GrumpyScreen or HelixScreen. Both can be
installed, but only one runs: `startup/scripts/40-grumpyscreen.sh` and `41-helixscreen.sh` each start
their screen only when its binary is executable, so the other one is kept on the printer, not
executable.

**HelixScreen is meant for 512 MB printers.** Some Creator 5 units have 512 MB of RAM and some
256 MB (`MemTotal` about 470 MB or 225 MB in `/proc/meminfo`); HelixScreen is the heavier
screen (about 5 MB less available memory than GrumpyScreen at idle, measured on a 256 MB Creator 5 Pro), and a 256 MB unit running Klipper and Moonraker has little to spare. Under
384 MB, the installer labels HelixScreen *not recommended* and shows a stronger warning (freezes,
MCU shutdowns, no support) with a countdown before *Install anyway*; it still installs it if you
insist. `oc-switchscreen helix` needs `--force` there. Nothing blocks it at boot.

## Switching

Over SSH on the printer:

```sh
oc-switchscreen            # which screen is on, and whether it's running
oc-switchscreen grumpy     # GrumpyScreen on, HelixScreen off
oc-switchscreen helix      # HelixScreen on, GrumpyScreen off (--force on a 256 MB printer)
```

It switches right away, no reboot needed, and the choice stays after a reboot. It:

1. refuses HelixScreen on a 256 MB printer unless given `--force`, and either switch while a print
   is running or paused;
2. makes the chosen screen's binary executable and the other's not;
3. stops both screens and their startup loops, then starts the chosen one's startup script;
4. records the choice in `/usr/data/opencreator/install.json` (`"touchscreen"`), so a later install or
   update keeps it.

A screen that was never installed can't be switched to: install it with the OpenCreator Installer's
touchscreen setting. Each screen's installer also adds it to Moonraker's update manager.

`startup/scripts/10-klipper.sh` (SoC) and `tunneled/tunneled.sh` (tunneled) link the command into
`/opt/bin` at boot. Until a printer has booted once with it, run it as
`sh /usr/data/opencreator/startup/commands/oc-switchscreen`.
