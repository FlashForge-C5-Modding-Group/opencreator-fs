import pathlib
import re
import textwrap
import unittest

import jinja2

ROOT = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data"
CONFIG = ROOT / "config"
MENUS = CONFIG / "printer.macro.cfg"
SCREENS = (CONFIG / "grumpyscreen.cfg", ROOT / "grumpyscreen" / "grumpyscreen.cfg",
           CONFIG / "happyscreen.cfg", ROOT / "happyscreen" / "happyscreen.cfg")
# Commands that come from Python modules rather than gcode_macro sections, and
# OC_PLUGINS/OC_PLUGIN_MARKET, which oc-plugin sync writes into config/plugins/ on the printer.
NATIVE = {"DOCK_EXISTING_TOOL", "C5_BED_SOAK", "OC_PLUGINS", "OC_PLUGIN_MARKET"}


def all_macros():
    names = set()
    for cfg in CONFIG.rglob("*.cfg"):
        names.update(re.findall(r"(?m)^\[gcode_macro ([^\]]+)\]", cfg.read_text(encoding="utf-8")))
    return names


def macro(name):
    text = MENUS.read_text(encoding="utf-8")
    gcode = text.split("[gcode_macro %s]\n" % name, 1)[1].split("\n[", 1)[0].split("gcode:\n", 1)[1]
    return jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode))


class Raised(Exception):
    pass


def raise_error(msg):
    raise Raised(msg)


def printer(pins=None, state="standby", homed="xyz", saved=None, load_temps=(255., 240., 0., 215.)):
    p = {"print_stats": {"state": state}, "toolhead": {"homed_axes": homed},
         "save_variables": {"variables": saved or {}}}
    for t, temp in enumerate(load_temps):
        p["AFC_extruder extruder%d" % t] = {"load_temp": temp}
    for pin, value in (pins or {}).items():
        p["output_pin " + pin] = {"value": value}
    return p


def run(name, p, **params):
    out = macro(name).render(params=params, printer=p, action_raise_error=raise_error)
    return [l.strip() for l in out.splitlines() if l.strip() and not l.strip().startswith("#")]


