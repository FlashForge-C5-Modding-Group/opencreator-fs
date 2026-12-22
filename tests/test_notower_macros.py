import textwrap
import unittest

import jinja2

from tests.test_mpc_macros import (START_CONFIG, RaisedError, render,
                                   render_print_start, section, variables)

NOTOWER = "SET_GCODE_VARIABLE MACRO=_OC_NOTOWER "


def start(params):
    printer = {
        "output_pin flow_calibration": {"value": 0.},
        "output_pin purge": {"value": 0.},
        "output_pin bed_leveling": {"value": 0.},
        "bed_mesh": {"profiles": {}},
        "creator5_toolchanger": {"build_plate_detected": True},
    }
    for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
        printer["filament_switch_sensor %s_tool_start" % heater] = {
            "filament_detected": True}
    return render_print_start(printer, params)


def notower_state(**changes):
    state = variables(section(START_CONFIG, "gcode_macro _OC_NOTOWER"))
    state.update(changes)
    return state


class NotowerArmingTests(unittest.TestCase):
    def test_multi_tool_print_with_poop_arms_after_the_last_tool_selection(self):
        out = start({"TOOL": "0", "TOOLS": "0", "USED_TOOLS": "0,2",
                     "HOTEND": "220", "HOTEND2": "240", "POOP": "1.5",
                     "DENSITY2": "1.27"})
        arm = [line for line in out if line.startswith(NOTOWER)]
        self.assertEqual(arm, [
            NOTOWER + "VARIABLE=grams VALUE=1.5",
            NOTOWER + "VARIABLE=temps VALUE=[220.0,220.0,240.0,220.0]",
            NOTOWER + "VARIABLE=densities VALUE=[0.0,0.0,1.27,0.0]",
            NOTOWER + "VARIABLE=retracts VALUE=[0.0,0.0,0.0,0.0]",
            NOTOWER + "VARIABLE=flows VALUE=[0.0,0.0,0.0,0.0]",
            NOTOWER + "VARIABLE=seen VALUE=[0,0,0,0]",
            NOTOWER + "VARIABLE=last VALUE=-1",
            NOTOWER + "VARIABLE=armed VALUE=1",
        ])
        armed = out.index(NOTOWER + "VARIABLE=armed VALUE=1")
        selections = [i for i, line in enumerate(out)
                      if line.startswith(("AFC_SELECT_TOOL", "LINE_PURGE"))]
        self.assertGreater(armed, max(selections))

    def test_purges_at_the_print_temperature_not_the_first_layer_one(self):
        out = start({"TOOL": "0", "TOOLS": "0", "USED_TOOLS": "0,2",
                     "HOTEND": "220", "HOTEND2": "240", "POOP": "1.5",
                     "PRINT_TEMP0": "210", "PRINT_TEMP2": "235"})
        self.assertIn(NOTOWER + "VARIABLE=temps VALUE=[210.0,220.0,235.0,220.0]", out)

    def test_slicer_toolchange_retracts_are_stored_per_tool(self):
        out = start({"TOOL": "0", "TOOLS": "0", "USED_TOOLS": "0,2",
                     "HOTEND": "220", "POOP": "0.05",
                     "RETRACT0": "3", "RETRACT2": "2.5"})
        self.assertIn(NOTOWER + "VARIABLE=retracts VALUE=[3.0,0.0,2.5,0.0]", out)

    def test_slicer_flow_limits_are_stored_per_tool(self):
        out = start({"TOOL": "0", "TOOLS": "0", "USED_TOOLS": "0,2",
                     "HOTEND": "220", "POOP": "0.05",
                     "FLOW0": "15", "FLOW2": "3.5"})
        self.assertIn(NOTOWER + "VARIABLE=flows VALUE=[15.0,0.0,3.5,0.0]", out)

    def test_single_tool_or_no_poop_never_arms(self):
        for params in ({"TOOL": "1", "TOOLS": "1", "HOTEND": "220", "POOP": "2"},
                       {"TOOL": "0", "TOOLS": "0", "USED_TOOLS": "0,1",
                        "HOTEND": "220"}):
            with self.subTest(params=params):
                self.assertFalse([line for line in start(params)
                                  if line.startswith(NOTOWER)])

    def test_poop_must_be_positive_grams(self):
        for poop in ("0", "-1", "lots"):
            with self.subTest(poop=poop):
                with self.assertRaises(RaisedError):
                    start({"TOOL": "0", "TOOLS": "0,1", "HOTEND": "220",
                           "POOP": poop})


