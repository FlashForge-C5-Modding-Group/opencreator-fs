# USB drives

`moonraker/opencreator_usb.py`, a Moonraker component, mounts a USB drive when it's plugged in and
shows it as the `usb` folder of the G-code files, so Fluidd, Mainsail and every touchscreen list it.
Klipper and its config have no part in the mounting. The drive's folder disappears when it's pulled out.

- **Filesystems:** FAT32, exFAT, ext2/3/4, and NTFS read-only. All of them are in FlashForge's kernel.
  The largest partition that can be read is used. With several drives, only the first is shown.
- **Where:** mounted at `/tmp/opencreator-usb`; `usb` in the G-code folder is a link to it. Deleting
  that folder from the web UI fails instead of emptying the drive. A folder of your own called `usb`
  is left alone, and the drive isn't shown then.
- **Pulling it out** without ejecting is fine when nothing is being written to it (`flush` on FAT32,
  `sync` on the others).
- **Previews:** the 30 newest files get theirs when the drive is plugged in, never during a print.
  They're saved in `.thumbs` folders on the drive, unless it's read-only.

## Printing from it

A print started from `usb` is first copied to `from_usb` in the G-code folder, and the copy is what
prints. Klipper reads the file until the end of the print, and a failed read stops the print in place
with a hot nozzle on it. With a copy, the drive can be pulled out once the console says so, and
print history, reprinting and power-loss recovery keep working without it.

`from_usb` is a cache of at most 2 files: this print and the one before it, or only this one if the
storage would have under 200 MB left. A copy replaces the one with the same name.

Only prints started through Moonraker (`printer.print.start`, which the web UIs and touchscreens
use) are copied. A macro that runs `SDCARD_PRINT_FILE FILENAME="usb/..."` itself prints straight from
the drive, which then has to stay in.

## Turning it off

In `moonraker.conf`, then restart Moonraker:

```ini
[opencreator_usb]
enabled: False
```

On a tunneled printer Moonraker runs on the SBC, so a drive in the printer isn't shown.
