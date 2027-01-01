# Creator 5 Klippy toolchanger

The host code lives in `kalico/klippy/extras/creator5_toolchanger.py`.
`printer.base.cfg` includes `printer.creator5.cfg` and
`printer.afc-standalone.cfg`. AFC owns T0 through T3. Install the AFC Klipper
add-on before using this config; stock Klipper does not provide the
`[AFC_Toolchanger]` and `[AFC_extruder]` objects.

Tool presence comes only from the eight physical `extruder_pos1..4` and
`extruder_grab1..4` inputs on the eheaterboard. The Creator 5 toolchanger
checks those pins for motion and status; AFC's `on_shuttle` view follows the
same check through each tool's `creator5_tool_index`. Filament switches and
AFC's saved selection do not determine which head is mounted. Missing or
contradictory mount switches report no tool and block tool motion.
In AFC status, a parked Creator 5 head reports `Parked` even if it has
filament loaded. Only the head confirmed by the dock/grab pins can report
`Idle` or `Printing`. PREP logs filament-switch presence separately from the
physical `mounted`/`parked` state.
Each standalone AFC extruder sets `auto_load_on_tool_: False`, so a
filament-switch transition updates AFC's presence state without automatically
extruding. Tool selection only performs Creator 5 pickup/docking and logical
extruder activation; explicit filament loading and print-purge remain
separate commands. Slicer `T0`–`T3` commands take the same swap-only path;
they do not run AFC's standalone lane unload/load routine.

The four dock positions in `printer.creator5.cfg` are the factory defaults
decoded from `Config::initExtruderConfig()` in `firmwareExe.i64`, not
measurements of this printer. They correspond to the firmware's
`x_check_pos/y_check_pos` through `x_check_pos3/y_check_pos3` fields:

| Tool | X | Y |
| --- | ---: | ---: |
| T0 | 298.219 | 56.472 |
| T1 | 298.605 | 107.100 |
| T2 | 298.200 | 156.920 |
| T3 | 298.238 | 207.140 |

At Klippy startup, existing values in
`/usr/data/firmwareRes/config/extruder.json` take precedence over those
fallback defaults for the reference, all four tool measurements, and all
four dock coordinates. The stock `zoffset.json` per-tool adjustments are
loaded separately and added to the measured relative Z offsets.

The same binary uses an X=250 approach, X=280 pre-dock point, a final
approach to each tool's X/Y mount, `MOTOR_GRAB`, a 20 mm X pullback, and
`MOTOR_GRAB2`. The release path uses `MOTOR_RELEASE`. Klippy verifies the
stock dock and grab inputs before and after motion, checks the doors only while
the chamber heater has a nonzero target or output, requires
homed axes, limits automatic coordinate corrections, and disables heaters if
post-motion tool verification fails. The startup scan follows the binary's
four-direction levelboard measurement around the calibration target.

Toolchange speeds are configured in `printer.creator5.cfg` in mm/s:
`clear_travel_speed`, `clearance_z_speed`, `dock_approach_speed`,
`pickup_predock_speed`, `pickup_latch_speed`, `pullback_speed`, and
`departure_speed`. `pickup_accel` is in mm/s². The 600 mm/s clear-travel
setting applies only before entering the dock; close-range and departure
moves retain independent lower limits. Only the last `dock_predock_offset` mm
into a dock (6) and the run from `pre_dock_x` to the head (292, about 6.5 mm)
are at contact speed. `release_latch_wait_ms` and `pickup_latch_wait_ms` are
zero; `toolchange_sensor_settle_ms` (50) gives the dock and mount switches
time to settle before each check. `M400`, synchronous motor commands, and
post-move dock/grab switch verification remain.

Before travelling, a tool change lowers the bed to `safe_z` (10 mm). In a
print sliced by object, it lowers the bed further, to the tallest part printed
so far plus `by_object_z_clearance` (2 mm, the same margin PAUSE uses), so the
head clears finished objects on its way to the docks and back.

A change stops about six times to check switches, and the first move after
each stop is scheduled `toolchange_start_delay` seconds ahead (0.1; the
toolhead default is 0.25). The klippy log has one line per change with the
time to each check, for example `Creator 5 toolchange T0->T1: 3.43s (dock
seated +1.12, unlocked +0.48, ...)`.

When a head doesn't seat in its dock (dock switch open after `dock_seat_retries` + 1 approaches), X/Y may have
lost steps. The head stays locked on, backs out to the pre-dock point, Z moves by `dock_rehome_z` (default 2,
relative, so the bed moves 2 mm away from the nozzle), `G28 X Y` runs, and the dock is tried again with the same number of approaches. Only if that fails
too are the heaters turned off and the print stopped. `dock_rehome: False` turns this off.

On the way to a dock (to pick up or park), the head moves to the dock's Y at `approach_x` in one diagonal move.
From outboard of `approach_x` it first backs out along X, then moves along Y.

## First-time setup dialog

After installing, Fluidd, Mainsail and the touchscreen show a short setup
dialog. It is a series of `action:prompt` pages from `printer.misc.cfg`, so
any client that shows Klipper prompts can answer it.