class NotowerSwapTests(unittest.TestCase):
    def swap(self, armed, state):
        printer = {"gcode_macro _OC_NOTOWER": {"armed": armed},
                   "print_stats": {"state": state}}
        return render(START_CONFIG, "gcode_macro _OC_TOOL_SWAP", printer,
                      {"T": "2"})

    def test_purges_only_when_armed_and_printing(self):
        self.assertEqual(self.swap(1, "printing"),
                         ["C5_TOOL_SELECT T=2", "_OC_NOTOWER_PURGE T=2"])
        for armed, state in ((0, "printing"), (1, "paused"), (1, "standby")):
            with self.subTest(armed=armed, state=state):
                self.assertEqual(self.swap(armed, state), ["C5_TOOL_SELECT T=2"])


class NotowerPurgeTests(unittest.TestCase):
    def purge(self, target, commands=(), **state):
        state.setdefault("seen", [1, 1, 1, 1])
        printer = {
            "gcode": {"commands": {name: {} for name in commands}},
            "gcode_macro _OC_NOTOWER": notower_state(**state),
            "configfile": {"settings": {"extruder1": {"filament_diameter": 1.75}}},
            "extruder1": {"target": target},
            "fan_generic fanM106": {"speed": 0.4},
            "creator5_toolchanger": {"prep_approach_x": 250.0,
                                     "prep_approach_y": 250.0},
        }
        return render(START_CONFIG, "gcode_macro _OC_NOTOWER_PURGE", printer,
                      {"T": "1"})

    def extruded(self, out):
        return [float(line.split()[1][1:]) for line in out
                if line.startswith("G1 E") and not line.startswith("G1 E-")]

    def test_two_grams_of_pla_at_ten_cubic_mm_per_second(self):
        out = self.purge(150.0, grams=2.0, temps=[0.0, 230.0, 0.0, 0.0])
        # Heats at the bucket, so ooze lands there, then purges
        self.assertEqual(out[:3], [
            "C5_MOVE_TO_PURGE_BUCKET SPEED=300 ACCEL=20000",
            "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=230.0",
            "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=228.0"])
        moves = self.extruded(out)
        self.assertAlmostEqual(sum(moves), 670.6, delta=0.1)
        self.assertTrue(all(move <= 100.0 for move in moves))
        self.assertTrue(all(line.endswith(" F249") for line in out
                            if line.startswith("G1 E") and "E-" not in line))
        # Part fan at full from the first purge move, back to the print's speed
        # as the retract ends, then straight out of the bucket: no waiting.
        # It leaves through prep_approach, the way it came in, so AFC's
        # straight line back to the print starts clear of the bucket corner
        first_move = next(i for i, line in enumerate(out) if line.startswith("G1 E"))
        self.assertLess(out.index("SET_FAN_SPEED FAN=fanM106 SPEED=1"), first_move)
        self.assertEqual(out[-8:-1], ["G1 E-1.0 F1200",
                                      NOTOWER + "VARIABLE=seen VALUE=[1,1,1,1]",
                                      "SET_FAN_SPEED FAN=fanM106 SPEED=0.4",
                                      "C5_LEAVE_PURGE_BUCKET",
                                      "G90",
                                      "G1 X250.000 Y250.000 F18000",
                                      "RESTORE_GCODE_STATE NAME=OC_NOTOWER"])
        self.assertEqual(out[-1], NOTOWER + "VARIABLE=last VALUE=1")
        self.assertEqual([line for line in out if line.startswith(("G4", "M400"))], [])

    def test_slicer_density_and_print_temperature_over_a_hotter_target(self):
        out = self.purge(245.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         densities=[0.0, 1.27, 0.0, 0.0])
        self.assertIn("SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=230.0", out)
        self.assertAlmostEqual(sum(self.extruded(out)),
                               1000.0 / 1.27 / 2.40528, delta=0.1)

    def test_retracts_the_slicers_toolchange_length_for_that_tool(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         retracts=[0.0, 3.0, 0.0, 0.0])
        self.assertIn("G1 E-3.0 F1200", out)
        self.assertNotIn("G1 E-1.0 F1200", out)

    def test_tool_without_a_slicer_retract_keeps_variable_retract(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         retracts=[3.0, 0.0, 3.0, 3.0])
        self.assertIn("G1 E-1.0 F1200", out)

    def test_purges_at_the_slicers_flow_for_that_tool(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         flows=[0.0, 5.0, 0.0, 0.0])
        # 5 mm3/s over 2.40528 mm2 of filament is 2.08 mm/s: F125 (mm/min)
        self.assertTrue(all(line.endswith(" F125") for line in out
                            if line.startswith("G1 E") and "E-" not in line))

    def test_tool_without_a_slicer_flow_keeps_variable_flow(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         flows=[8.0, 0.0, 8.0, 8.0])
        self.assertTrue(all(line.endswith(" F249") for line in out
                            if line.startswith("G1 E") and "E-" not in line))

    def test_wipe_1_wipes_after_the_retract(self):
        out = self.purge(230.0, commands=("C5_PURGE_WIPE_NOW",), grams=1.0,
                         temps=[0.0, 230.0, 0.0, 0.0], wipe=1)
        retract = out.index("G1 E-1.0 F1200")
        self.assertEqual(out[retract:retract + 5], [
            "G1 E-1.0 F1200", NOTOWER + "VARIABLE=seen VALUE=[1,1,1,1]",
            "C5_PURGE_WIPE_NOW",
            "SET_FAN_SPEED FAN=fanM106 SPEED=0.4", "C5_LEAVE_PURGE_BUCKET"])

    def test_purge_fan_off_lets_the_purge_curl_then_the_wipe_cools_it(self):
        out = self.purge(230.0, commands=("C5_PURGE_WIPE_NOW",), grams=1.0,
                         temps=[0.0, 230.0, 0.0, 0.0], purge_fan=0.0, wipe=1)
        first_move = next(i for i, line in enumerate(out) if line.startswith("G1 E"))
        self.assertEqual(out[first_move - 1], "SET_FAN_SPEED FAN=fanM106 SPEED=0")
        self.assertNotIn("SET_FAN_SPEED FAN=fanM106 SPEED=1", out)
        self.assertLess(out.index("G1 E-1.0 F1200"), out.index("C5_PURGE_WIPE_NOW"))

    def test_no_wipe_by_default(self):
        out = self.purge(230.0, commands=("C5_PURGE_WIPE_NOW",), grams=1.0,
                         temps=[0.0, 230.0, 0.0, 0.0])
        self.assertNotIn("C5_PURGE_WIPE_NOW", out)

    def wipe_line(self, **state):
        out = self.purge(230.0, commands=("C5_PURGE_WIPE_NOW",), grams=1.0,
                         temps=[0.0, 230.0, 0.0, 0.0], **{"wipe": 1, **state})
        return [line for line in out if line.startswith("C5_PURGE_WIPE_NOW")]

    def test_notower_wipe_settings_go_on_the_wipe_command(self):
        self.assertEqual(self.wipe_line(wipe_loops=5, wipe_passes=3,
                                        wipe_fan_time=0.5, wipe_fan=0),
                         ["C5_PURGE_WIPE_NOW LOOPS=5 PASSES=3 FAN_TIME=0.5 FAN=0"])

    def test_notower_wipe_shape_goes_on_the_wipe_command(self):
        self.assertEqual(self.wipe_line(wipe_shape="circle", wipe_loops=5),
                         ["C5_PURGE_WIPE_NOW SHAPE=CIRCLE LOOPS=5"])
        self.assertEqual(self.wipe_line(wipe_shape=""), ["C5_PURGE_WIPE_NOW"])

    def test_values_kalico_would_refuse_never_reach_it(self):
        self.assertEqual(self.wipe_line(wipe_loops=201, wipe_passes=26,
                                        wipe_fan_time=30.5),
                         ["C5_PURGE_WIPE_NOW LOOPS=200 PASSES=25 FAN_TIME=30"])
        self.assertEqual(self.wipe_line(wipe_loops=200, wipe_passes=25,
                                        wipe_fan_time=30),
                         ["C5_PURGE_WIPE_NOW LOOPS=200 PASSES=25 FAN_TIME=30"])
        self.assertEqual(self.wipe_line(wipe_loops=0, wipe_passes=-5,
                                        wipe_fan_time="off", wipe_shape="round"),
                         ["C5_PURGE_WIPE_NOW"])
        for shape in ("Strokes", "straight", "CIRCLE"):
            self.assertEqual(self.wipe_line(wipe_shape=shape),
                             ["C5_PURGE_WIPE_NOW SHAPE=" + shape.upper()])

    def test_fan_time_0_is_sent_but_minus_1_uses_the_saved_setting(self):
        self.assertEqual(self.wipe_line(wipe_fan_time=0),
                         ["C5_PURGE_WIPE_NOW FAN_TIME=0"])
        self.assertEqual(self.wipe_line(wipe_fan_time=-1, wipe_loops=-1,
                                        wipe_passes=-1, wipe_fan=1),
                         ["C5_PURGE_WIPE_NOW"])

    def test_wipe_0_skips_the_wipe_and_keeps_the_rest(self):
        out = self.purge(230.0, commands=("C5_PURGE_WIPE_NOW",), grams=1.0,
                         temps=[0.0, 230.0, 0.0, 0.0], wipe=0)
        self.assertNotIn("C5_PURGE_WIPE_NOW", out)
        retract = out.index("G1 E-1.0 F1200")
        self.assertEqual(out[retract:retract + 4], [
            "G1 E-1.0 F1200", NOTOWER + "VARIABLE=seen VALUE=[1,1,1,1]",
            "SET_FAN_SPEED FAN=fanM106 SPEED=0.4",
            "C5_LEAVE_PURGE_BUCKET"])

    def test_no_wipe_command_on_an_older_kalico(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         wipe=1)
        self.assertNotIn("C5_PURGE_WIPE_NOW", out)

    def test_first_use_of_a_tool_keeps_the_filament_forward(self):
        # The slicer pushes nothing out after a tool's first swap, so there
        # is nothing to pull back
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         retracts=[0.0, 3.0, 0.0, 0.0], seen=[1, 0, 0, 0])
        self.assertFalse([line for line in out if line.startswith("G1 E-")])
        self.assertIn(NOTOWER + "VARIABLE=seen VALUE=[1,1,0,0]", out)
        self.assertEqual(out[-1], NOTOWER + "VARIABLE=last VALUE=1")

    def test_second_swap_to_a_tool_retracts(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         retracts=[0.0, 3.0, 0.0, 0.0], seen=[0, 1, 0, 0])
        self.assertIn("G1 E-3.0 F1200", out)
        self.assertIn(NOTOWER + "VARIABLE=seen VALUE=[0,1,0,0]", out)

    def test_same_tool_again_is_not_purged(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         seen=[0, 1, 0, 0], last=1)
        # No trip to the bucket, no heating, no extrusion, no state change
        self.assertEqual(out, [])

    def test_other_tool_after_the_last_one_is_purged(self):
        out = self.purge(230.0, grams=1.0, temps=[0.0, 230.0, 0.0, 0.0],
                         seen=[1, 1, 0, 0], last=0)
        self.assertIn("C5_MOVE_TO_PURGE_BUCKET SPEED=300 ACCEL=20000", out)

    def test_current_target_without_a_print_temperature(self):
        out = self.purge(245.0, grams=1.0, temps=[0.0, 0.0, 0.0, 0.0])
        self.assertIn("SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=245.0", out)


