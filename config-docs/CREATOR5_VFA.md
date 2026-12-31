# Creator 5 VFA compensation

**VFA** in the touchscreen and Fluidd Calibrations (`VFA_MENU`, which asks
first), or `VFA_MOTORS` in the console, calibrates the X and Y motors' VFA
correction with the toolhead accelerometer:

1. Refuses during an active or paused print.
2. Homes, and docks the tool on the toolhead if there is one, so the
   recalibrate dialog's **Calibrate now** works with nobody at the printer.
   It stops only if a tool is missing from its dock.
3. Picks up T0 (the weight it prints with), moves to Z100 and X130/Y130.
4. Runs `MCLIB_RIPPLE_CALIBRATE` for stepper_x, then stepper_y (Kalico
   `mclib_ripple`, about two and a half minutes a motor), docks T0 and runs
   `SAVE_CONFIG`, which writes `vfa_<n>` and `vfa_delay` under
   `[mclib stepper_x]` / `[mclib stepper_y]` and restarts Klipper. Each motor
   starts with a quick sweep (20 speeds over 10-150 mm/s, about 35 s) and is
   calibrated at the up to 4 speeds where it vibrates most; usually where its
   harmonics cross the frame resonance (around 13, 27, 50-55 and 95 mm/s on a
   Creator 5 Pro). With nothing clearly above noise it uses 8, 15, 30, 60 and
   120 mm/s.

`AXIS=X` or `AXIS=Y` calibrates one motor; the other keeps its correction.
`SAVE=0` leaves saving for later. The board fans are held at 50% while it
measures (`fan_hold` in `[mclib_ripple]`).

**VFA + Graphs** (`VFA_GRAPH_MENU`, or `VFA_MOTORS_GRAPH` in the console) does
the same, and measures each motor across 10-150 mm/s
(`MCLIB_RIPPLE_SWEEP`, harmonics 1, 2, 4, 6, 8) just before and just after its
calibration. With the tool docked, `vfa_graph.py` draws
`config/vfa/vfa_stepper_x.png` and `vfa_stepper_y.png`: each harmonic's ripple
at every speed in both directions, before and after (readings within the
measurement noise marked hollow), and each harmonic over all speeds above its
noise level. It takes about 8 minutes. One measurement repeated varies by about
10-30% at low speeds, where the frame resonates, so small differences there
are noise.

Both are under Calibrations in Fluidd and Mainsail. Printers set up before a macro was added to
`fluidd/macros.json` get it there at the next start (`fluidd_macros.py`, run
by `25-fluidd-macros.sh`); macros already placed stay where they are.

Corrections saved before the lag-compensated mainboard firmware
(`ripple_<n>`) are ignored, and the stock damping wasn't made for it. While the
X or Y motor has no `vfa_<n>`, also if it was never calibrated, Kalico lists a
Klipper warning and `_OC_VFA_RECALIBRATE_CHECK` shows a red console error and
a **CALIBRATE VFA NOW** dialog at every start (not during first setup or a
print), with a red **Calibrate now** button that runs `VFA_MOTORS`.

How the calibration works is in Kalico's `docs/Creator5_Motor_Tuning.md`
("VFA correction" and "Calibrating").

## How it compensates during a print

The host only sends numbers; the cancelling runs in the mainboard firmware
(`kalico/src/c5_mclib.c`, `vfa_correction`).

- At Klipper start, `[mclib stepper_x]` / `[mclib stepper_y]` send the tables,
  the delay and the stock damping values (`td*_amp` / `td*_phase1` /
  `td*_phase2`) to the mainboard. `C5_PRINT_START` runs
  `STEPPER_RESONANCE_DAMP_ENABLE`, which restores the damping values with
  `MCLIB_APPLY_CALIBRATION`; `C5_PRINT_STOP` and `CANCEL_PRINT` run
  `STEPPER_RESONANCE_DAMP_DISABLE`, which sets them to 0. The tables stay on.
- Every PWM cycle (20 kHz) the X/Y current control (`nonfast_control`)
  subtracts one correction per electrical harmonic from the d-axis current
  reference. A harmonic with a table (1, 2, 4, 6 or 8 times per electrical
  cycle) uses it at every speed: the value for the current speed and
  direction, sent ahead of the current loop's lag. Harmonics 1, 2 and 4
  without a table use the stock damping value instead.
- Corrections run until the motor switches to `fast_control`, the
  observer-based high-speed mode, at about 560 mm/s of belt travel (step
  period under `crossover_threshold - 100`, 2243 ticks of the 100 MHz motor
  timer at 16 microsteps). On CoreXY a pure X or Y move turns both motors at
  the toolhead speed, and a 45 degree move turns one at 1.41 times it.

## The stock damping calibration (console only)

`STEPPER_RESONANCE_FACTORY_CALIBRATE` is what the stock VFA button sends. It
calibrates the stock damping values (`td1`, `td2`, `td4`: one amplitude and a
phase per direction each) and stages them for `SAVE_CONFIG`. Since those only
act on harmonics without a table, it does nothing for a motor calibrated with
`VFA_MOTORS`, so it isn't in the menus any more. It needs the head parked and
the tools docked, as the stock button does.

It measures each motor's resonance first: with damping off, test moves across
the `vel_range` speeds (20 to 300 mm/s, about 8% apart, finer around the three
strongest high points) find where the 2x ripple peaks. With two clear peaks it
calibrates at each and keeps the one that leaves less vibration across the
speeds (`STEPPER_RESONANCE_AUTO_CALIBRATE`); with none it uses the configured
frequency (200 Hz unless saved). `SAVE_CONFIG` keeps the frequency used as
`stepper_x_freq` / `stepper_y_freq`.

For each harmonic and direction it then finds the phase and amplitude that
cancel the vibration, using the whole steady-speed part of each test move. The
two directions share one amplitude, chosen for the least vibration over both,
and a harmonic that doesn't lower the vibration by at least 5% is left off.
A CSV of every measurement is written to
`/tmp/stepper_x_search_calibrate-<time>.csv` (and `stepper_y`).
