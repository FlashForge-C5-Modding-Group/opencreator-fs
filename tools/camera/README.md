# Camera tuning (parked)

A tuned firmware for the Creator 5's camera (Sunplus/Sonix, USB `05a3:9230`),
made from FlashForge's 1226, and the picture settings that go with it. Parked
because the look isn't settled. Nothing here is installed or used by OpenCreator.

**Measured on one camera only.** Others may have slightly different colours.
It was tuned with the chamber light on, no print running, no coloured filament.

## What it changes

| In the firmware | 1226 | 1268 |
| --- | --- | --- |
| Automatic exposure aims for | 52 | 36 |
| Lens colour tables | blue middle, pink edges | rebuilt (`lens-tables.bin`) |
| Shadow offsets red, green, blue | 0, 0, 0 | +1, -1, +3 |
| Edge sharpening, medium and strong | 48, 64 | 56, 126 |

`settings.py` has the settings, tuned and usual. **Both parts belong together:**
with the usual settings of `30-camera.sh`, 1268 is too colourful and oversharpened.

## Use it

```sh
python3 build.py x1226.bin V4L2_FWUpdate_mips out    # on a PC, or on the printer
```

Copy `out/*`, `flash.sh` and `settings.py` into one folder on the printer. Not
during a print:

```sh
sh flash.sh x1268.bin 1268
/usr/data/python-hf/bin/python3 settings.py
```

Back to FlashForge's: `sh flash.sh /usr/data/camera-firmware-1226/x1226.bin 1226`,
then `settings.py stock`.

## If this is picked up again

- `30-camera.sh` has to send these settings, only to a camera that reports 1268.
- Still wrong: a faint tint in the top left corner, coloured stripes on the vent
  and the belt (finer than the camera can resolve), grain on the bed, and about
  three times the grain with the chamber light at 5 %.
- Exposing longer (52 again) cuts the grain, but the lit side of the carriage
  turns into a flat white patch.
- Lowering the black level (register `0x2108`, firmware `0x5e35`) turns black red.
- Blue offset 4 turns the sides purple: the lens tables amplify it at the edges.
- The colour gains `0x2130`, `0x2134` and `0x2138` can't be used, the firmware
  rewrites them all the time.
- Normal sharpness is where most of the noise came from. 1268 sharpens strong
  edges at sharpness 0 instead (register `0x2186`).

Registers can be read and changed live through the camera's extension unit 4:
selector 2 takes the address (low byte first), selector 3 reads or writes the value.
