import ast
import pathlib
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.filament.cfg"


def render(macro, printer=None, commands=(), **params):
    text = CONFIG.read_text(encoding="utf-8")
    body = text.split("[gcode_macro %s]\n" % macro, 1)[1].split("\n[", 1)[0]
    head, gcode = body.split("gcode:\n", 1)
    # Klipper hands a macro its own variable_ values by name
    variables = {line.split(":", 1)[0][len("variable_"):]:
                 ast.literal_eval(line.split(":", 1)[1].strip())
                 for line in head.splitlines() if line.startswith("variable_")}
    gcode = "\n".join(l for l in gcode.splitlines() if not l.startswith("#"))
    printer = dict(printer or {})
    printer.setdefault("gcode", {"commands": {c: {} for c in commands}})
    env = jinja2.Environment("{%", "%}", "{", "}")
    out = env.from_string(textwrap.dedent(gcode)).render(params=params, printer=printer, **variables)
    return [l.strip() for l in out.splitlines() if l.strip() and not l.strip().startswith("#")]


def idle(active=None):
    printer = {"print_stats": {"state": "standby"}, "pause_resume": {"is_paused": False},
               "creator5_toolchanger": {"sensor_error": None, "active_tool": active}}
    printer.update({"AFC_extruder extruder%d" % i: {} for i in range(4)})
    return printer


def queue_value(lines):
    line = next(l for l in lines if "VARIABLE=tools" in l)
    return ast.literal_eval(line.split("VALUE=", 1)[1])


class LoadCheckTest(unittest.TestCase):
    def test_prompt_buttons(self):
        text = "\n".join(render("_C5_LOAD_CHECK", TOOL="2", HOTEND="240", LENGTH="20"))
        self.assertIn("prompt_begin Filament loaded?", text)
        self.assertIn("T2 nozzle", text)
        self.assertIn("|_C5_LOAD_AGAIN TOOL=2 HOTEND=240.0 LENGTH=20.0\"", text)
        self.assertIn("|_C5_LOAD_CONFIRMED TOOL=2 HOTEND=240.0 LENGTH=20.0|primary", text)
        self.assertTrue(text.endswith('prompt_show"'))

    def test_again_reheats_purges_and_asks(self):
        lines = render("_C5_LOAD_AGAIN", TOOL="1", HOTEND="240.0", LENGTH="20.0")
        self.assertEqual(lines[1:], [
            "C5_CHECK_LOAD_TOOL T=1",
            "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=240.0",
            "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=238.0",
            "C5_TOOL_PURGE LENGTH=20.0",
            "_C5_LOAD_CHECK TOOL=1 HOTEND=240.0 LENGTH=20.0",
        ])

    def test_confirmed_cools_docks_then_next(self):
        lines = render("_C5_LOAD_CONFIRMED", TOOL="0", HOTEND="220.0", LENGTH="20.0")
        self.assertEqual(lines[1:], [
            "C5_COOL_FOR_DOCK HOTEND=220.0",
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0",
            "AFC_UNSELECT_TOOL",
            "_C5_LOAD_NEXT",
        ])

    def test_confirmed_clears_the_new_filament_mark(self):
        # A tool loaded here gets no extra purge at the next print start
        lines = render("_C5_LOAD_CONFIRMED", commands=("C5_CLEAR_NEED_PURGE",),
                       TOOL="2", HOTEND="240.0", LENGTH="80.0")
        self.assertEqual(lines[1:3], ["C5_CLEAR_NEED_PURGE T=2",
                                      "C5_COOL_FOR_DOCK HOTEND=240.0"])

    def test_paused_feed_clears_the_new_filament_mark(self):
        printer = {"extruder1": {"can_extrude": True},
                   "pause_resume": {"is_paused": True}}
        lines = render("_C5_FEED_ATTACHED_FILAMENT", printer,
                       commands=("C5_CLEAR_NEED_PURGE",),
                       TOOL="1", HOTEND="240.0", LENGTH="20.0")
        self.assertEqual(lines[-2:], [
            "RESTORE_GCODE_STATE NAME=C5_PAUSED_LOAD MOVE=0",
            "C5_CLEAR_NEED_PURGE T=1"])
        # the bucket load clears it at the confirm instead
        printer["pause_resume"]["is_paused"] = False
        printer["heater_bed"] = {"target": 60.0}
        lines = render("_C5_FEED_ATTACHED_FILAMENT", printer,
                       commands=("C5_CLEAR_NEED_PURGE",),
                       TOOL="1", HOTEND="240.0", LENGTH="20.0")
        self.assertNotIn("C5_CLEAR_NEED_PURGE T=1", lines)

    def test_load_without_the_clear_command_still_loads(self):
        lines = render("_C5_LOAD_CONFIRMED", TOOL="2", HOTEND="240.0", LENGTH="80.0")
        self.assertNotIn("C5_CLEAR_NEED_PURGE T=2", lines)
        self.assertEqual(lines[-1], "_C5_LOAD_NEXT")


class LoadQueueTest(unittest.TestCase):
    def test_multi_tool_starts_first_and_queues_rest(self):
        lines = render("C5_LOAD_FILAMENT", idle(active=2), TOOLS="0,2,3", TEMP="220", TEMP3="255", LENGTH="20")
        self.assertEqual(queue_value(lines), [[0, 220.0], [3, 255.0]])
        self.assertEqual(lines[-1], "C5_LOAD_SELECTED_TOOL TOOL=2 TEMP=220.0 LENGTH=20.0")

    def test_single_tool_queues_nothing(self):
        lines = render("C5_LOAD_FILAMENT", idle(), TOOL="1")
        self.assertEqual(queue_value(lines), [])
        self.assertEqual(lines[-1], "C5_LOAD_SELECTED_TOOL TOOL=1 TEMP=220.0 LENGTH=80.0")

    def test_default_length_is_the_auto_load_filament_variable(self):
        # Print start reads the same variable for new filament's purge
        body = CONFIG.read_text(encoding="utf-8").split(
            "[gcode_macro C5_LOAD_FILAMENT]\n", 1)[1].split("gcode:\n", 1)[0]
        self.assertIn("variable_auto_load_filament: 80\n", body)
        lines = render("C5_LOAD_FILAMENT", idle(active=1))
        self.assertEqual(lines[-1], "C5_LOAD_ATTACHED_FILAMENT LENGTH=80.0")
        lines = render("C5_LOAD_FILAMENT", idle(active=1), LENGTH="35")
        self.assertEqual(lines[-1], "C5_LOAD_ATTACHED_FILAMENT LENGTH=35.0")

    def test_next_pops_queue(self):
        printer = {"gcode_macro _C5_LOAD_QUEUE": {"tools": [[0, 220.0], [3, 255.0]], "length": 20.0}}
        lines = render("_C5_LOAD_NEXT", printer)
        self.assertEqual(queue_value(lines), [[3, 255.0]])
        self.assertEqual(lines[-1], "C5_LOAD_SELECTED_TOOL TOOL=0 TEMP=220.0 LENGTH=20.0")

    def test_next_empty_does_nothing(self):
        printer = {"gcode_macro _C5_LOAD_QUEUE": {"tools": [], "length": 20.0}}
        self.assertEqual(render("_C5_LOAD_NEXT", printer), [])

    def test_selected_tool_keeps_queue(self):
        lines = render("C5_LOAD_SELECTED_TOOL", idle(), TOOL="3", TEMP="255", LENGTH="20")
        self.assertTrue(lines[-1].endswith("QUEUED=1"))


if __name__ == "__main__":
    unittest.main()
