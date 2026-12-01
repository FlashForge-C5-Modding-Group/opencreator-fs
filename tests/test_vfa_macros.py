import pathlib
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.vibration.cfg"


class Raised(Exception):
    pass


def raise_error(msg):
    raise Raised(msg)


def run(name, state="standby", held=None, missing=None, **params):
    text = CONFIG.read_text(encoding="utf-8")
    gcode = text.split("[gcode_macro %s]\n" % name, 1)[1].split("\n[", 1)[0].split("gcode:\n", 1)[1]
    printer = {"print_stats": {"state": state}}
    for tool in range(1, 5):
        printer["gcode_button extruder_grab%d" % tool] = {"state": "PRESSED" if tool == held else "RELEASED"}
        printer["gcode_button extruder_pos%d" % tool] = {
            "state": "RELEASED" if tool in (held, missing) else "PRESSED"}
    out = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode)).render(
        params=params, printer=printer, action_raise_error=raise_error)
    return [l.strip() for l in out.splitlines() if l.strip() and not l.strip().startswith("#")]


def steppers(lines, command):
    return [l.split("STEPPER=")[1].split()[0] for l in lines if l.startswith(command)]


class VfaMacroTest(unittest.TestCase):
    def test_both_motors_by_default(self):
        lines = run("STEPPER_RESONANCE_FACTORY_CALIBRATE")
        self.assertEqual(steppers(lines, "STEPPER_RESONANCE_AUTO_CALIBRATE"), ["stepper_x", "stepper_y"])

    def test_one_axis_leaves_the_other_alone(self):
        lines = run("STEPPER_RESONANCE_FACTORY_CALIBRATE", AXIS="Y")
        self.assertEqual(steppers(lines, "STEPPER_RESONANCE_AUTO_CALIBRATE"), ["stepper_y"])
        # X's damping isn't switched off either
        self.assertEqual(set(steppers(lines, "MCLIB_SET_RESONANCE_DAMP")), {"stepper_y"})

    def test_vfa_motors_calibrates_both_and_saves(self):
        lines = run("VFA_MOTORS")
        self.assertEqual(lines, ["G28", "_VFA_MOTORS_RUN AXIS=XY SAVE=1"])
        lines = run("_VFA_MOTORS_RUN", AXIS="XY", SAVE="1")
        self.assertEqual(steppers(lines, "MCLIB_RIPPLE_CALIBRATE"), ["stepper_x", "stepper_y"])
        self.assertLess(lines.index("AFC_SELECT_TOOL TOOL=extruder"), lines.index("MCLIB_RIPPLE_CALIBRATE STEPPER=stepper_x"))
        self.assertEqual(lines[-2:], ["AFC_UNSELECT_TOOL", "SAVE_CONFIG"])

    def test_vfa_motors_docks_a_held_tool_first(self):
        # the recalibrate dialog's button runs it with nobody at the printer
        lines = run("VFA_MOTORS", held=2)
        self.assertEqual(lines, ["G28", "AFC_UNSELECT_TOOL", "_VFA_MOTORS_RUN AXIS=XY SAVE=1"])

    def test_vfa_motors_stops_for_a_missing_tool(self):
        with self.assertRaisesRegex(Raised, "T2 isn't"):
            run("_VFA_MOTORS_RUN", missing=3, AXIS="XY", SAVE="1")

    def test_vfa_motors_one_axis_and_no_save(self):
        self.assertEqual(run("VFA_MOTORS", AXIS="y", SAVE="0"), ["G28", "_VFA_MOTORS_RUN AXIS=Y SAVE=0"])
        lines = run("_VFA_MOTORS_RUN", AXIS="Y", SAVE="0")
        self.assertEqual(steppers(lines, "MCLIB_RIPPLE_CALIBRATE"), ["stepper_y"])
        self.assertNotIn("SAVE_CONFIG", lines)

    def test_graph_is_passed_to_each_motors_calibration(self):
        lines = run("STEPPER_RESONANCE_FACTORY_CALIBRATE", AXIS="XY", GRAPH="1")
        self.assertIn("STEPPER_RESONANCE_AUTO_CALIBRATE STEPPER=stepper_x GRAPH=1", lines)
        self.assertIn("STEPPER_RESONANCE_AUTO_CALIBRATE STEPPER=stepper_y GRAPH=1", lines)
        lines = run("STEPPER_RESONANCE_FACTORY_CALIBRATE")
        self.assertIn("STEPPER_RESONANCE_AUTO_CALIBRATE STEPPER=stepper_x GRAPH=0", lines)

    def test_bad_axis_and_printing_are_refused(self):
        with self.assertRaises(Raised):
            run("VFA_MOTORS", AXIS="Z")
        with self.assertRaises(Raised):
            run("VFA_MOTORS", state="printing")


if __name__ == "__main__":
    unittest.main()