class NotowerStatusTests(unittest.TestCase):
    SAVED = {"purge_wipe_shape": "strokes", "purge_wipe_passes": 25,
             "purge_wipe_circle_loops": 30, "purge_wipe_fan_seconds": 2.0}

    def status(self, switch=1.0, commands=("C5_PURGE_WIPE_NOW",), saved=None,
               **state):
        printer = {
            "gcode": {"commands": {name: {} for name in commands}},
            "output_pin purge_wipe": {"value": switch},
            "creator5_toolchanger": dict(self.SAVED, **(saved or {})),
        }
        body = section(START_CONFIG, "gcode_macro _OC_NOTOWER")
        gcode = textwrap.dedent(body.split("gcode:\n", 1)[1])
        said = []
        jinja2.Environment("{%", "%}", "{", "}").from_string(gcode).render(
            printer=printer, params={}, rawparams="",
            action_respond_info=lambda m: said.append(m) or "",
            **notower_state(**state))
        return said

    def test_armed_and_wipe_off_by_default(self):
        self.assertEqual(self.status(armed=1, grams=0.05), [
            "notower: 0.05 g per tool change",
            "notower wipe: off (variable_wipe 0)"])

    def test_says_why_the_wipe_will_not_run(self):
        self.assertEqual(self.status(wipe=1, switch=0.0)[1],
                         "notower wipe: off (purge_wipe switch off)")
        self.assertEqual(self.status(wipe=1, commands=())[1],
                         "notower wipe: off (this Kalico has no C5_PURGE_WIPE_NOW)")

    def test_notower_values_show_without_the_saved_mark(self):
        self.assertEqual(self.status(wipe=1, wipe_shape="strokes",
                                     wipe_passes=1, wipe_fan_time=2)[1],
                         "notower wipe: strokes, 1 pass, fan 2 s")
        self.assertEqual(self.status(wipe=1, wipe_shape="circle", wipe_loops=5,
                                     wipe_fan=0)[1],
                         "notower wipe: circle, 5 loops, fan left as the purge had it")

    def test_unset_values_show_the_saved_ones(self):
        self.assertEqual(self.status(wipe=1)[1],
                         "notower wipe: strokes (from C5_PURGE_WIPE), "
                         "25 passes (from C5_PURGE_WIPE), "
                         "fan 2 s (from C5_PURGE_WIPE)")
        self.assertEqual(self.status(wipe=1, saved={"purge_wipe_shape": "circle"},
                                     wipe_fan_time=0)[1],
                         "notower wipe: circle (from C5_PURGE_WIPE), "
                         "30 loops (from C5_PURGE_WIPE), fan 0 s")

    def test_even_passes_show_rounded_up_and_bad_shape_is_named(self):
        self.assertEqual(self.status(wipe=1, wipe_passes=2, wipe_fan_time=1)[1],
                         "notower wipe: strokes (from C5_PURGE_WIPE), 3 passes, fan 1 s")
        self.assertEqual(self.status(wipe=1, wipe_shape="round")[1],
                         "notower wipe: strokes (from C5_PURGE_WIPE, wipe_shape "
                         "'round' is unknown), 25 passes (from C5_PURGE_WIPE), "
                         "fan 2 s (from C5_PURGE_WIPE)")

    def test_values_over_the_limit_show_what_runs(self):
        self.assertEqual(self.status(wipe=1, wipe_shape="straight",
                                     wipe_passes=40, wipe_fan_time=99)[1],
                         "notower wipe: strokes, 25 passes, fan 30 s")
        self.assertEqual(self.status(wipe=1, wipe_shape="circle",
                                     wipe_loops=999, wipe_fan_time="off")[1],
                         "notower wipe: circle, 200 loops, "
                         "fan 2 s (from C5_PURGE_WIPE)")


if __name__ == "__main__":
    unittest.main()
