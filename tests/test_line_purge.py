"""LINE_PURGE keeps its whole route (start, line, string-breaking move) on the
257 x 260 mm plate, not inside the travel limits (X310 so the toolchanger can dock),
and skips the purge when no side of the objects has room. OpenCreator#22."""
import re
import unittest

from tests.test_mpc_macros import CONFIG_DIR, render, section, variables

PURGE = CONFIG_DIR / "KAMP_LiTE" / "Line_Purge.cfg"
PARK = CONFIG_DIR / "KAMP_LiTE" / "Smart_Park.cfg"
SETTINGS = variables(section(CONFIG_DIR / "KAMP_LiTE" / "KAMP_Settings.cfg",
                             "gcode_macro _KAMP_Settings"))
PLATE = {"X": 257.0, "Y": 260.0}


def purge(x_min, y_min, x_max, y_max, settings=SETTINGS, area=None, params={}, offset=0.):
    printer = {
        "gcode_move": {"homing_origin": {"x": 0., "y": offset}},
        "toolhead": {"max_velocity": 600, "axis_minimum": {"x": -1.0, "y": -1.0},
                     "axis_maximum": {"x": 310.0, "y": 260.0}},
        "configfile": {"settings": {"extruder": {"max_extrude_cross_section": 50}}},
        "gcode_macro _KAMP_Settings": settings,
        "exclude_object": {"objects": [{"polygon": [[x_min, y_min], [x_max, y_min],
                                                    [x_max, y_max], [x_min, y_max]]}]},
    }
    if area:
        printer["mask_mesh"] = {"first_layer_area": area}
    # The macro's lines carry inline comments
    return [line.split("#")[0].strip() for line in render(PURGE, "gcode_macro LINE_PURGE", printer, params)]


def park(params={}, start=None, offset=0.):
    printer = {
        "toolhead": {"max_velocity": 600, "position": {"z": 2.}, "axis_minimum": {"x": -5., "y": -5.},
                     "axis_maximum": {"x": 310., "y": 260.}},
        "gcode_move": {"homing_origin": {"x": offset, "y": 0.}},
        "gcode_macro _KAMP_Settings": SETTINGS,
        "exclude_object": {"objects": [{"polygon": [[100, 90], [150, 90], [150, 150]]}]},
        "mask_mesh": {"first_layer_start": start},
    }
    out = [line.split("#")[0].strip() for line in render(PARK, "gcode_macro SMART_PARK", printer, params)]
    return [line for line in out if line.startswith("G0")]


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
                        self.assertTrue(0 <= value <= PLATE[axis], "%s%g off the plate" % (axis, value))

    def test_the_far_edges_of_the_plate(self):
        self.assertIn("G0 X117.5 Y260.0", purge(5, 5, 250, 250))
        self.assertIn("G0 X257.0 Y118.0", purge(5, 5, 247, 251))
        self.assertEqual(moves(purge(5, 5, 248, 251)), [])
        # Y260 is the end of the travel: a tool that sits 0.3 mm further can't get there
        self.assertEqual(moves(purge(5, 5, 250, 250, offset=.3)), [])

    def test_it_retracts_between_the_line_and_the_move_away(self):
        older = {k: v for k, v in SETTINGS.items() if not k.startswith(("purge_retract", "purge_unretract"))}
        for settings, want, back in ((SETTINGS, "0.5", "0.3"), (older, "0.5", "0.3"),
                                     (dict(SETTINGS, purge_retract=1.5), "1.5", "0.3"),
                                     (dict(SETTINGS, purge_retract=0.2), "0.2", "0.2")):    # never more than it took
            for case in ((100, 100, 150, 150), (50, 5, 150, 250)):     # along X, along Y
                out = purge(*case, settings=settings)
                at = out.index("G1 E-%s F2100" % want)
                self.assertRegex(out[at - 1], r"^G1 [XY][\d.]+ E20")
                self.assertRegex(out[at + 1], r"^G0 [XY]")
                self.assertEqual(out[at + 2:at + 4], ["G1 E%s F2100" % back, "G92 E0"])

    def test_front_first_then_left(self):
        front = purge(100, 100, 150, 150)
        self.assertIn("G0 X115.0 Y90.0", front)
        left = purge(50, 5, 150, 250)
        self.assertIn("G0 X40.0 Y117.5", left)

    def test_stays_clear_of_supports_and_brims(self):
        # opencreator-fs#70: the first layer reaches further than the object
        self.assertIn("G0 X115.0 Y50.0", purge(100, 100, 150, 150, area=[90, 60, 160, 160]))
        # by-object prints: the first layer is only the first object, the others count too
        self.assertIn("G0 X115.0 Y90.0", purge(100, 100, 150, 150, area=[110, 120, 120, 130]))
        self.assertIn("G0 X70.0 Y117.5", purge(100, 100, 150, 150, area=[80, 5, 160, 250]))
        self.assertEqual(moves(purge(50, 50, 200, 200, area=[5, 5, 251, 251])), [])

    def test_waits_where_the_line_starts(self):
        for case in ((100, 100, 150, 150), (50, 5, 150, 250)):
            line = moves(purge(*case))[0].split()[1:3]
            self.assertEqual(purge(*case, params={"PARK": "1"}),
                             ["SMART_PARK X=%s Y=%s" % (line[0][1:], line[1][1:])])
        self.assertEqual(purge(3, 3, 253, 253, params={"PARK": "1"}), ["SMART_PARK"])    # no room for a line


class SmartParkTests(unittest.TestCase):
    def test_over_the_purge_line(self):
        self.assertEqual(park({"X": "115.0", "Y": "90.0"}, start=[30., 40., .2])[1:],
                         ["G0 X115.0 Y90.0 F18000.0", "G0 Z5.0"])

    def test_over_where_the_print_begins_5_mm_above_it(self):
        self.assertEqual(park(start=[30., 40., .25]), ["G0 Z5.25", "G0 X30.0 Y40.0 F18000.0", "G0 Z5.25"])

    def test_by_the_objects_when_that_is_not_known(self):
        self.assertEqual(park()[1], "G0 X90.0 Y80.0 F18000.0")

    def test_never_below_zero(self):
        self.assertEqual(park(start=[.2, 40., .2], offset=-1.)[1], "G0 X1.0 Y40.0 F18000.0")


if __name__ == "__main__":
    unittest.main()