class MenusTest(unittest.TestCase):
    def test_macro_file_is_included(self):
        main = (CONFIG / "printer.cfg").read_text(encoding="utf-8")
        self.assertIn("[include printer.macro.cfg]", main)

    def test_every_screen_button_has_a_macro(self):
        known = all_macros() | NATIVE
        for screen in SCREENS:
            buttons = re.findall(r'(?m)^\[macro "([^"]+)"\]', screen.read_text(encoding="utf-8"))
            self.assertTrue(buttons, screen)
            for name in buttons:
                self.assertIn(name, known, "%s: %s" % (screen, name))

    def test_screens_list_the_same_buttons(self):
        lists = [re.findall(r'(?m)^\[macro "([^"]+)"\]', s.read_text(encoding="utf-8")) for s in SCREENS]
        self.assertEqual(lists[0], lists[1])

    def test_every_prompt_button_runs_a_known_command(self):
        known = all_macros() | NATIVE
        text = MENUS.read_text(encoding="utf-8")
        for target in re.findall(r"prompt_(?:footer_)?button [^|]+\|([A-Z0-9_]+)", text):
            self.assertIn(target, known, target)
        for cmd in re.findall(r"_MENU_RUN CMD=([A-Z0-9_]+)", text):
            self.assertIn(cmd, known, cmd)
        for menu in re.findall(r"MENU=([A-Z0-9_]+)", text):
            self.assertIn(menu, known, menu)

    def test_tool_menus_offer_homing(self):
        for name, axes in (("LOAD_MENU", "z"), ("CAL_DOCK_MENU", "z"), ("TOOL_OFFSETS_MENU", "xy")):
            lines = run(name, printer(homed=axes))
            self.assertEqual(len(lines), 1, name)
            self.assertTrue(lines[0].startswith("_MENU_NEED_HOME MENU=%s" % name), lines)
        self.assertEqual(run("LOAD_MENU", printer(homed=""), TEMP="250"), ["_MENU_NEED_HOME MENU=LOAD_MENU TEMP=250"])
        for name in ("LOAD_MENU", "CAL_DOCK_MENU"):
            self.assertIn('RESPOND TYPE=command MSG="action:prompt_show"', run(name, printer()))
        self.assertEqual(run("TOOL_OFFSETS_MENU", printer()), ["C5_CALIBRATE_OFFSETS"])

    def test_home_prompt_reopens_the_menu(self):
        prompt = run("_MENU_NEED_HOME", printer(), MENU="LOAD_MENU", TEMP="250")
        self.assertIn('RESPOND TYPE=command MSG="action:prompt_footer_button Home|'
                      '_MENU_HOME_THEN MENU=LOAD_MENU TEMP=250|primary"', prompt)
        self.assertEqual(run("_MENU_HOME_THEN", printer(), MENU="CAL_DOCK_MENU")[1:], ["G28", "CAL_DOCK_MENU"])
        self.assertEqual(run("_MENU_HOME_THEN", printer(), MENU="LOAD_MENU", TEMP="250")[-1], "LOAD_MENU TEMP=250")

    def test_load_menu_passes_temperature(self):
        lines = run("LOAD_MENU", printer(), TEMP="250")
        self.assertIn('RESPOND TYPE=command MSG="action:prompt_button T2 250°C|_LOAD_PICK T=2 TEMP=250|primary"', lines)
        self.assertIn("C5_LOAD_FILAMENT TOOL=3 TEMP=250", run("_LOAD_PICK", printer(), T="3", TEMP="250"))

    def test_load_menu_uses_each_tools_afc_temperature(self):
        lines = run("LOAD_MENU", printer())
        # T2 has no usable AFC temperature, so it shows C5_LOAD_FILAMENT's 220 fallback
        for t, temp in enumerate((255, 240, 220, 215)):
            self.assertIn('RESPOND TYPE=command MSG="action:prompt_button T%d %d°C|_LOAD_PICK T=%d|primary"'
                          % (t, temp, t), lines)
        self.assertEqual(run("_LOAD_PICK", printer(), T="3"), ['RESPOND TYPE=command MSG="action:prompt_end"',
                                                               "C5_LOAD_FILAMENT TOOL=3"])
        self.assertEqual(run("LOAD_MENU", printer(homed="")), ["_MENU_NEED_HOME MENU=LOAD_MENU"])

    def cold_pull_printer(self, filament=True, mounted=None, **args):
        p = printer(**args)
        p["creator5_toolchanger"] = {"active_tool": mounted}
        for sensor in ("extruder", "extruder1", "extruder2", "extruder3"):
            p["filament_switch_sensor %s_tool_start" % sensor] = {"filament_detected": filament}
        return p

    def test_cold_pull_asks_for_the_tool(self):
        lines = run("C5_COLD_PULL", self.cold_pull_printer())
        self.assertIn('RESPOND TYPE=command MSG="action:prompt_button T3|_C5_COLD_PULL_PICK T=3|primary"', lines)
        self.assertEqual(run("_C5_COLD_PULL_PICK", printer(), T="3")[-1], "C5_COLD_PULL T=3")
        self.assertEqual(run("C5_COLD_PULL", self.cold_pull_printer(homed="xy")),
                         ["_MENU_NEED_HOME MENU=C5_COLD_PULL"])

    def test_cold_pull_temperatures(self):
        for t, hot in (("0", 255.0), ("1", 250), ("2", 250), ("3", 250)):
            lines = run("C5_COLD_PULL", self.cold_pull_printer(mounted=int(t)), T=t)
            self.assertEqual(lines, ["_C5_COLD_PULL_RUN T=%s HOT=%s PULL=90.0" % (t, float(hot))])
        self.assertEqual(run("C5_COLD_PULL", self.cold_pull_printer(), T="1", HOT="280", PULL="100"),
                         ["_C5_COLD_PULL_RUN T=1 HOT=280.0 PULL=100.0"])

    def test_cold_pull_refuses_before_moving(self):
        good = self.cold_pull_printer
        for p, params in (
            (good(state="printing"), {}), (good(state="paused"), {"T": "1"}), (good(homed="xy"), {"T": "1"}),
            (good(filament=False), {"T": "0"}), (good(filament=False), {"T": "1"}), (good(mounted=2), {"T": "1"}),
            (good(), {"T": "4"}), (good(), {"T": "1", "HOT": "400"}), (good(), {"T": "1", "PULL": "200"}),
        ):
            with self.subTest(params=params), self.assertRaises(Raised):
                run("C5_COLD_PULL", p, **params)

    def test_cold_pull_order(self):
        lines = run("_C5_COLD_PULL_RUN", printer(), T="1", HOT="250.0", PULL="90.0")
        order = ["AFC_SELECT_TOOL TOOL=extruder1", "C5_MOVE_TO_PURGE_BUCKET",
                 "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=250.0",
                 "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=248.0", "G1 E40 F180",
                 "_C5_COLD_PULL_OUT T=1 PULL=90.0"]
        self.assertEqual([l for l in lines if l in order], order)
        lines = run("_C5_COLD_PULL_OUT", printer(), T="1", PULL="90.0")
        order = ["SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=90.0",
                 "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=87.0 MAXIMUM=93.0", "M83", "G1 E-20 F300", "G1 E-80 F600"]
        self.assertEqual([l for l in lines if l in order], order)
        self.assertTrue(any("Stuck, try 100°C|_C5_COLD_PULL_OUT T=1 PULL=100.0" in l for l in lines))
        self.assertFalse(any("Stuck" in l for l in run("_C5_COLD_PULL_OUT", printer(), T="1", PULL="150.0")))
        lines = run("_C5_COLD_PULL_DONE", printer(), T="0")
        self.assertLess(lines.index("SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0"), lines.index("AFC_UNSELECT_TOOL"))

    def test_level_save_homes_after_heat_and_soak_right_before_the_mesh(self):
        # Even when already homed: the saved mesh is measured against this zero.
        for homed in ("xyz", ""):
            p = printer(pins={"bed_soak": 0}, homed=homed)
            self.assertEqual(run("LEVEL_SAVE", p, BED="0", MINUTES="0"),
                             ["G28", "BED_MESH_CALIBRATE PROFILE=default", "SAVE_CONFIG"])
            self.assertEqual(run("LEVEL_SAVE", p, BED="60", MINUTES="0"),
                             ["M190 S60.0", "G28", "BED_MESH_CALIBRATE PROFILE=default", "SAVE_CONFIG"])
            self.assertEqual(run("LEVEL_SAVE", p, BED="60", MINUTES="5"),
                             ["M190 S60.0", "C5_MISC_BED_SOAK_ON", "C5_BED_SOAK MINUTES=5.0",
                              "C5_MISC_BED_SOAK_OFF", "G28", "BED_MESH_CALIBRATE PROFILE=default",
                              "SAVE_CONFIG"])

    def test_calibration_menus_refuse_while_printing(self):
        for name in ("SHAPER_MENU", "SHAPER_GRAPH_MENU", "VFA_MENU", "VFA_GRAPH_MENU", "LEVEL_SAVE_MENU",
                     "TOOL_OFFSETS_MENU"):
            with self.assertRaises(Raised):
                run(name, printer(state="printing"))
            if name != "TOOL_OFFSETS_MENU":
                self.assertIn('RESPOND TYPE=command MSG="action:prompt_show"', run(name, printer()), name)


if __name__ == "__main__":
    unittest.main()
