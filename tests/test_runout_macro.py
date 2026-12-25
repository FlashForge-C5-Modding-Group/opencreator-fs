import pathlib
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.filament.cfg"


def render(macro="C5_FILAMENT_RUNOUT", printer=None, **params):
    text = CONFIG.read_text(encoding="utf-8")
    section = text.split("[gcode_macro %s]\n" % macro, 1)[1].split("\n[", 1)[0]
    gcode = section.split("gcode:\n", 1)[1]
    template = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode))
    base = {
        "extruder": {"target": 220., "can_extrude": True},
        "toolhead": {"position": {"z": 10.}, "axis_maximum": {"z": 250.}},
        "pause_resume": {"is_paused": False},
        "gcode_macro RESUME": {"state": {}},
    }
    base.update(printer or {})
    out = template.render(params=params, printer=base,
                          retract_length=100, retract_speed=10)
    return [line.strip() for line in out.splitlines() if line.strip()]


class RunoutMacroTest(unittest.TestCase):
    def test_backup_tool_switches_without_prompt(self):
        lines = render(TOOL="0", TO="2")
        self.assertIn("G1 E-100 F600", lines)
        self.assertIn("_OC_RUNOUT_SWITCH TO=2", lines)
        self.assertNotIn("_OC_RUNOUT_PROMPT", lines)
        # retract before the switch
        self.assertLess(lines.index("G1 E-100 F600"), lines.index("_OC_RUNOUT_SWITCH TO=2"))

    def test_no_backup_asks(self):
        lines = render(TOOL="0")
        self.assertIn("_OC_RUNOUT_PROMPT", lines)
        self.assertFalse(any(line.startswith("_OC_RUNOUT_SWITCH") for line in lines))

    def test_pause_lowered_target_uses_pre_pause_temperature(self):
        printer = {
            "extruder": {"target": 40., "can_extrude": False},
            "pause_resume": {"is_paused": True},
            "gcode_macro RESUME": {"state": {"temps": [250., 240., 0., 0.]}},
        }
        lines = render(printer=printer, TOOL="0", TO="2")
        self.assertIn(
            "SET_GCODE_VARIABLE MACRO=C5_FILAMENT_RUNOUT VARIABLE=temp VALUE=250.0",
            lines)

    def test_switch_refuses_below_printable_temperature(self):
        printer = {"gcode_macro C5_FILAMENT_RUNOUT": {"temp": 40., "tool": 0}}
        lines = render("_OC_RUNOUT_SWITCH", printer=printer, TO="1")
        self.assertFalse(any(line.startswith("C5_RUNOUT_SWITCH") for line in lines))
        self.assertTrue(any("no print temperature to switch at" in line for line in lines))

    def test_switch_passes_a_printable_temperature(self):
        printer = {"gcode_macro C5_FILAMENT_RUNOUT": {"temp": 250., "tool": 0}}
        lines = render("_OC_RUNOUT_SWITCH", printer=printer, TO="1")
        self.assertIn("C5_RUNOUT_SWITCH TOOL=0 TO=1 TEMP=250.0", lines)


if __name__ == "__main__":
    unittest.main()
