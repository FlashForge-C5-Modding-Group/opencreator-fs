import ast
import functools
import pathlib
import re
import shlex
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.misc.cfg"
TEXT = CONFIG.read_text(encoding="utf-8")
MACROS = ("_NOZZLE_HOURS", "C5_MAINTENANCE", "_C5_MAINTENANCE_CHECK", "_C5_MAINTENANCE_DONE")


class Raised(Exception):
    pass


def raise_error(msg):
    raise Raised(msg)


def section(name):
    return TEXT.split("[%s]\n" % name, 1)[1].split("\n[", 1)[0]


@functools.lru_cache(maxsize=None)
def template(name):
    gcode = section(name).split("gcode:\n", 1)[1]
    return jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode))


class Printer:
    """Runs the real macros, each rendered only when it is reached, as Klipper does."""

    def __init__(self, saved=0):
        self.saved = {"c5_maintenance_seconds": saved}
        self.state = "standby"
        self.prompts = 0
        self.restart()

    def restart(self):
        self.vars = {m: {k: ast.literal_eval(v) for k, v in
                         re.findall(r"(?m)^variable_(\w+): (.+)$", section("gcode_macro " + m))} for m in MACROS}

    def run(self, name):
        printer = {"save_variables": {"variables": self.saved}, "print_stats": {"state": self.state},
                   "toolhead": {"extruder": "extruder1"}}
        printer.update(("gcode_macro " + m, v) for m, v in self.vars.items())
        out = template(name).render(printer=printer, action_raise_error=raise_error)
        for line in filter(None, map(str.strip, out.splitlines())):
            if line.startswith("#"):
                continue
            cmd, *args = shlex.split(line)
            args = dict(a.split("=", 1) for a in args)
            if cmd == "SAVE_VARIABLE":
                assert self.state != "printing", "saved during a print"
                self.saved[args["VARIABLE"]] = ast.literal_eval(args["VALUE"])
            elif cmd == "SET_GCODE_VARIABLE":
                self.vars[args["MACRO"]][args["VARIABLE"]] = ast.literal_eval(args["VALUE"])
            elif cmd in MACROS:
                self.run("gcode_macro " + cmd)
            elif cmd == "RESPOND":
                self.prompts += args["MSG"] == "action:prompt_show"

    def ticks(self, state, count=1):
        self.state = state
        for _ in range(count):
            self.run("delayed_gcode _NOZZLE_HOURS_TICK")

    def print_hours(self, hours):
        self.ticks("printing", hours * 60)
        self.ticks("complete")

    def done(self):
        self.run("gcode_macro _C5_MAINTENANCE_DONE")


class MaintenanceTest(unittest.TestCase):
    def test_reminds_once_at_100_hours_then_after_10_more(self):
        p = Printer()
        p.print_hours(99)
        self.assertEqual(p.prompts, 0)
        p.print_hours(1)
        self.assertEqual(p.prompts, 1)
        p.ticks("complete", 5)
        p.print_hours(9)
        self.assertEqual(p.prompts, 1)
        p.print_hours(1)
        self.assertEqual(p.prompts, 2)

    def test_done_starts_the_next_100_hours(self):
        p = Printer()
        p.print_hours(105)
        p.done()
        p.print_hours(99)
        self.assertEqual(p.prompts, 1)
        p.print_hours(1)
        self.assertEqual(p.prompts, 2)

    def test_waits_for_the_end_of_a_paused_print(self):
        p = Printer(100 * 3600)
        p.ticks("printing")
        p.ticks("paused", 3)
        self.assertEqual(p.prompts, 0)
        p.ticks("cancelled")
        self.assertEqual(p.prompts, 1)

    def test_silent_at_startup_and_back_after_the_next_print(self):
        p = Printer()
        p.print_hours(100)
        p.restart()
        p.ticks("standby", 3)
        self.assertEqual(p.prompts, 1)
        p.print_hours(1)
        self.assertEqual(p.prompts, 2)

    def test_done_before_the_tick_drops_the_finished_print(self):
        p = Printer(100 * 3600)
        p.ticks("printing", 120)
        p.state = "complete"
        p.done()
        p.ticks("complete")
        self.assertEqual(p.saved["c5_maintenance_seconds"], 0)
        self.assertEqual(p.prompts, 0)

    def test_done_is_refused_while_printing(self):
        p = Printer(100 * 3600)
        p.ticks("printing")
        self.assertRaises(Raised, p.done)

    def test_zero_turns_it_off(self):
        p = Printer(500 * 3600)
        p.vars["C5_MAINTENANCE"]["every"] = 0
        p.print_hours(1)
        self.assertEqual(p.prompts, 0)


if __name__ == "__main__":
    unittest.main()
