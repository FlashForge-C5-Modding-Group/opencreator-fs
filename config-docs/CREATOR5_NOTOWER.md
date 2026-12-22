# Creator 5 notower

Notower replaces the slicer's prime tower on multi-tool prints. After every tool
change during the print, the new tool goes to the purge bucket, purges a set
weight of filament there, then AFC takes it back to the print. Slice with the
prime tower off. It needs a poop bucket fitted on the printer for the purged
filament to drop into; a nozzle brush is recommended, so the purge doesn't
trail back onto the print.

## Turning it on

There is no switch. A print uses notower when its G-code has a `poop=<grams>`
line (`; poop=0.05`, the `;` is optional) and it uses more than one tool.

- `poop=` without a number is 0.05 g; `poop=0` turns it off.
- Kalico's print dispatcher (`creator5_start_command` in `virtual_sdcard.py`)
  turns the line into `POOP=<grams>` on the `C5_PRINT_START` it builds. It also
  adds `DENSITY<n>` for each used tool, from Orca's `filament_density`, and
  `RETRACT<n>`, from Orca's tool-change retraction
  (`filament_retract_length_toolchange`, else `retract_length_toolchange`).
- A file with its own `C5_PRINT_START` line ignores the `poop=` line. Put
  `POOP=<grams>` (and `DENSITY0`..`DENSITY3`, `RETRACT0`..`RETRACT3`,
  `FLOW0`..`FLOW3` if you like) on that line instead.
- OpenCreator Send's **Notower** box does both: it writes `; poop=<grams>` at
  the top of the file and adds `DENSITY<n>`/`RETRACT<n>`/`FLOW<n>`/`POOP` to its own
  `C5_PRINT_START` line, or to one already in the file.

## What happens

1. `C5_PRINT_START` clears notower, then arms it at the very end of print start,
   after the purge lines and the first tool's pickup. It's armed only with
   `POOP` and more than one tool in `TOOLS` and the slicer's `USED_TOOLS`. Print
   start keeps each head's print temperature for it: `PRINT_TEMP0..3`, which
   OpenCreator Send takes from the slicer's `nozzle_temperature` (after the
   first layer), else the first-layer `HOTEND`/`HOTEND0..3` for files sent
   without it. It also keeps each head's density, tool-change retraction and
   volumetric speed limit (`FLOW<n>`, from Orca's
   `filament_max_volumetric_speed`, in mm³/s). Like the other per-tool values,
   `PRINT_TEMP<n>`, `DENSITY<n>`, `RETRACT<n>` and `FLOW<n>` follow AFC's
   colour-to-head map.
2. AFC's `custom_tool_swap` is `_OC_TOOL_SWAP T=<n>` in
   `printer.afc-standalone.cfg`. It runs `C5_TOOL_SELECT`, then
   `_OC_NOTOWER_PURGE` when notower is armed and the print is running (not
   paused).