| Page | Text | Buttons | Effect |
| --- | --- | --- | --- |
| OpenCreator | Welcome, and that all previous settings were imported (input shaper and PID from FlashForge's calibration, tool offsets, Z offsets and dock positions) | Let's get started! | Next page |
| Pressure Advance Calibration | Run pressure advance calibration (flow calibration) at the start of every print? | No / Yes | Sets the `flow_calibration` switch |
| Purging | Purge each tool into the bucket at the start of every print? | No / Yes | Sets the `purge` switch |
| Clog Detection | Do you want Clog Detection enabled? | No / Yes | Sets the `clog_detection` switch |
| Bed Heat Soak | Do you want bed heat soaking enabled? | No / Yes | Sets the `bed_soak` switch |
| Offsets and docking | Where the offsets come from, and the calibration commands if they're off | Next | Next page |
| VFA compensation | Recommends recalibrating VFA once, what it does, and where to run it (VFA, under Calibrations) | Next | Next page; nothing runs |
| Thank you! | Thanks for using OpenCreator, Public Beta 0.2.0, and the Discord link, https://discord.gg/RsdkqDtfww | Finish | Closes the dialog |

**Clog Detection.** With it on, a tool's filament wheel (`fm_exN`) stopping
while that tool is printing and its filament switch still sees filament
pauses the print with `E0163 ... clog detected`. With it off, the wheel is
ignored; running out of filament is still handled by the filament switch and
AFC either way.

**Bed heat soak.** With it on, print start waits for the bed to reach its
target, then soaks for `bed_soak_minutes` (configured in `printer.creator5.cfg`,
2 minutes by default). This applies whether the print probes a fresh mesh,
loads the saved `default` mesh, or runs without a mesh. Soak is skipped if the
bed is unheated or the target is below `bed_soak_min_temp` (45 °C by default).

**Bed mesh docks the tool first.** The probe is on the carriage, so
`BED_MESH_CALIBRATE` (wrapped in `printer.mesh.cfg`; Klipper's own command is
`_OC_BED_MESH_CALIBRATE`) docks an attached tool with `AFC_UNSELECT_TOOL`
before probing, wherever the mesh is started from. It refuses to mesh while
the tool sensors report an error.

The answers are the same switches shown under Fans & Outputs and set by
`C5_MISC_BED_SOAK_ON`/`OFF` or `SET_PIN PIN=clog_detection VALUE=1`, so they
can be changed at any time later. Like the other Misc switches, they are saved
in `c5_misc_variables.cfg` and survive restarts.

### When it shows

Klipper cannot tell when a browser opens, so the dialog is driven from
Klipper's side instead:

- `C5_FIRST_SETUP_CHECK` runs 10 seconds after Klipper starts and shows the
  dialog, then shows it again every 60 seconds. A browser opened later sees
  it within a minute.
- It returns on the page last reached, so closing it part way and coming back
  does not start over. A Klipper restart does start over, at the welcome page.
- It is not shown while a print is printing or paused; the 60 second check
  keeps waiting until the printer is idle.
- Reaching the last page saves `c5_first_setup_done: 1` in
  `c5_misc_variables.cfg` and stops the check. From then on it never shows on
  its own, including after updates that keep that file.

### Running it again

- `C5_FIRST_SETUP` opens the dialog at the welcome page. It only shows the
  dialog; answering it changes those switches again.
- To have it show on its own again, as on a fresh install, remove the
  `c5_first_setup_done` line from `c5_misc_variables.cfg` (or run
  `SAVE_VARIABLE VARIABLE=c5_first_setup_done VALUE=0`) and restart Klipper.

## First use

1. Confirm each `QUERY_BUTTON BUTTON=extruder_pos1` through `pos4` and
   `extruder_grab1` through `grab4` reports the expected state. A parked head
   should have its dock switch pressed and grab switch released. A mounted
   head should show the reverse. Verify `topDoor` and `frontDoor` report
   `PRESSED` while open.
2. Run `C5_TOOL_STATUS` and `C5_MOUNT_COORDS` before any tool motion.
3. Verify the `[e_stop Z]` levelboard trigger path and the fixture clearance
   before running automatic XYZ calibration. The factory sequence probes Z
   first, then scans XY 0.6 mm above that contact height. `scan_height` is
   needed only for the XY-only recovery path or `Z=0` calibration.
4. After a dry pickup and park, use `C5_MOUNT_CORRECT T=0 X=... Y=... SAVE=1`
   for each measured mount center. `SAVE=1` writes the selected holder's
   coordinates to `extruder.json` with a backup, so startup reloads them.
   It does not require `SAVE_CONFIG`.

## Extruder Position Calibrate

The stock **Extruder Position Calibrate** workflow measures holder coordinates.
It is separate from **Extruder Offset Calibration**, which aligns the nozzles
for printing. The operator selects T0–T3 and manually moves the master
carriage to the selected holder after the motors are released. The stock code
waits for its grab/holder sensor state, then uses `HDHOME` against the X and Y
endstops to measure the holder position. It releases and re-docks the head,
then writes the measured `x_check_pos*` and `y_check_pos*` fields to
`extruder.json`. Those coordinates are subsequently used for tool pickup and
docking.

`EXTRUDER_POSITION_CALIBRATE` without `T` asks for a T0–T3 selection.
After homing XYZ, parking every head, cooling the toolheads, and raising Z
above `safe_z`, run `EXTRUDER_POSITION_CALIBRATE T=0` (or T1–T3). The port
releases the X/Y motors for manual alignment, waits up to 30 seconds for the
selected holder and grab sensors, pauses five seconds for you to release your
hand, measures X/Y with `[hd_home X]` and `[hd_home Y]`
(travelling at 200 mm/s to 10 mm short of where the saved holder position puts
each endstop, or `max_mount_correction` + 5 mm if that is wider, and measuring
slowly only from there), rehomes XY to discard the temporary measurement frame, then re-docks at the
measured coordinates and verifies
the head, then updates **only** that tool's `x_check_pos*` and `y_check_pos*`
fields in `extruder.json`. It creates a timestamped backup first. A timeout,
sensor mismatch, endstop error, or correction beyond `max_mount_correction`
stops without saving; rehome XY before other motion. This guided motion
workflow is implemented but **not yet validated on hardware**.

`C5_MOUNT_CORRECT` remains a manual-coordinate command.
`C5_MOUNT_PROBE T=... CENTER_X=... CENTER_Y=... SCAN_Z=...` is a separate,
experimental levelboard-fiducial probe; it does not reproduce the stock
holder calibration and should not be used as its substitute. Do not infer a
safe probing height from the factory mount coordinates.

`C5_TOOL_OFFSET_CALIBRATE T=0 Z=1 SAVE=1 BUILDPLATE_REMOVED=1` probes Z using `[e_stop Z]`, then
measures XY using `[e_stop X]` and `[e_stop Y]` on `levelboard:PD0`. It
stores raw T0 to T3 measurements; G-code offsets are relative to T0, with
the separate `zoffset.json` per-tool adjustment added to Z. `SAVE=1` writes
`extruder.json`, which is what's loaded at startup; there's no `SAVE_CONFIG`
step.

**Baby stepping is kept.** Every baby step (Fluidd's or Mainsail's, any
`SET_GCODE_OFFSET Z_ADJUST=`) is added straight to the attached nozzle's
`zoffset.json` adjustment (`z_offset_t1`–`z_offset_t4` for T0–T3, the same
value the stock touchscreen sets). Each nozzle has its own value, and the step
goes to whichever head the mount sensors say is attached. The `Z_ADJUST` step
itself is saved, so it's kept even after a restart with the tool still on.
The file is read first, so a value something else wrote isn't lost.

Every pickup, `C5_AUTO_NOZZLE_Z`, and the print-time Z on a toolchange read
`zoffset.json` again and apply that nozzle's value: the file is what's used,
including edits made outside Klipper. If it can't be read then, the last good
values are used and the console says so; a print isn't stopped over it.

Docking during a print, print end and cancel (`C5_SAVE_BABYSTEP` in
`C5_PRINT_STOP` and `CANCEL_PRINT`) also save the difference between the
offset the toolchanger set and the live one, to catch Z changes made some
other way. A step saved as it happened isn't counted again. A change larger than 1 mm isn't
treated as baby stepping and isn't saved, and a failed save only prints a
message, never stops the print. `persist_babystep: False` in
`[creator5_toolchanger]` turns it off (`C5_SAVE_BABYSTEP FORCE=1` still
saves). Baby steps don't back up `zoffset.json`. The dock, print-end and
`C5_SAVE_BABYSTEP` saves do, as the touchscreen save does.

`LIST_BABYSTEP` (`C5_LIST_BABYSTEP`) shows the saved adjustment for each tool,
and `CLEAR_BABYSTEP TOOL=1` (`C5_CLEAR_BABYSTEP T=1`) resets it to 0. Leave
`TOOL` out, or pass `ALL`, for all four. Clearing the attached tool also takes
the adjustment off its current Z offset. This is the same value the
touchscreen's Z offset sets, so clearing it clears that too.

For `TOOL=ALL`, the stock touchscreen's ordinary calibration pin is also
used before any tool is picked up. The bare carriage's `[probe]` on
`eboard:PG0` measures X43/Y226 and the cylinder location from `test.json`
three times each. A spread of 0.1 mm or more, or a difference between the
locations below 0.8 mm, aborts calibration as an untrustworthy reading or
possible installed build plate. Its first Z reading limits the levelboard
Z approach (never past `z_probe_target`). The levelboard still measures the
actual fixture and each nozzle; the ordinary pin alone is not used as a
tool offset. A single-tool run with a head already mounted cannot repeat
the bare-carriage pin check, so use `TOOL=ALL` for the complete stock-like
sequence.

Normal attached-head recovery uses `C5_PREPARE_MACHINE` with the build plate
installed. It homes X/Y and docks the detected head, without measuring nozzle
offsets or probing Z. The configured `safe_z_home` clearance hop is still used
before XY travel, including when Z is unreferenced. This is distinct from
explicit extruder offset calibration, which requires plate removal.
An all-axis `G28` (including the touchscreen Home All action) uses this same
physical-pin check. With a head mounted it homes XY, verifies and docks that
head, then homes only Z; it does not home XY a second time. With all heads
parked it uses Klipper's normal all-axis homing. A partial `G28 Z` is rejected
while a head is mounted.

Run `C5_CALIBRATE_OFFSETS` with no arguments to be walked through it in a
Fluidd/Mainsail prompt: all tools or one tool, then build-plate removal, then
(single tool only) whether to also refresh the levelboard probe reference.
All-tool calibration offers to home first, with the plate still installed,
if the printer is not homed. When Z is homed, the bed is lowered to
`plate_removal_z` (60 mm by default, set in `[creator5_toolchanger]`) before
the removal prompt, so the plate slides out under the nozzle; a bed that is
already lower stays put. The final answer runs the command below with
the matching arguments. The prompt is built into the toolchanger module of
Kalico as `C5_OFFSET_WIZARD`; the firmware's own
`C5_TOOL_OFFSET_CALIBRATE` and `C5_CALIBRATE_ALL_OFFSETS` open it too when
run without arguments (the latter starting at the plate step).

The config-level wrapper first prompts for build-plate removal and stops
without moving. Once the plate is removed, rerun it as
`C5_CALIBRATE_OFFSETS TOOL=0 BUILDPLATE_REMOVED=1`. The specified tool
must already be physically mounted; home XYZ first. Doors may remain open if
the chamber heater is off. It
automatically probes Z, then scans XY at the measured Z +0.6 mm. `SAVE=1`
writes `/usr/data/firmwareRes/config/extruder.json` after making a timestamped
backup. That file is what's loaded at startup, so there's no `SAVE_CONFIG`
step; nothing is staged for it. `Z=0 SCAN_Z=<measured height>` is an opt-in XY-only mode. The
single-tool wrapper does not pick up or dock heads automatically.

To measure all four in one run, first call `C5_CALIBRATE_OFFSETS TOOL=ALL` to
see the removal prompt, remove the build plate, then call
`C5_CALIBRATE_OFFSETS TOOL=ALL BUILDPLATE_REMOVED=1`. It requires
XYZ already homed and all heads parked. It first checks the ordinary probe
pin, then probes Z and scans XY for the bare levelboard reference; AFC then
selects, probes Z, scans XY, and docks
T0 through T3 in order. Each XY scan uses its own measured Z +0.6 mm. After
all four succeed, it writes `extruder.json` atomically with a timestamped
backup. The stock `zoffset.json` is read as a
separate per-tool fine adjustment and is not overwritten. If any step fails, the sequence stops without
writing `extruder.json`, possibly with a head still attached. Inspect the
tool and sensor state before resuming.

The factory `ff_eddy.py`, `e_stop.py`, and `hd_home.py` Klippy modules are
present in Kalico. This port fixes their incompatible probe call and
the `REMOVE_PEEL` response handler. Keep the stock `[ff_eddy levelboard]`,
`[e_stop X]`, `[e_stop Y]`, and `[e_stop Z]` sections in the printer config.

`[ff_eddy]` only sends `trigger_threshold` to its board when Klippy
connects. Its `GET_BASIC_PARAM_*`, `REMOVE_PEEL_*` and
`SET_TRIGGER_THRESHOLD_*` commands are manual diagnostics; nothing in
OpenCreator or the stock firmwareExe calls them. With Kalico's MCU firmware the
configured values (eboard -20, levelboard 25) are already the firmware
defaults, and the eboard replaces its threshold with one measured from sensor
noise after each calibration. The sections are kept for printers still on
FlashForge's MCU firmware, and because removing the module would stop
existing configs that list them from loading.

## Extruder Rotation Calibration

`C5_EXTRUDER_ROTATION_CALIBRATION` (or `C5_EXTRUDER_ROTATION_CALIBRATE`)
sets a tool's `rotation_distance` from its `fm_exN` filament wheel. It homes
if needed, picks up the tool with AFC, moves to the purge bucket, heats,
applies nozzle Z (`C5_AUTO_NOZZLE_Z`), primes 5 mm, then extrudes a known length. During that extrusion it counts
the wheel's pulses. The measured length is the pulse count times
`wheel_mm_per_pulse`, and the new rotation distance is the current one
scaled by measured ÷ requested. The new value is applied immediately and
staged for `SAVE_CONFIG`. When it finishes or is cancelled, it cools the nozzle at the wiper
(`C5_COOL_FOR_DOCK`), turns the heater off and docks the tool with
`AFC_UNSELECT_TOOL`. If it fails or times out, it only turns the heater off
and leaves the tool mounted. Without `TOOL`, it asks which tool
to calibrate.

| Parameter | Default | |
|---|---|---|
| `TOOL` | prompt | 0–3 |
| `LENGTH` | 100 | mm extruded while counting |
| `SPEED` | 3 | mm/s |
| `TEMP` | 245 | nozzle temperature |
| `MANUAL` | 0 | 1 forces the manual wheel step |
| `MARK` | `LENGTH` + 20 | mark distance for the manual step |

The defaults come from `rotation_calibration_length`,
`rotation_calibration_speed` and `rotation_calibration_temp` in
`[creator5_toolchanger]`. `rotation_calibration_timeout` (30 s) limits the
manual measuring step below.

**Wheel scale (first run).** The wheel's mm per pulse is not known from
stock. While `wheel_mm_per_pulse` is unset, or with `MANUAL=1`, the
calibration stops after priming and asks you to mark the filament `MARK` mm
above where it enters the tool. Press **Extrude**, then measure from the
inlet to the mark and run
`C5_EXTRUDER_ROTATION_CALIBRATE TOOL=n REMAINING=<mm>`. The real length
moved (`MARK` − `REMAINING`) gives `wheel_mm_per_pulse` and a rotation
distance, which is applied to all four tools since they share one motor.
Both are staged for `SAVE_CONFIG`. After that, run the calibration on any
single tool to fine-tune it from its wheel, with no marking. If `REMAINING` is
not sent within 30 seconds of the extrusion finishing, the calibration
errors out and turns that tool's heater off. Later runs on any tool are
automatic. This assumes all four wheels are the same size.

The run stops with an error if the wheel sees fewer than 10 pulses, or if
the measured length is outside 70–130 % of the requested length (slipping,
a wrong mark, or a wrong `wheel_mm_per_pulse`). Each logical extruder keeps
its own `rotation_distance`, so tools can differ.

## Toolchange counter

Every completed pickup adds one to `toolchanges.txt` in the config directory
(next to `printer.cfg`), with a total and a count per head:

```text
Total: 3
T0: 1
T1: 0
T2: 2
T3: 0
```

Selecting a head that is already attached doesn't count. Set
`toolchange_count_path` in `[creator5_toolchanger]` to keep it elsewhere.
Edit or delete the file to reset it; it's re-read when Klipper restarts.

## Nozzle hours

While a print runs, each minute is added to the head that's printing. The
totals are kept in seconds as `nozzle_seconds_t0` to `nozzle_seconds_t3` in
`c5_misc_variables.cfg`, written every 10 minutes of printing and when the
print ends, pauses or is cancelled.

- `NOZZLE_HOURS` shows the hours per head, e.g. `T0: 12.3 h`.
- `RESET_NOZZLE_HOURS T=<0-3>` zeroes one head after its nozzle is swapped.

## Maintenance reminder

After 100 print hours a dialog lists what to clean and lubricate, in Fluidd,
Mainsail and on the screen. It comes up within a minute after a print ends.

- **Done** starts the count again. **Later** asks again after 10 more print hours,
  or after the next print if Klipper was restarted.
- `C5_MAINTENANCE` shows the dialog and the hours at any time.
- `variable_every` in `[gcode_macro C5_MAINTENANCE]` (`printer.misc.cfg`) is the
  number of print hours; `0` turns the reminder off.

The count covers all heads and is kept as `c5_maintenance_seconds` in
`c5_misc_variables.cfg`.

## Printing and AFC

Virtual-SD jobs started through Moonraker/Mainsail or `SDCARD_PRINT_FILE`
now invoke `C5_PRINT_START` automatically before the first file command.
The start hook reads the first 64 KiB for the first nonzero `M104`/`M109`
hotend and `M140`/`M190` bed temperatures and the first T0–T3 selection.
It defaults to T0 and an unheated bed when those are absent, but refuses to
print without a hotend temperature. The updated shared Kalico hook also
passes `MATERIAL0=`–`MATERIAL3=` from Orca's semicolon-separated
`; filament_type = ...` list in the startup prefix or last 64 KiB (trailer
takes precedence), with no Orca edits. Updated config macros apply these
properties to all four hotends without selecting, heating or purging extra
tools. Missing or invalid slots use configured MPC defaults, not settings
from a previous print. This reads metadata, not loaded filament. MPC must
be enabled and calibrated; see [MPC hotend control](CREATOR5_MPC.md).
It also passes `USED_TOOLS=` (slots with filament used in Orca's
`; filament used [mm]`) and `IDLE0=`–`IDLE3=` (nonzero `; idle_temperature`
slots). Before the first tool waits for its print temperature, every other
tool in `TOOLS` or `USED_TOOLS` is set to its `IDLEn`, or 100 °C without one.
At most two of them heat up at once, since more would draw too much power: with
three idle tools, the first two heat and reach their idle temperature before the
third starts.
A file with `C5_PRINT_START` in its header bypasses generated start and
material commands completely; that explicit command owns `MATERIAL=` /
`MATERIAL0=`–`MATERIAL3=`. It still runs without duplication.
Use plain `.gcode`, not `.gcode.3mf`; direct streamed G-code does not use
virtual SD and is outside this hook.

The slicer can issue AFC's T0–T3 mappings, or call
`C5_PRINT_START TOOL=0 BED=60 HOTEND=220`. `C5_PRINT_START` first checks the
physical sensors through `C5_HOME_FOR_PRINT`. If a head is attached, it first
homes XY and docks that head, then verifies all heads are parked before Z
homing. A recovery failure blocks Z homing. Keep the build plate installed
throughout normal print preparation. After homing, `C5_CHECK_BUILD_PLATE`
confirms the plate is installed using the same stock-pin comparison offset
calibration uses to confirm it is removed: the pin heights at
`plate_check_x`/`plate_check_y` and the factory cylinder must differ by less
than `plate_check_min_delta`. It travels between the probe points at
`plate_check_travel_speed` (default 100 mm/s). A missing plate stops the print before anything
heats. Pass `BUILDPLATE_CHECK=0` to skip it for one job. With all heads parked, it homes normally,
selects the requested `TOOL`, every listed `TOOLS` and every `USED_TOOLS`
tool through `AFC_SELECT_TOOL` in turn, heats each one,
optionally runs the `C5_FLOW_STROKES` bucket flow check, then runs
`C5_TOOL_PURGE` at the configured bucket at X276.5/Y260, leaves the bucket
with `C5_LEAVE_PURGE_BUCKET` and docks hot, as a tool change does, with its
heater set to the 100 °C preheat (or its print temperature if that is lower).
There is no wiper cooldown at print start. Only prepared tools need filament and fitted nozzles: a used
tool with no filament at its tool-start switch cancels the print before
anything heats. A used tool fed by an ACE lane is checked against AFC as well,
and can be loaded instead of cancelling; see "ACE lane loaded at print start".
To
prepare multiple tools at startup, pass an explicit list such as
`C5_PRINT_START TOOL=3 TOOLS=1,3 BED=60 HOTEND=220`; the selected `TOOL`
must be in `TOOLS`. By default each listed tool uses `HOTEND`; pass
`HOTEND0` through `HOTEND3` when their materials need different temperatures.
Automatic virtual-SD startup prepares every tool the file uses: the initial
tool from `TOOL`, the others from `USED_TOOLS`, each at its own first-layer
temperature (`HOTEND0=`–`HOTEND3=`). Its MPC material setup covers all four
tools independently. Both
bucket-bound moves approach
through X250/Y250; `C5_LEAVE_PURGE_BUCKET` leaves through that waypoint. The purge command checks that a
tool is physically attached and its hotend permits extrusion, then activates
that hotend's logical extruder before feeding. There is one shared physical
extrusion motor; the four logical selections provide the hotend contexts.

Failed reference or nozzle calibration restores the previous measurements
and runtime G-code offsets. Partial Z results are not kept if XY probing fails.

**chamber_filter** (Creator 5 Pro, default off, `chamber_filter_default`) runs
the chamber loop fan, with the exhaust and cool fans off, while a heated-chamber
print starts, holds it at 100% for high-temp filament (ABS, ASA, PC, nylon and
so on), and keeps it on for 10 minutes after such a print or a heated-chamber
print. Toggle it with `C5_MISC_CHAMBER_FILTER_ON` / `C5_MISC_CHAMBER_FILTER_OFF`.

Fluidd's Fans & Outputs panel shows the virtual output pins **flow_calibration**,
**purge**, **purge_line**, **bed_leveling**, **bed_soak**, **clog_detection**,
**lower_bed_on_end**, **dock_on_cancel**, **gentle_toolchange**, **park_carriage_on_end**, **purge_wipe** (see Purge wipe),
**quiet_mode**,
**startup_tune**, and
**print_start_tune** controls as on/off switches (plus **chamber_heat_fan_full** on the Pro,
which keeps the chamber heater fan at 90% (`fan_speed`) instead of slowing it near the chamber target). They do not drive physical
MCU pins. Flow and purge start on by default
(`flow_calibration_default` and `purge_default` in `printer.creator5.cfg`)
and control the next print. Turning purge off skips preparation
purges; if flow calibration is also off, the used-tool preparation loop is
skipped entirely, except for a tool with new filament that wasn't loaded
(see "New filament at print start"). The purge line in front of the print has its own switch,
**purge_line** (default on, `purge_line_default`), toggled with
`C5_MISC_PURGE_LINE_ON`/`C5_MISC_PURGE_LINE_OFF` or per job with
`C5_PRINT_START ... PURGE_LINE=0`. **purge_line_all_tools** (default off,
`C5_MISC_PURGE_LINE_ALL_TOOLS_ON`/`_OFF`, or `PURGE_LINE_ALL_TOOLS=1` per job)
gives every tool in `TOOLS` and `USED_TOOLS` its own purge line after the mesh,
each `purge_tool_spacing` (`KAMP_Settings.cfg`) further out, at its `HOTENDn`.
It works on its own: `PURGE_LINE_ALL_TOOLS=1` draws every used tool's line even
with `PURGE_LINE=0`. The print tool's line is drawn once, last; the other tools'
lines are drawn once each before it, so enabling both switches does not repeat
the print tool's line.
The automatic virtual-SD start passes `HOTENDn` for the other used tools from
Orca's `; nozzle_temperature_initial_layer`. Flow calibration remains independent and still extrudes its
measurement strokes when enabled. Explicit manual `C5_TOOL_PURGE` and
`C5_PURGE_LINE` commands are unaffected. The previous
`C5_MISC_FLOW_ON`/`C5_MISC_FLOW_OFF` commands remain available for scripts,
but no longer clutter the macro buttons. `printer.misc.cfg` still provides
`C5_MISC_BED_LEVEL_ON`/`C5_MISC_BED_LEVEL_OFF`, and `C5_MISC` reports both
states. Fans & Outputs also shows **lower_bed_on_end**, which defaults off. Toggle it
with `SET_PIN PIN=lower_bed_on_end VALUE=1` (or `VALUE=0`).
Its startup default and travel speed are `lower_bed_on_end_default` and `lower_bed_speed` in `printer.creator5.cfg`. **dock_on_cancel** (default on,
`C5_MISC_DOCK_ON_CANCEL_ON`/`_OFF`) controls docking when cancelling an active
print. Off makes `CANCEL_PRINT` call `C5_PRINT_STOP DOCK=0`, which leaves the
attached tool on the head and skips carriage parking; heaters and fans still
turn off, and a normal print end uses the default `DOCK=1` so it still docks.
**gentle_toolchange** (default off,
`C5_MISC_GENTLE_TOOLCHANGE_ON`/`_OFF`) makes tool changes softer, about 4
seconds instead of 3. It caps the speeds between and into the docks and the
acceleration at `gentle_toolchange_speed`, `gentle_toolchange_contact_speed` and
`gentle_toolchange_accel`, needs no restart, and can be switched during a print:
the next change uses it. The print speed (`M220`, the speed slider) applies to
these changes and to the way back to the print, but never makes them faster than
a normal change. Normal changes ignore it.
**park_carriage_on_end** (default off,
`C5_MISC_PARK_CARRIAGE_ON_END_ON`/`_OFF`) runs `C5_PARK_CARRIAGE` after the print-end dock: the
empty carriage moves inboard of the docks, then to `park_x`/`park_y` (back left,
X5 Y250 by default). It is skipped unless X, Y and Z are homed, and never runs
when docking fails. These Misc choices, bed leveling,
and the startup and print-start tune switches are saved across Klippy restarts
in `/usr/data/opencreator/klipper/config/c5_misc_variables.cfg`. Bed leveling defaults on until
changed. The slicer can
override flow calibration, purge, and bed leveling per job using
`C5_PRINT_START ... FLOW_CALIBRATION=1 PURGE=1 BED_LEVELING=1` (or `=0`). Print start
homes XY, docks an attached head, then homes Z. It picks up and primes
the tool IDs in `TOOLS` (or just `TOOL` when `TOOLS` is omitted) and in
`USED_TOOLS`, optionally checking each selected tool's flow over the bucket,
and docks each straight after its purge. It then probes a fresh bed mesh if leveling is
enabled (otherwise loads a saved `default` mesh if present), probes the bed
center, picks the head back up, prints a purge line (when **purge_line** or
**purge_line_all_tools** is on), and enters the file.

On a Creator 5 Pro (a printer with `[heater_generic chamber_heater]`), the
chamber heater is switched on together with the bed when `C5_PRINT_START` gets
`CHAMBER=` (capped at the heater's `max_temp`). It does not wait for the
chamber. The automatic virtual-SD start passes `CHAMBER=` from the first
`M141`/`M191 S` above zero in the file's start, otherwise from Orca's
`; chamber_temperature` for the used slots that have
`; activate_chamber_temp_control` on.
Print start docks each nozzle hot and lets it cool in the dock: after the
bucket purge to the 100 °C preheat, after an extra tool's purge line to its
`IDLEn` (or 100 °C). The requested print nozzle is reheated before the final
purge line. Filament loading and extruder rotation calibration still cool at
the wiper (`C5_COOL_FOR_DOCK`).
The final heat-up waits parked at X265 Y20 Z2.5 (`_OC_PRINT_PARK`, variables
`x`, `y`, `z` and `pullback_x`). That spot can only be reached through X256:
the head pulls back to X256, then moves to Y20, then to X265. When the print
starts, `_OC_PRINT_UNPARK` raises it 1 mm and moves it out to X256 before the
file's first move.
Before either low-Z purge, `C5_AUTO_NOZZLE_Z` applies the measured
tool-to-station nozzle clearance and `C5_VERIFY_NOZZLE_Z` rejects a missing
or reset offset. The stock firmware uses `SET_GCODE_OFFSET ... MOVE=1`; the
Creator 5 port now does the same. The stock example `extruder.json` yields
about 2.86 mm for T0 before print compensation, but actual printer calibration
values are authoritative. As in factory `BuildPage::startPrint`, the offset
also includes `(hotend - 120) * tempOffset` from `test.json`, -0.08 mm for a
bed target of at least 100 C, -0.06 mm for a first layer below 0.11 mm, and
the selected tool's saved touchscreen adjustment. Orca's
`; first_layer_height = ...` header is passed through automatically when
present; otherwise the print macro uses 0.2 mm. This is a saved-calibration
calculation, not a fresh nozzle-to-bed contact probe.
The center `PROBE` reading establishes/checks the bed reference. On the final
pickup, `C5_AUTO_NOZZLE_Z` applies the factory print-start relationship:
selected tool `tN_offset_z` minus `z_station_pos` from the measured
`extruder.json`, plus the touchscreen-saved `z_offset_t1`–`z_offset_t4` from
`zoffset.json`. It refuses missing calibration files, the wrong attached tool,
or a result outside 0.5–5 mm. This is the automatic nozzle Z correction;
the probe reading alone is not treated as nozzle contact.
A live touchscreen `SET_GCODE_OFFSET` adjustment that is not saved to that JSON
is not persistent across docking or restarting. After the touchscreen applies
its live `SET_GCODE_OFFSET Z=...` value, it should send
`C5_SAVE_TOUCHSCREEN_Z_OFFSET` while that tool is still physically attached.
This command subtracts the currently applied automatic nozzle Z baseline
(or the tool's levelboard-relative Z before automatic correction), writes its
`z_offset_t1`–`z_offset_t4` adjustment to the stock JSON, and keeps a dated
backup. It does not move the nozzle. The probe-to-nozzle reference
must still be validated on hardware before relying on an unattended first layer.

The flow switch runs alternating-speed XY+E strokes over the bucket, centered
on X276.5/Y260 at Z8. The configured 5 mm sweep stays within X274–279,
inside the usable X280 boundary and farther from the chute's inboard wiper.
The touchscreen's full 1.13573/2.27146 mm extrusion pulses are retained;
travel speed and acceleration are scaled to 4.5/22.875 mm/s and 625 mm/s²
so the eboard sees approximately the stock motor-current pulse lengths. The
previous version also scaled extrusion down by eight, making the classifier's
stock waveform threshold unlikely to be met. The host waits 50 ms after
stopping acquisition for the eboard's verdict task. It applies the mean of three
valid eboard-selected pressure-advance candidates. If fewer than three valid
readings arrive, it restores the prior value. This does **not** change the
slicer's filament-flow ratio. Verify the entire X274–279/Y260 path is over the
bucket before enabling this on the physical printer. This timing-equivalent
bucket path still needs a hardware check; it is not the touchscreen's long
straight-line XY path.

The eboard check needs the extruder drivers in StealthChop
(`stealthchop_threshold: 999999` on each `[tmc2209 extruder*]`). The
shipped config runs them in SpreadCycle (`stealthchop_threshold: 0`), where
`SG_RESULT` stays near zero and no candidate ever passes, so the check can
only be tried after switching all four sections to StealthChop.

`PAUSE` and `RESUME` (`mainsail.cfg`) never raise the bed above the paused
height. Before any travel, `PAUSE` lowers the bed `variable_z_clearance` (2 mm)
below the paused height, counting AFC's 0.4 mm `z_hop` that runs first. The
bed stays there until `RESUME` goes back to the print, and AFC's last 0.4 mm
brings it to the paused height.
`PAUSE` saves the attached tool, the four nozzle targets and the part fan
speed. It retracts 2 mm, cools the nozzles to 40 C, turns the part fan off, and
parks at the purge spot through X/Y `prep_approach`, at notower's
`travel_speed` and `travel_accel` (`_OC_NOTOWER`, 300 mm/s and 20000 mm/s² by
default). It pauses in place
instead when no tool is attached, the tool sensors disagree, the toolchanger is
busy, or the head is beside the docks. `PAUSE REASON=runout` (AFC runout) leaves
the move and the heaters to `C5_FILAMENT_RUNOUT`. `PAUSE REASON=motion` (motion
guard) cools but doesn't park.
`RESUME` refuses if Z lost its position or a different tool is attached. After a
motion pause, or if X/Y were lost, it homes X and Y with `G28 X Y`. That lowers
the bed to Z10 first when it is higher, and the move back to the print raises it
to the paused height again. It reheats at the purge spot and purges 20 mm
(`variable_purge_length`, or `PURGE_LENGTH=`) at the height it is at. It then runs
the part fan at full for 3 s (skipped when that purge wiped on the pad, see Purge
wipe), leaves the bucket `purge_exit_x` (5 mm) along X
(`C5_LEAVE_PURGE_BUCKET`, clear of the docked T3/T4), goes to X/Y
`prep_approach` at `clear_travel_speed`, primes the purge's 5 mm retract, and restores the fan
and the idle timeout. Last, it moves back to the print at `clear_travel_speed`
(or `VELOCITY=`).
Print by object (Orca's `print_sequence = by object`, read from every print
file): finished objects can be taller than the one being printed. `PAUSE`
lowers the bed so the nozzle is `variable_z_clearance` (2 mm) above the highest
Z the file has printed so far instead, if that is lower, then travels. `RESUME` crosses back to
the paused X/Y at that height, and only then brings the bed up to the paused
height. A by-layer print, or a file started part way through, keeps the normal
behavior.
While a print is paused, `C5_TOOL_PURGE` and `C5_MOVE_TO_PURGE_BUCKET` skip
their Z lift and `purge_z`. `C5_MOVE_TO_PURGE_BUCKET SPEED= ACCEL=` (mm/s,
mm/s²) makes the whole trip faster, the short hop into the purge spot
included; without them it stays at 100 mm/s, then 50 mm/s for the hop.
`C5_TOOL_PURGE` and `C5_MOVE_TO_PURGE_BUCKET` don't move X/Y when the head is
already at the purge spot (a parked pause, or heating there before a purge). At the
cooldown wiper (X266.5/Y13.8), the nozzle descends to Z2, the eboard
`fanM106` toolhead fan runs during cooldown, and the nozzle rises to Z10
before docking. Verify wiper XY and Z clearances on the physical machine.
Toolchange travel uses the configured 600 mm/s and 30000 mm/s² limits.
Toolchanger UI status polls reuse sensor results for up to one second, but every pickup,
dock, and interlock check still samples the physical sensors directly.
On pickup, the first 20 mm of pullback remains at the configured 80 mm/s latch
clearance speed; the remaining pullback and exit toward X250 use the 600 mm/s
clear-travel speed. The tool is activated only after final sensor verification.
After a successful selection, acceleration is set to 30000 mm/s² for the move
toward the print; a failed pickup restores the prior acceleration.
The `chamber_led` starts at 100% white using `initial_WHITE: 1.0`.

Virtual SD runs `C5_PRINT_STOP` automatically at successful end-of-file when
`auto_creator5_start` is enabled. A file that already calls it is not run
twice. Pauses, cancellations, and command errors do not take the normal EOF
path; a failed stop macro marks the print as errored. Direct streamed G-code
still needs to call the macro itself. `C5_PRINT_STOP` stops heating, turns off the
part fan and chamber fans (`M107`, `M107 P2`, `M107 P3`), and raises Z by up to
10 mm of available travel. When XYZ are homed, it checks the selected physical
extruder's AFC `on_shuttle` status, which samples fresh mount sensors rather
than cached Creator 5 UI status or AFC's loaded filament lane. A matched
attached head uses `AFC_UNSELECT_TOOL` to preserve AFC bookkeeping. Otherwise
it calls the safety coordinator's `C5_TOOL_DOCK` directly: an empty shuttle is
a no-op, while a head mismatched with the selected extruder is docked using
the physical sensors. Invalid mount sensors stop docking at command execution,
after heater and fan shutdown, without allowing subsequent bed lowering or
motor disabling. An empty shuttle never invokes the legacy `UNSELECT_TOOL`
fallback. After successful docking/no-op, the macro optionally lowers the bed
to the physical Z maximum before disabling motors. The optional move only runs
when Z is homed and uses machine coordinates, independent of nozzle Z offsets.
AFC's `custom_tool_swap` and `custom_unselect` entries route
physical changes into the Klippy safety coordinator. `custom_tool_swap` goes
through `_OC_TOOL_SWAP`, which adds the notower bucket purge, see
[CREATOR5_NOTOWER.md](CREATOR5_NOTOWER.md). AFC's
`enable_standalone_purge` is on for each tool, but AFC purges nothing itself
(`poop` is off). It only marks new filament: when filament is pushed into a
tool without a load, AFC sets that lane's `need_purge`, and print start
purges it (see "New filament at print start" below). The stock
filament presence pins belong to AFC; the filament motion encoders remain
in `printer.filament.cfg`.

**New filament at print start.** Filament put into a tool by hand, without a
load (the Load button, `TOOL_LOAD`, `CHANGE_TOOL`, `C5_LOAD_FILAMENT` or the
Load menu), hasn't been pushed through the nozzle. AFC sees it go in at the
tool-start switch and marks the lane (`need_purge`, kept in `AFC.var` across
restarts). The mark is only set while AFC is ready and that tool isn't
printing, so a restart with filament already in doesn't mark anything.
`creator5_toolchanger` reports the marks as `need_purge` (one per tool) in
its status. At print start, each used tool that is marked goes to the bucket
even when flow calibration and purge are both off, and purges the length a
load purges: `variable_auto_load_filament` of `C5_LOAD_FILAMENT` in
`printer.filament.cfg` (80 mm). With purge on, a marked tool purges that
length instead of `purge_length`. The console shows a line such as
`T1: new filament, purging 80 mm`. After the purge, `C5_CLEAR_NEED_PURGE
T=<0-3>` clears the mark. A finished load clears it too (the load's Yes
confirm, a feed while paused, the runout Load, and the ACE load's own purge in
`_ACE_PURGE`), so a tool loaded through AFC gets no extra purge. Changing the
material or colour in AFC without new filament isn't detected.
A marked tool whose filament came from an ACE lane purges the common
`purge_length` (50 mm) instead of the 80 mm hand-load length, the same length
`_ACE_PURGE` uses after an ACE load; the console line reads
`T1: new ACE filament (lane2), purging`.

**ACE lane loaded at print start.** The tool-start switch alone cannot tell a
loaded head from one the ACE has only fed a spool up to, so a print on such a
head used to extrude nothing. For every used tool fed by an ACE lane,
`C5_PRINT_START` now asks AFC whether the head is loaded
(`AFC_extruder extruderN.lane_loaded`) as well as reading the switch, and
decides before anything heats:

| The head | What happens |
|---|---|
| Loaded, switch on | nothing to do, as before |
| Loaded, switch empty | cancels: `AFC says lane2 is loaded in T1, but T1's filament switch is empty…` |
| Not loaded, switch on, no spool in its ACE slots | prints: the filament was fed in by hand |
| Not loaded, one ready ACE lane | that lane is loaded at the bucket, then purged once |
| Not loaded, more than one ACE lane maps to it | cancels and names the lanes; it never guesses |
| Not loaded, switch and slot both empty | cancels with the usual `no filament detected in selected T1…` |
| Not loaded, the ACE is not connected or AFC is in an error | cancels: `the ACE isn't ready, so T1 can't be loaded…` |
| Not loaded, `AFC_AUTOLOAD` off | cancels: `T1 has no filament loaded (lane2 is ready…)` |

A slot counts as holding a spool only when its lane's `prep` flag is set. The
RFID fields (`sku`, `material`, `uid`) are ignored, because a ghost tag fills
them in for an empty slot. A tool with no ACE lane — fed straight into its
toolhead, or on a printer without AFC — keeps the switch-only check and the
80 mm hand-load purge.

If you feed a head by hand while its ACE slot also holds a spool, print start
takes your filament for that spool and tries to load the lane, so take the
spool out of the slot first.

The loads happen inside the existing preparation loop in
`_OC_PRINT_START_REST`, which `C5_PRINT_START` passes an
`AUTOLOAD="1:lane2,3:lane4"` list. Each head in turn is selected, moved to the
bucket, heated to its print temperature, then `_AFC_TOOL_LOAD` feeds its lane in
with the head already hot on the carriage, and it is purged once at
`purge_length` before it docks. Heads are loaded strictly one at a time, so the
loads never switch on a third hotend alongside the two that preheat during
homing. Because the head is already over the bucket when the load runs, any
filament the load pushes out of the nozzle falls into the bucket, never on the
bed. During a print, AFC's own ACE drivers set the hotend to the sliced file's
temperature for that tool (other layers, not the first layer), so the purge
runs at that temperature. A cancel asked for during print start is checked by
`_OC_START_CHECK` before each load, as before; a load that has started
finishes first.

AFC answers a failed load with `PAUSE`, not with an error, so the load is
followed by `_OC_AUTOLOAD_CHECK T=<0-3> LANE=<lane>`. That is a separate macro
so it is rendered after the load has run. If AFC is paused, in an error state,
or the lane is still not `tool_loaded`, it raises, and virtual SD's
`on_error_gcode` cancels the print: the pause is cleared, the heaters go off
and the head docks.

**`AFC_AUTOLOAD`** switches the whole thing off. It is a macro, not an output
pin, so a plugin can call it:

| Command | Does |
|---|---|
| `AFC_AUTOLOAD` | reports `ACE auto-load at print start: ON` or `OFF` |
| `AFC_AUTOLOAD ENABLE=0` | off: an empty ACE-fed head cancels the print instead |
| `AFC_AUTOLOAD ENABLE=1` | on again |

It is on until switched off, and the setting survives a restart: it is saved as
`c5_afc_autoload` in the `save_variables` file
`/usr/data/opencreator/klipper/config/c5_misc_variables.cfg`, and print start
reads it from there, so there is only one copy of the state. `C5_MISC` reports
it along with the print switches when an ACE is configured.

The Creator 5 AFC profile disables the unused TD-1 reader check,
virtual-lane filament-weight timer, feeder quiet-mode switch, and AFC macro
button injection. T0-T3 mapping, physical filament sensors, runout handling,
and AFC tool selection remain enabled. These opt-outs are confined to the
Creator 5 config; other AFC installations retain their defaults.
The Klipper fork also omits AFC's buffer, button, hub, tip-forming, poop, and
HTLF hardware modules. They are not loaded by this standalone profile. Restore
the modules before configuring feeder hardware that needs them.

## Purge wipe

The **purge_wipe** switch (default off, `C5_MISC_PURGE_WIPE_ON`/`_OFF`,
`purge_wipe_default` in `printer.creator5.cfg`) wipes the nozzle on a pad beside
the purge spot after every `C5_TOOL_PURGE`: print start, filament load, runout
continue and resume. Notower purges skip it unless `variable_wipe` in
`[gcode_macro _OC_NOTOWER]` is 1 (`C5_PURGE_WIPE_NOW`). It needs a wiper pad fixed to the frame next to the purge
spot, such as the Creator 5 wiper mod at X265
([OC Purge Bin with Wiper](https://makerworld.com/en/models/3706096-oc-purge-bin-with-wiper-for-creator5)
on MakerWorld). Stock printers have none, so leave it off without one.

**The whole pad and its mount must sit outside the bed's footprint (right of
X262.5).** When printing, the bed comes up to nozzle height and hits anything
mounted over it. The firmware only knows the two pad corners; it can't see the
mount.

After the purge and its 5 mm retract, the part fan runs at full for 2 s
(`FAN_TIME`) so the
purged strand hardens and the pad can knock it off. Then the nozzle strokes over
the pad, and the fan goes back to its speed. The wipe moves only X and Y: the
pad is on the frame, so the bed height doesn't matter. Its only Z move: if the
nozzle is less than 2 mm above the bed, the bed is lowered to Z2 first. It never
raises the bed.

The strokes cover the whole pad. Each one runs the full length of the long side
(along X on a square pad), and each sits a little further across the short side,
from one edge to the other. They start at the corner farther from the purge
spot. The stroke count is always odd, so they end at the corner nearest it. Then
the head goes back to the purge spot and leaves as it does after any purge.
`C5_COOL_FOR_DOCK` is unchanged: it still uses the front wiper, which is on the
bed and never used mid-print.

**Circle wipe.** `SHAPE=CIRCLE` wipes in loops of a circle instead of strokes.
The circle's centre walks along the pad's long side, from the end farther from
the purge spot to the nearer one, over `LOOPS` loops (1 to 200, 30 by
default). Its `DIAMETER` (0.5 to 13 mm, 3 by default) is capped to the pad's
short side, so asking for more than the pad is wide gives a circle exactly as
wide as the pad. Each circle is drawn as 48 straight moves. `C5_PURGE_WIPE_TRACE`
shows three loops of it. `SHAPE=STROKES` (or `STRAIGHT`) goes back to strokes.

**Wipe acceleration.** `ACCEL=` (mm/s²) sets the acceleration of the wipe
moves, for either shape. A fast wipe with many strokes jolts the head at every
stroke end; a lower acceleration softens that without slowing the strokes
much. Measured on one Creator 5 Pro with 25 strokes on the X265 pad: 8000 mm/s²
at 12000 mm/min ran smoother than 30000 mm/s² at 8000 mm/min, and was quicker
(2.12 s against 2.36 s). The printer's acceleration is put back after the wipe,
so a wipe mid-print never leaves the print at the wipe's. `ACCEL=0`, or leaving
it unset, keeps the printer's own.

The pad ships set for that wiper mod, as measured on our printer: X265.5 Y246 to
X267 Y258, 25 strokes at 4500 mm/min, along Y from Y246 to Y258, stepping
from X265.5 to X267.
Coordinates are G-code X/Y, like `purge_x`/`purge_y`: the firmware adds each
tool's offset.

- `C5_PURGE_WIPE` shows the pad, the stroke count and speed, where a pad may
  sit, and why it can't wipe if the pad fails the check below.
- `C5_PURGE_WIPE X1= Y1= X2= Y2=` sets a different pad by two opposite corners,
  in any order. `PASSES=` (1 to 25; an even number goes up by one) and `SPEED=`
  (mm/min, 300 to 12000) change the strokes. The values are saved with
  `SAVE_VARIABLE` in `c5_misc_variables.cfg` and read when Klippy starts.
- `C5_PURGE_WIPE_TRACE` runs the whole trip slowly (600 mm/min) with no purge
  and no fan, to watch where the strokes go. The nozzle may be cold. It needs a
  tool attached and is refused during a print. It lowers the bed to `safe_z`
  only if the bed is closer, goes to the purge spot, wipes, goes back to the
  purge spot, then 5 mm out along X and on to X/Y `prep_approach`. Run it after mounting or moving
  a pad.

The pad check runs when a pad is saved, when the switch turns on, and before
every wipe. It refuses:
- a pad under 2 mm on its long side or under 1 mm on its short side;
- X outside 263 to 276: further left the head is over the bed, further right it
  hits the back wall;
- Y under 251, where the head hits the docked T3. The exception is Y246 or more
  within X264 to 267, the wiper mod's strip. We checked it on our printer by
  hand: X264, X265 and X266 from Y246 to Y257, and X267 from Y246 to Y258.5. A
  pad there is reached straight down its X from Y251 and left the same way,
  never across in front of T3;
- a pad that any tool's Y offset would push past Y260, the end of the Y axis.
  The shipped pad ends at Y258, so a tool more than 2 mm further back than
  T0 is refused; set Y2 lower then;
- a pad less than 3 mm from the purge spot, where it would catch the purge
  strand;
- any point of the trip, from the purge spot over the strokes, back to the
  purge spot, 5 mm out along X (`purge_exit_x`) and on to X/Y `prep_approach`, outside the axis limits for any
  tool.

The X/Y window was measured on a Creator 5 by jogging, 0.5 mm in from where the
head touches something. `purge_wipe_min_x`, `purge_wipe_max_x` and
`purge_wipe_min_y` in `[creator5_toolchanger]` can narrow it but not widen it.
A refused pad is not saved, and the switch won't turn on with a failing pad. If
a saved pad fails later, for example after the tool offsets change, the purge
still runs and the wipe is skipped with "Not wiping:" and the reason.

`RESUME` skips its 3 s fan blast when the purge just wiped, because the wipe ran
the fan itself. A wipe skipped by the check still gets the fan. Status fields:
`purge_wipe_x1`, `purge_wipe_y1`, `purge_wipe_x2`, `purge_wipe_y2`,
`purge_wipe_passes`, `purge_wipe_speed`, `purge_wipe_shape`,
`purge_wipe_circle_diameter`, `purge_wipe_circle_loops`, `purge_wipe_accel` (0
when unset), `purge_wipe_fan_seconds`, `purge_wipe_min_x`, `purge_wipe_max_x`, `purge_wipe_min_y`, and
`purge_wiped` (true when the last `C5_TOOL_PURGE` wiped).

### Set up and test your pad

With the X265 wiper mod, fit it as its MakerWorld page shows, with the bin
flush on its clip. The pad is already set: start at step 4.

1. Mount the pad on the frame beside the purge spot. The pad and its mount must
   sit fully right of X262.5.
2. Find two opposite corners of the pad's wiping surface. Home, attach T0
   (tool offsets are relative to T0, so its X/Y is the G-code X/Y), and jog the
   cold nozzle in small steps over one corner. Note the X and Y that Fluidd
   shows, then do the same for the opposite corner. Stay at Y251 or more unless
   the head is within X264 to 267: under Y251 it hits the docked T3.
3. Save the pad: `C5_PURGE_WIPE X1=<x> Y1=<y> X2=<x> Y2=<y>`. If the pad check
   refuses it, the reply says why, and `C5_PURGE_WIPE` shows where a pad may sit.
4. Cold check: with a tool attached, run `C5_PURGE_WIPE_TRACE` and watch it.
   The strokes should stay on the pad, and the head should end at X/Y
   `prep_approach` (X250 Y250). Keep a hand on the emergency stop the first time.
5. Turn the wipe on: `C5_MISC_PURGE_WIPE_ON`.
6. Hot check: `C5_AUTO_NOZZLE_Z T=0 HOTEND=220` heats T0 and sets its nozzle
   Z, then `C5_TOOL_PURGE LENGTH=20` purges 20 mm. You should see the purge,
   2 s of full fan, the strokes on the pad, the head back at the purge spot,
   then the fan back to its speed.
   `C5_LEAVE_PURGE_BUCKET` takes the head 5 mm out along X, out of the bucket
   corner.
7. If the strokes miss the pad or don't clean the nozzle, change the corners,
   `PASSES=` or `SPEED=` with `C5_PURGE_WIPE`, and repeat from step 4.

### Purge wipe commands

| Command | What it does |
|---|---|
| `C5_MISC_PURGE_WIPE_ON` | Turns the wipe on. Refused while the pad fails the pad check; the reply says why. In Fluidd's "On / Off" group. |
| `C5_MISC_PURGE_WIPE_OFF` | Turns it off. `C5_TOOL_PURGE` then works exactly as it did before the wipe existed. |
| `C5_MISC` | Lists every misc switch, including purge wipe ON or OFF. |
| `C5_PURGE_WIPE` | Shows the pad, the stroke count and speed, and where a pad may sit. If the pad fails the check, it adds "Not wiping:" and the reason. |
| `C5_PURGE_WIPE X1= Y1= X2= Y2=` | Sets and saves a new pad by two opposite corners. |
| `C5_PURGE_WIPE PASSES= SPEED=` | Sets and saves the stroke count (1 to 25, odd) and the stroke speed (mm/min, 300 to 12000). Either one alone works. |
| `C5_PURGE_WIPE SHAPE= DIAMETER= LOOPS=` | Sets and saves the shape (`STROKES` or `CIRCLE`), the circle's diameter (mm, 0.5 to 13, at most the pad's width) and its loops (1 to 200). Any one alone works. |
| `C5_PURGE_WIPE ACCEL=` | Sets and saves the wipe moves' acceleration (mm/s², up to 100000). `ACCEL=0` keeps the printer's own. |
| `C5_PURGE_WIPE FAN_TIME=` | Sets and saves how long the part fan runs at full before the wipe moves (seconds, 0 to 30, 2 by default). `purge_wipe_fan_seconds` in `[creator5_toolchanger]` sets the default. |
| `C5_PURGE_WIPE_NOW` | Wipes now, from the purge spot, as after `C5_TOOL_PURGE`. For macros that purge on their own, such as notower. Does nothing with the switch off; away from the purge spot or with a failing pad it says "Not wiping:" and why. |
| `C5_PURGE_WIPE_TRACE` | Runs the whole wipe trip slowly, with no purge and no fan. The nozzle may be cold. Needs a tool attached; refused during a print. |
| `C5_AUTO_NOZZLE_Z T=<tool> HOTEND=<°C>` | Heats a tool and sets its nozzle Z: the setup for a test purge. |
| `C5_TOOL_PURGE LENGTH=<mm>` | Purges at the purge spot. With the wipe on, then the fan, the strokes, and back to the purge spot. |
| `C5_LEAVE_PURGE_BUCKET` | Takes the head `purge_exit_x` (5 mm) along X, out of the bucket corner. Does nothing elsewhere. |

### Debugging the wipe

- **The wipe didn't run.** `C5_MISC` shows whether it is on. If it is, look in
  the console for "Not wiping:" right after the purge; `C5_PURGE_WIPE` prints
  the same reason. The usual cause is a pad that no longer passes the check, for
  example after the tool offsets changed.
- **Not sure where the strokes go.** Run `C5_PURGE_WIPE_TRACE` with the nozzle
  cold and watch. It follows the same path as the real wipe, only slower.
- **Check one spot by hand.** Send `G90` first, so the numbers are positions
  and not distances: in relative mode, `G1 X250` adds 250 to where the head is
  and fails with "Move out of range". Then go there slowly, for example
  `G1 X265.5 Y251 F600`, and do the last few mm at `F60` (1 mm/s). `M400` then
  `M114` shows where the head is. Stay at Y251 or more unless the head is within
  X264 to 267.
- **Rule the wipe out.** `C5_MISC_PURGE_WIPE_OFF` puts the purge back exactly as
  it was. If the problem stays, it isn't the wipe.
- **After a pause and resume.** The status field `purge_wiped` is true when the
  last `C5_TOOL_PURGE` wiped; `RESUME` then skips its 3 s fan blast. Macros read
  it as `printer.creator5_toolchanger.purge_wiped`.
- **Back to the shipped pad.**
  `C5_PURGE_WIPE X1=265.5 Y1=246 X2=267 Y2=258 PASSES=25 SPEED=4500`.

## Nozzle Z during a print

Print start runs `C5_PRINT_Z_PLAN`, which keeps each used tool's thermal Z
correction for that print. A tool picked up mid-print gets its calibrated offset
plus that correction, the same value `C5_AUTO_NOZZLE_Z` gives it. Selecting the
tool that is already attached keeps its current Z, including baby stepping. A
print that resumes after a Klipper restart has no plan, so later pickups use the
calibrated offset without the correction.

## Filament runout and loading

Each AFC toolhead sensor has `enable_tool_runout: True` and
`debounce_delay: 10`. If the active tool loses filament during a print and
the sensor remains clear for ten seconds, AFC pauses the print. The four
filament motion encoders remain diagnostic only; they do not issue a second
pause. AFC's toolhead-sensor runout behavior and debounce setting are
documented in the [AFC hardware config](https://www.afcproject.dev/configuration/AFC_Hardware.cfg.html).

After that pause, `C5_FILAMENT_RUNOUT` (`printer.filament.cfg`) retracts the
remaining filament (`retract_length`, default 100 mm at 10 mm/s), moves the tool
to the purge bucket and opens a Fluidd/Mainsail prompt.

- **Load:** insert new filament until it stops, then press **Load**. Tn reheats,
  purges `load_length` (default 120 mm) at `load_speed` (default 8 mm/s), and
  the print resumes where it paused. A purge during a pause keeps the print's
  Z offset and only checks it is in the safe 0.5 to 5 mm range, since a
  toolchange or a re-select clears the automatic nozzle Z baseline.
- **Switch to Tm** appears for every other tool whose sensor detects filament.
  `C5_RUNOUT_SWITCH` heats Tm to Tn's print temperature, swaps heads, maps Tn's
  slicer tool to Tm, returns to the paused position with Tm's offsets, resumes,
  and turns Tn's heater off.
- Closing the prompt leaves the print paused.
  `RESUME` or `CANCEL_PRINT` work as usual.

The lengths are variables on `[gcode_macro C5_FILAMENT_RUNOUT]`.

**Infinite spool:** give a tool a backup in AFC (the lane's runout setting in
Fluidd/Mainsail, or `SET_RUNOUT LANE=extruder RUNOUT=extruder2`). When that tool
runs out, the print doesn't pause: it stops after its current line, retracts the
same way, lifts the nozzle 5 mm and switches to the backup without asking.
`C5_FILAMENT_RUNOUT TOOL=n TO=m` runs the same switch as the prompt's **Switch to
Tm**, which resumes printing. Later `Tn` commands in the file go to Tm (`SET_MAP`),
and so do `M104`/`M109 Tn`. `C5_PRINT_STOP` resets the mapping. If the backup has
no filament, the print pauses and the prompt appears instead. If the switch fails,
the print pauses.

AFC calls all of this from the filament sensor's background callback. It first
lets the print finish its current line and saves that position. Only then does it
run `C5_FILAMENT_RUNOUT` (after `PAUSE` when there's no backup) as normal G-code,
as Klipper's own runout handling does, so nothing else runs in the middle of the
switch. `PAUSE` lifts the nozzle 5 mm before the head travels to the dock.

For standalone loading, insert filament manually until AFC reports the
toolhead sensor loaded. `C5_PREPARE_LOAD_T0` through `C5_PREPARE_LOAD_T3`
(optional `TEMP=...`, default 220 C) select and heat the requested tool;
`C5_PREPARE_FILAMENT_LOAD TOOL=0 TEMP=220` is the parameterized equivalent.
Once filament is inserted, `C5_LOAD_FILAMENT LENGTH=20` heats and loads the
physically attached tool, including when invoked from a macro button without
parameters. It requires a valid attached-tool sensor state matching the active
extruder; it never selects a tool implicitly. `TEMP=...` overrides the loading
temperature. Without `TEMP`, it reuses the attached heater's target if it is
within 150–300 C, otherwise it uses 220 C. It sets that target and waits until
the measured temperature reaches at least the target minus 2 C before feeding,
even when cold extrusion is enabled. Measured room temperature is never used
as the loading or cooldown operating temperature.

AFC's "load lane" button sends `CHANGE_TOOL LANE=extruderN` in Fluidd, and
`TOOL_LOAD LANE=extruderN` in GrumpyScreen's AFC panel. Outside a print, both
macros (in `printer.afc-standalone.cfg`) run `C5_LOAD_FILAMENT TOOL=N` instead,
so the nozzle heats, purges at the bucket, and asks whether filament came out
(see below) before it cools and docks. `CHANGE_TOOL` passes
`NEW_EXTRUDER_TEMP` as `TEMP` and `PURGE_LENGTH` as `LENGTH` when given. During a
print or pause, they're AFC's own commands (`_AFC_CHANGE_TOOL`, `_AFC_TOOL_LOAD`).
AFC's own `TOOL_LOAD` only picks the tool up, with no heating or purge.

If X or Y is not homed, the macros show a "Home required" prompt with a "Home now"
button instead of starting the load.

Specify a nozzle with `C5_LOAD_FILAMENT TOOL=2 TEMP=255 LENGTH=20`, or several
with `C5_LOAD_FILAMENT TOOLS=0,2 TEMP0=220 TEMP2=255 LENGTH=20`. With explicit
tool selection, `TEMP` sets a common temperature (default 220 C); `TEMP0`
through `TEMP3` override it per nozzle. Explicit loading temperatures must be
finite and within 150–300 C. Each requested tool is selected, heated,
has its calibrated automatic nozzle Z offset applied and purged up to 80 mm
over the rear-right bucket. A "Filament loaded?" prompt then asks whether
filament came out of the nozzle: **No, purge again** reheats if needed and
purges the same length again, then asks again; **Yes** cools the tool at the
wiper, turns it off and docks it, then starts the next requested tool. Every
load outside a pause asks, whether it came from `C5_LOAD_FILAMENT`, AFC's load
buttons, GrumpyScreen's Load or the load menu. The remaining tools wait in
`_C5_LOAD_QUEUE`; a single-tool load clears it. Closing the prompt without
answering leaves the tool hot and attached. Insert filament into every
requested tool before running the multi-tool command. If a requested tool is
already mounted, it is handled first. A mounted tool not in the requested
list must be safely cooled and docked first; the macro will not switch it
automatically. Use the final purge only after AFC detects filament. During a
paused print, the no-tool-argument form heats and waits, then feeds the attached
tool in place while preserving the paused G-code state. It does not select a
tool, travel to the bucket, cool, or dock across the part. Explicit tool
selection requires an idle print.

The loader passes its chosen loading temperature to `C5_COOL_FOR_DOCK`, not
the measured nozzle temperature. The existing cooldown calculation remains
`max(0, HOTEND - 100)`; no change to the Klippy cooldown command is required.

This implementation has been compiled and statically checked on the host.
Physical sensor polarity, fixture height, four mount coordinates, and
pickup/release timing must be verified on the printer before unattended use.

## Pause

`PAUSE` (`mainsail.cfg`) only raises Z; it never moves X/Y, so it can't run
into the docked heads, and `RESUME` comes straight back down. It lives in
`mainsail.cfg`, which `printer.cfg` includes after `printer.base.cfg`, so it
replaces any `PAUSE`/`RESUME` defined earlier. AFC
wraps it (`AFC_PAUSE` raises by its `z_hop` first), which doesn't move X/Y
either.

Fluidd's and Mainsail's client macros (`fluidd.cfg` / `client.cfg`, which a
tunnel install links into the config folder) define their own `PAUSE`. If one
is included after `mainsail.cfg` (or comes from a plugin), it replaces this one, and by default it
parks at the back-right corner in a single diagonal move, through the dock
row: with a head docked at T3 it hits it, and with T3 removed the attached
head hits the corner. `mainsail.cfg` therefore sets the client
macros' park position (`_CLIENT_VARIABLE`) to the front of the bed, X125 Y10
with a 5 mm lift, so their pause and `RESUME` only move over the bed. A
`_CLIENT_VARIABLE` written in `printer.cfg` itself still overrides it; keep
any custom park position on the bed (X below about 250), not near the docks.

## Vendored AFC

Kalico's `something` branch vendors upstream AFC (AFC-Klipper-Add-On) in
`klippy/extras`; it is not installed separately. The vendored core is upstream
main `9d18ca2`, AFC 1.3.0. On a Creator 5, loads use `sensor_to_gears`, so
`load_gear_push` defaults to 0: the push past the toolhead sensor already hands
the tip to the extruder gears, and upstream's extra 20 mm would overfeed.
Set `load_gear_push` explicitly only to add feed on top of that push.
