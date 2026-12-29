# 2D graphics engine

The X2600 has a 2D engine (Vivante GC200) that FlashForge's firmware leaves
unused. LoopScript's `35-2d-engine.sh` loads a driver for it at boot, on normal
and tunneled printers. Programs then find it at `/dev/c5_2d`, and can hand it
fills, copies, quarter turns, see-through pictures, masks, pictures to make
larger or smaller, and video (YUYV). On its own the driver changes nothing on
the screen.

`startup/2d-engine/c5_2d.ko` is built by
[c5-2d-module](https://github.com/FlashForge-C5-Modding-Group/c5-2d-module) for
FlashForge's kernel, which stays as it is. `insmod` refuses it on another
kernel. Custom kernels (recognised by `/proc/config.gz`) need their own build of
it, `startup/2d-engine/c5_2d-<uname -r>.ko`. Without that nothing is loaded.
They have their own state file too, `2d-engine-<uname -r>.state`.

Before a kexec into another kernel the driver has to be off (`never load it`
below, then a restart): the engine never stops reading the driver's memory.

## When loading it goes wrong

While the module loads, its checksum is in
`/usr/data/opencreator/2d-engine.state` and the hardware watchdog is on. If the
printer hangs, the watchdog restarts it. The next start finds the checksum,
leaves this module alone and starts everything else as usual. An update with
another module tries again by itself.

| To | Over SSH |
|---|---|
| try the same module again | `rm /usr/data/opencreator/2d-engine.state` |
| never load it | `echo off > /usr/data/opencreator/2d-engine.state` |

Either counts from the next restart: a loaded module can't be unloaded.

Log: `/usr/data/logs/2d-engine.log`. `dmesg | grep c5_2d` shows what the driver
says itself.