3. `_OC_NOTOWER_PURGE`:
   - goes to the bucket with `C5_MOVE_TO_PURGE_BUCKET`, at `travel_speed` and
     `travel_accel`. The bucket is on the frame and the head only moves in XY,
     so the print position is kept; the move only ever raises Z (to `safe_z`
     when lower), never brings the bed up;
   - heats the tool to that print temperature (its current target only when
     there's none), so it doesn't purge hotter and then cool down on the print,
     and waits until it's within 2 °C. It heats at the bucket, so ooze lands
     there;
   - runs the part cooling fan at `purge_fan` (full by default, so the purge
     sets as it comes out; 0 lets it pile up and curl in the bucket) and purges
     `grams / density / filament area` mm, in moves of at most 100 mm
     (`max_extrude_only_distance` is 500), at the tool's `FLOW<n>` mm³/s (else
     `flow`);
   - retracts the tool's `RETRACT<n>` (else `retract`) mm, against oozing on
     the way back. The slicer pushes its tool-change retraction back out on the
     tool's first move after the change (`G1 E3` for 3 mm); retracting the same
     length here means that push only refills the nozzle instead of leaving a
     blob on the part;
   - with `variable_wipe: 1` (off by default) and the **purge_wipe** switch on,
     wipes the nozzle on the pad (`C5_PURGE_WIPE_NOW`, see the toolchanger
     page's Purge wipe), as the other purges do, with notower's own `wipe_*`
     settings below for that wipe only;
   - puts the fan back
     to the print's speed as the retract ends and leaves straight away: 5 mm
     along X out of the bucket corner (`C5_LEAVE_PURGE_BUCKET`), then out
     through `prep_approach_x/y` (X250 Y250), the way it came in, at
     `travel_speed`, as every other purge leaves.

   AFC then moves back to the print in a straight line from there. Without the
   waypoint that line started in the bucket corner, beside the docked tools.
4. `C5_PRINT_STOP` (the end of the print, and a cancel) clears notower.

Print start's own tool selections (priming, purge lines, the first tool) come
before it's armed, so they never purge. Tool changes by hand while paused don't
purge either.

## Settings

In `[gcode_macro _OC_NOTOWER]` in `printer.creator5.cfg`:

| Variable | Default | |
| --- | --- | --- |
| `variable_travel_speed` | 300 | trip to the bucket, mm/s (`C5_MOVE_TO_PURGE_BUCKET SPEED`) |
| `variable_travel_accel` | 20000 | trip to the bucket, mm/s² (`ACCEL`) |
| `variable_flow` | 10.0 | purge flow, mm³/s, for tools the file gives no `FLOW<n>` for |
| `variable_retract` | 1.0 | retract after the purge, mm, for tools the file gives no `RETRACT<n>` for |
| `variable_default_density` | 1.24 | g/cm³ when the slicer gives no density (PLA) |
| `variable_purge_fan` | 1.0 | part fan during the purge, 0 to 1. With the purge wipe on, the wipe runs the fan at full for `FAN_TIME` (2 s by default) after the purge unless `wipe_fan` is 0 |
| `variable_wipe` | 0 | 1 also wipes on the pad after notower's purges, when the **purge_wipe** switch is on. It runs on every tool change and adds a few seconds each |
| `variable_wipe_shape` | `''` | `'circle'` or `'strokes'`, with the quotes: the shape of the notower wipe (`SHAPE`). Any other word is left out, so the saved shape is used |
| `variable_wipe_loops` | -1 | circles in the notower wipe (`LOOPS`), 1 to 200, for the circle shape |
| `variable_wipe_passes` | -1 | strokes in the notower wipe (`PASSES`), 1 to 25, odd (even rounds up), for the strokes shape |
| `variable_wipe_fan_time` | -1 | seconds of full part fan before the notower wipe (`FAN_TIME`), 0 to 30 |
| `variable_wipe_fan` | 1 | 0 leaves the part fan as the purge had it (`FAN=0`): no fan time, no full fan during the wipe. With `purge_fan` 0 the fan stays off from the purge to the end of the wipe |

The `wipe_*` settings change notower's wipe only. Print start, `RESUME`,
filament loads and the other purges keep the saved `C5_PURGE_WIPE` settings, so
notower's wipe, which runs on every tool change, can be tuned short without
changing those. `''` and -1 use the saved `C5_PURGE_WIPE` setting. A number
above its range is lowered to the highest allowed, so a wrong value never
cancels a print. They need a
Kalico whose `C5_PURGE_WIPE_NOW` takes `SHAPE`, `LOOPS`, `PASSES`, `FAN_TIME`
and `FAN`; an older one ignores them and wipes with its saved settings.

`_OC_NOTOWER` on its own prints whether notower is armed and how much it purges,
and what its wipe will do, for example:

```
notower: 0.05 g per tool change
notower wipe: strokes, 1 pass, fan 2 s
```

A value marked `(from C5_PURGE_WIPE)` is the saved one, because notower's own
setting is `''`, -1 or an unknown shape. With no wipe it says why: `variable_wipe 0`, the
purge_wipe switch off, or a Kalico without `C5_PURGE_WIPE_NOW`.

## Time

0.05 g of PLA (the default) is about 17 mm of 1.75 mm filament. At 10 mm³/s
that's about 4 s of purging per tool change, plus heating and the trip to the
bucket. After the purge the head moves 5 mm straight out of the bucket along X
(`purge_exit_x` in `[creator5_toolchanger]`) before AFC takes it back to the
print, so it doesn't clip a docked toolhead.
