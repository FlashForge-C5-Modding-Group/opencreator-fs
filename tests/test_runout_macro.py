import pathlib
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.filament.cfg"


def render(**params):
    text = CONFIG.read_text(encoding="utf-8")
    gcode = text.split("[gcode_macro C5_FILAMENT_RUNOUT]\n", 1)[1].split("\n[", 1)[0].split("gcode:\n", 1)[1]
    template = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode))
    printer = {"extruder": {"target": 220., "can_extrude": True},
               "toolhead": {"position": {"z": 10.}, "axis_maximum": {"z": 300.}}}
    out = template.render(params=params, printer=printer, retract_length=100,
                          retract_speed=10, runout_park_x=125, runout_park_y=125)
    return [l.strip() for l in out.splitlines() if l.strip()]


class RunoutMacroTest(unittest.TestCase):
    def test_all_tool_sensors_target_130_mm_remaining(self):
        config = CONFIG.with_name("printer.afc-standalone.cfg").read_text(
            encoding="utf-8")
        for index in range(4):
            section = config.split("[AFC_extruder extruder%d]\n" % index, 1)[1]
            section = section.split("\n[", 1)[0]
            self.assertIn("runout_remaining_length: 130", section)
            self.assertIn("runout_sensor_to_nozzle_distance: 622", section)

    def test_backup_tool_switches_without_prompt(self):
        lines = render(TOOL="0", TO="2")
        self.assertIn("G1 E-100 F600", lines)
        self.assertIn("_OC_RUNOUT_SWITCH TO=2", lines)
        self.assertNotIn("_OC_RUNOUT_PROMPT", lines)
        # retract before the switch
        self.assertLess(lines.index("G1 E-100 F600"), lines.index("_OC_RUNOUT_SWITCH TO=2"))

    def test_no_backup_asks(self):
        lines = render(TOOL="0")
        self.assertLess(lines.index("C5_TOOL_DOCK"), lines.index("G1 X125 Y125 F12000"))
        self.assertLess(lines.index("G1 X125 Y125 F12000"), lines.index("_OC_RUNOUT_PROMPT"))
        self.assertIn("_OC_RUNOUT_PROMPT", lines)
        self.assertFalse(any(l.startswith("_OC_RUNOUT_SWITCH") for l in lines))


if __name__ == "__main__":
    unittest.main()
