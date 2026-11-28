import json
import pathlib
import textwrap
import unittest

import jinja2

ROOT = pathlib.Path(__file__).resolve().parents[1]
MISC = ROOT / "fs" / "usr" / "data" / "config" / "printer.misc.cfg"
FLUIDD = ROOT / "fs" / "usr" / "data" / "opencreator" / "fluidd" / "macros.json"
ON_OFF = "On / Off"


def macro(name):
    section = MISC.read_text(encoding="utf-8").split("[gcode_macro %s]\n" % name, 1)[1].split("\n[", 1)[0]
    return textwrap.dedent(section.split("gcode:\n", 1)[1])


def render(name, printer):
    said = []

    def respond_info(message):
        # Klipper's version also renders as an empty string
        said.append(message)
        return ""
    out = jinja2.Environment("{%", "%}", "{", "}").from_string(macro(name)).render(
        printer=printer, params={}, action_respond_info=respond_info)
    lines = [line.strip() for line in out.splitlines()
             if line.strip() and not line.strip().startswith("#")]
    return said, lines


def misc_printer(wipe):
    printer = {"output_pin %s" % name: {"value": 0.} for name in (
        "flow_calibration", "purge", "purge_line", "bed_leveling", "bed_soak",
        "clog_detection", "lower_bed_on_end", "quiet_mode", "chamber_wait", "door_notify")}
    # wipe=None models a Kalico without the purge_wipe switch.
    if wipe is not None:
        printer["output_pin purge_wipe"] = {"value": float(wipe)}
    return printer


class PurgeWipeSwitchTest(unittest.TestCase):
    def test_misc_status_shows_the_purge_wipe_switch(self):
        for wipe, shown in ((True, "ON"), (False, "OFF"), (None, "OFF")):
            with self.subTest(wipe=wipe):
                said, lines = render("C5_MISC", misc_printer(wipe))
                self.assertEqual(len(said), 1)
                self.assertIn("park carriage at print end: OFF; purge wipe: %s; quiet mode: OFF" % shown,
                              said[0])
                self.assertEqual(lines, ["C5_DOORS"])

    def test_on_and_off_set_the_switch_then_show_the_status(self):
        self.assertEqual(render("C5_MISC_PURGE_WIPE_ON", {})[1],
                         ["SET_PIN PIN=purge_wipe VALUE=1", "C5_MISC"])
        self.assertEqual(render("C5_MISC_PURGE_WIPE_OFF", {})[1],
                         ["SET_PIN PIN=purge_wipe VALUE=0", "C5_MISC"])

    def test_fluidd_lists_both_in_the_on_off_group(self):
        data = json.loads(FLUIDD.read_text(encoding="utf-8"))
        group = next(c["id"] for c in data["categories"] if c["name"] == ON_OFF)
        entries = {e["name"]: e for e in data["stored"]}
        for name in ("C5_MISC_PURGE_WIPE_ON", "C5_MISC_PURGE_WIPE_OFF"):
            with self.subTest(name=name):
                self.assertEqual(entries[name]["categoryId"], group)
                self.assertTrue(entries[name]["visible"])
                self.assertIn("[gcode_macro %s]" % name, MISC.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
