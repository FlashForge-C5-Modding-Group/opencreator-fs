"""LINE_PURGE keeps its whole route (start, line, string-breaking move) on the
256 mm plate, not inside the travel limits (X310 so the toolchanger can dock),
and skips the purge when no side of the objects has room. OpenCreator#22."""
import re
import unittest

from tests.test_mpc_macros import CONFIG_DIR, render, section, variables

PURGE = CONFIG_DIR / "KAMP_LiTE" / "Line_Purge.cfg"
SETTINGS = variables(section(CONFIG_DIR / "KAMP_LiTE" / "KAMP_Settings.cfg",
                             "gcode_macro _KAMP_Settings"))
PLATE = 256.0


def purge(x_min, y_min, x_max, y_max, settings=SETTINGS):
    printer = {
        "toolhead": {"max_velocity": 600, "axis_minimum": {"x": -1.0, "y": -1.0},
                     "axis_maximum": {"x": 310.0, "y": 260.0}},
        "configfile": {"settings": {"extruder": {"max_extrude_cross_section": 50}}},
        "gcode_macro _KAMP_Settings": settings,
        "exclude_object": {"objects": [{"polygon": [[x_min, y_min], [x_max, y_min],
                                                    [x_max, y_max], [x_min, y_max]]}]},
    }
    # The macro's lines carry inline comments
    return [line.split("#")[0].strip() for line in render(PURGE, "gcode_macro LINE_PURGE", printer, {})]


def moves(out):
    return [line for line in out if re.match(r"G[01] .*[XY]", line)]


def coordinates(out, axis):
    return [float(m) for line in moves(out) for m in re.findall(axis + r"(-?[\d.]+)", line)]


class LinePurgeTests(unittest.TestCase):
    def test_issue_22_print_skips_the_purge(self):
        # 250 x 250 mm print: no side has room 10 mm away on the plate. Its right
        # side (X263) is inside the X310 travel but off the plate, by the docks.
        self.assertEqual(moves(purge(3, 3, 253, 253)), [])
        old = {k: v for k, v in SETTINGS.items() if not k.startswith("bed_")}
        self.assertEqual(moves(purge(3, 3, 253, 253, old)), [])

    def test_whole_route_stays_on_the_plate(self):
        cases = [(100, 100, 150, 150),   # front
                 (50, 5, 150, 250),      # left
                 (5, 5, 250, 200),       # back
                 (5, 5, 200, 250),       # right, only just
                 (150, 150, 240, 240)]   # front, line pushed back onto the plate
        for case in cases:
            with self.subTest(objects=case):
                out = purge(*case)
                self.assertTrue(moves(out), "no purge")
                for axis in "XY":
                    for value in coordinates(out, axis):
                        self.assertTrue(0 <= value <= PLATE, "%s%g off the plate" % (axis, value))

    def test_front_first_then_left(self):
        front = purge(100, 100, 150, 150)
        self.assertIn("G0 X115.0 Y90.0", front)
        left = purge(50, 5, 150, 250)
        self.assertIn("G0 X40.0 Y117.5", left)


if __name__ == "__main__":
    unittest.main()
