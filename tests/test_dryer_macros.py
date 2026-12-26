import pathlib
import re
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.dryer.cfg"
PROFILES = {"PLA": (55, 8), "ASA-CF": (85, 12)}


def macro_gcode(macro):
    text = CONFIG.read_text(encoding="utf-8")
    gcode = text.split("[gcode_macro %s]\n" % macro, 1)[1].split("\n[", 1)[0].split("gcode:\n", 1)[1]
    # comments between sections belong to the next macro
    return "\n".join(l for l in gcode.splitlines() if not l.startswith("#"))


def render(macro, **params):
    template = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(macro_gcode(macro)))
    out = template.render(params=params, printer={"gcode_macro C5_DRYER_MATERIAL": {"profiles": PROFILES}})
    return [l.strip() for l in out.splitlines() if l.strip()]


def fluidd_fields(macro):
    """The fields Fluidd makes for a macro (its src/util/gcode-macro-params.ts)."""
    return {m[1] for m in re.finditer(r"params\.(\w+\b)(?!\s*\()(.*)", macro_gcode(macro), re.I)}


class DryerMacroTest(unittest.TestCase):
    def test_fluidd_shows_every_setting(self):
        self.assertEqual(fluidd_fields("C5_DRYER_START"), {"CHAMBER", "TEMP", "HOURS", "MINUTES"})
        self.assertEqual(fluidd_fields("C5_DRYER_MATERIAL"), {"MATERIAL", "CHAMBER", "TEMP", "HOURS"})
        self.assertEqual(fluidd_fields("C5_DRYER_DEHUMIDIFY"), {"CHAMBER", "ENABLE"})
        for name in ("PLA", "PETG", "TPU", "ABS", "ASA_CF", "PA", "PPA", "PVA"):
            self.assertEqual(fluidd_fields("C5_DRYER_" + name), {"CHAMBER", "TEMP", "HOURS"}, name)

    def test_start(self):
        self.assertEqual(render("C5_DRYER_START"), ["_C5_DRYER_START CHAMBER=AB TEMP=50 HOURS=8"])
        self.assertEqual(render("C5_DRYER_START", CHAMBER="A", TEMP="65", HOURS="4.5"),
                         ["_C5_DRYER_START CHAMBER=A TEMP=65 HOURS=4.5"])
        # Fluidd fills in the default HOURS as well
        self.assertEqual(render("C5_DRYER_START", CHAMBER="B", TEMP="70", HOURS="8", MINUTES="90"),
                         ["_C5_DRYER_START CHAMBER=B TEMP=70 MINUTES=90"])

    def test_presets_keep_their_own_settings_unless_told(self):
        self.assertEqual(render("C5_DRYER_ASA_CF"), ["C5_DRYER_MATERIAL MATERIAL=ASA-CF CHAMBER=AB"])
        self.assertEqual(render("C5_DRYER_ASA_CF", CHAMBER="B", TEMP="80", HOURS="6"),
                         ["C5_DRYER_MATERIAL MATERIAL=ASA-CF CHAMBER=B TEMP=80 HOURS=6"])
        self.assertEqual(render("C5_DRYER_MATERIAL", MATERIAL="asa_cf"), ["C5_DRYER_START CHAMBER=AB TEMP=85 HOURS=12"])
        self.assertEqual(render("C5_DRYER_MATERIAL", MATERIAL="PLA", CHAMBER="A", TEMP="60"),
                         ["C5_DRYER_START CHAMBER=A TEMP=60 HOURS=8"])

    def test_dehumidify(self):
        self.assertEqual(render("C5_DRYER_DEHUMIDIFY"), ["_C5_DRYER_DEHUMIDIFY CHAMBER=AB ENABLE=1"])
        self.assertEqual(render("C5_DRYER_DEHUMIDIFY", CHAMBER="A", ENABLE="0"),
                         ["_C5_DRYER_DEHUMIDIFY CHAMBER=A ENABLE=0"])


if __name__ == "__main__":
    unittest.main()
