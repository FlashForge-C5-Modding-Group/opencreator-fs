"""A runout switch purges and wipes the new tool before it goes back to the print.

_OC_RUNOUT_SWITCH names the tool it switches to (C5_FILAMENT_RUNOUT's
purge_tool); C5_RUNOUT_SWITCH picks it up through AFC's custom_tool_swap,
_OC_TOOL_SWAP, which runs _OC_RUNOUT_PURGE for that pickup only.
"""
import ast
import shlex
import textwrap
import unittest

import jinja2

from tests.test_mpc_macros import CONFIG_DIR, RaisedError, section, variables
from tests.test_print_start_filament import StopMacroMachine, macro_template

FILAMENT_CONFIG = CONFIG_DIR / "printer.filament.cfg"
CREATOR5_CONFIG = CONFIG_DIR / "printer.creator5.cfg"
MAINSAIL_CONFIG = CONFIG_DIR / "mainsail.cfg"

MACRO_FILES = {
    "C5_FILAMENT_RUNOUT": FILAMENT_CONFIG,
    "_OC_RUNOUT_SWITCH": FILAMENT_CONFIG,
    "_OC_RUNOUT_PURGE": FILAMENT_CONFIG,
    "_OC_TOOL_SWAP": CREATOR5_CONFIG,
    "RESUME": MAINSAIL_CONFIG,
}

RESUME_PURGE_LENGTH = variables(
    section(MAINSAIL_CONFIG, "gcode_macro RESUME"))["purge_length"]


def macro_variables(name):
    return variables(section(MACRO_FILES[name], "gcode_macro %s" % name))


def render(name, printer, params):
    body = section(MACRO_FILES[name], "gcode_macro %s" % name)
    gcode = textwrap.dedent(body.split("gcode:\n", 1)[1])
    template = jinja2.Environment(
        "{%", "%}", "{", "}", undefined=jinja2.StrictUndefined
    ).from_string(gcode)
    def fail(message):
        raise RaisedError(message)

    out = template.render(printer=printer, params=params, rawparams="",
                          action_raise_error=fail, **variables(body))
    return [line.strip() for line in out.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def printer_state(macros, state="paused", armed=0, fan=0.5, hot=True):
    printer = {
        "gcode_macro %s" % name: dict(values) for name, values in macros.items()}
    printer.update({
        "print_stats": {"state": state},
        "fan_generic fanM106": {"speed": fan},
        "creator5_toolchanger": {"prep_approach_x": 250.,
                                 "prep_approach_y": 250.,
                                 "purge_retract": 5., "travel_speed": 600.},
        "toolhead": {"position": {"z": 10.}, "axis_maximum": {"z": 300.}},
    })
    printer["gcode_macro _OC_NOTOWER"] = {"armed": armed}
    # Hot: at the print temperature the switch waited for. Cold: docked at
    # print start's 100 C idle temperature. can_extrude is always true
    # (min_extrude_temp: -200), so it tells them apart for nothing.
    for index in range(4):
        printer["extruder" if index == 0 else "extruder%d" % index] = {
            "target": 220. if hot else 100.,
            "temperature": 219.6 if hot else 100.,
            "can_extrude": True}
    return printer


class Klippy:
    """Runs the macros in order, as Klipper would: each one renders when it
    runs, so it sees the variables the commands before it set. C5_RUNOUT_SWITCH
    stands in for Kalico's switch, which picks TO up with AFC's custom_tool_swap.
    """

    def __init__(self, state="paused", armed=0, switch_picks_up=True,
                 switch_raises=False):
        self.macros = {name: macro_variables(name) for name in (
            "C5_FILAMENT_RUNOUT", "_OC_RUNOUT_SWITCH", "_OC_RUNOUT_PURGE",
            "_OC_TOOL_SWAP", "RESUME")}
        self.state = state
        self.armed = armed
        self.hot = True
        self.switch_picks_up = switch_picks_up
        self.switch_raises = switch_raises
        self.log = []

    @property
    def purge_tool(self):
        return self.macros["C5_FILAMENT_RUNOUT"]["purge_tool"]

    def run(self, line):
        command, *args = shlex.split(line)
        params = dict(arg.split("=", 1) for arg in args if "=" in arg)
        if command == "SET_GCODE_VARIABLE":
            self.macros[params["MACRO"]][params["VARIABLE"].lower()] = ast.literal_eval(
                params["VALUE"])
        elif command in self.macros:
            self.log.append(line)
            printer = printer_state(self.macros, self.state, self.armed,
                                    hot=self.hot)
            for inner in render(command, printer, params):
                self.run(inner)
        elif command == "C5_RUNOUT_SWITCH":
            self.log.append(line)
            if self.switch_raises:
                raise RuntimeError("The print is not stopped for a runout")
            if self.switch_picks_up:
                self.run("_OC_TOOL_SWAP T=%s" % params["TO"])
        else:
            self.log.append(line)


class RunoutPurgeFlagTests(unittest.TestCase):
    def test_no_switch_is_under_way_at_startup(self):
        self.assertEqual(macro_variables("C5_FILAMENT_RUNOUT")["purge_tool"], -1)

    def test_every_runout_clears_a_flag_left_by_an_earlier_one(self):
        clear = ("SET_GCODE_VARIABLE MACRO=C5_FILAMENT_RUNOUT "
                 "VARIABLE=purge_tool VALUE=-1")
        for params, then in (({"TOOL": "1", "TO": "2"}, "_OC_RUNOUT_SWITCH TO=2"),
                             ({"TOOL": "1"}, "_OC_RUNOUT_PROMPT")):
            with self.subTest(params=params):
                printer = printer_state(
                    {"C5_FILAMENT_RUNOUT": {"purge_tool": 3}})
                out = render("C5_FILAMENT_RUNOUT", printer, params)
                self.assertLess(out.index(clear), out.index(then))

    def test_switch_names_the_new_tool_only_while_it_runs(self):
        for temp in (220., 0.):
            with self.subTest(temp=temp):
                printer = printer_state({"C5_FILAMENT_RUNOUT": {
                    "tool": 1, "temp": temp, "purge_tool": -1}})
                out = render("_OC_RUNOUT_SWITCH", printer, {"TO": "2"})
                switch = next(i for i, line in enumerate(out)
                              if line.startswith("C5_RUNOUT_SWITCH "))
                base = "SET_GCODE_VARIABLE MACRO=C5_FILAMENT_RUNOUT VARIABLE=purge_tool "
                self.assertEqual(out[switch - 1], base + "VALUE=2")
                self.assertEqual(out[switch + 1], base + "VALUE=-1")
                self.assertEqual(out[-1], base + "VALUE=-1")

    def test_switch_passes_the_same_whole_tool_number_it_flags(self):
        printer = printer_state({"C5_FILAMENT_RUNOUT": {
            "tool": 1, "temp": 220., "purge_tool": -1}})
        out = render("_OC_RUNOUT_SWITCH", printer, {"TO": "2.0"})
        self.assertIn("SET_GCODE_VARIABLE MACRO=C5_FILAMENT_RUNOUT "
                      "VARIABLE=purge_tool VALUE=2", out)
        self.assertIn("C5_RUNOUT_SWITCH TOOL=1 TO=2 TEMP=220.0", out)

    def test_switch_refuses_a_missing_or_bad_tool_number(self):
        printer = printer_state({"C5_FILAMENT_RUNOUT": {
            "tool": 1, "temp": 220., "purge_tool": -1}})
        for params in ({}, {"TO": "x"}, {"TO": "4"}, {"TO": "-1"}):
            with self.subTest(params=params):
                with self.assertRaises(RaisedError):
                    render("_OC_RUNOUT_SWITCH", printer, params)

    def test_switch_without_a_print_temperature_flags_nothing(self):
        # It reports the error and never starts the switch
        for temp in (40., 149.9, 320.1):
            with self.subTest(temp=temp):
                printer = printer_state({"C5_FILAMENT_RUNOUT": {
                    "tool": 1, "temp": temp, "purge_tool": -1}})
                out = render("_OC_RUNOUT_SWITCH", printer, {"TO": "2"})
                self.assertFalse([line for line in out
                                  if line.startswith(("C5_RUNOUT_SWITCH",
                                                      "SET_GCODE_VARIABLE"))])
                self.assertTrue(any("no print temperature to switch at" in line
                                    for line in out))

    def test_switch_to_the_run_out_tool_itself_flags_nothing(self):
        # C5_RUNOUT_SWITCH refuses it (a multiplexed head's runout lane on
        # the same head); no flag is left behind for a later pickup
        printer = printer_state({"C5_FILAMENT_RUNOUT": {
            "tool": 1, "temp": 220., "purge_tool": -1}})
        out = render("_OC_RUNOUT_SWITCH", printer, {"TO": "1"})
        self.assertNotIn("SET_GCODE_VARIABLE MACRO=C5_FILAMENT_RUNOUT "
                         "VARIABLE=purge_tool VALUE=1", out)
        self.assertIn("C5_RUNOUT_SWITCH TOOL=1 TO=1 TEMP=220.0", out)

    def test_print_start_clears_a_flag_left_by_an_earlier_print(self):
        out = macro_template(CREATOR5_CONFIG, "C5_PRINT_START").render(
            printer={}, params={"TOOL": "0"}, rawparams="")
        self.assertIn("SET_GCODE_VARIABLE MACRO=C5_FILAMENT_RUNOUT "
                      "VARIABLE=purge_tool VALUE=-1", out)

    def test_print_stop_clears_the_flag(self):
        machine = StopMacroMachine(attached=0)
        machine.execute("C5_PRINT_STOP")
        self.assertEqual(
            machine.variables[("C5_FILAMENT_RUNOUT", "purge_tool")], "-1")


class RunoutPurgeMacroTests(unittest.TestCase):
    def purge(self, fan=0.5):
        printer = printer_state({"RESUME": macro_variables("RESUME")}, fan=fan)
        return render("_OC_RUNOUT_PURGE", printer, {})

    def test_purges_resumes_length_wipes_leaves_and_primes_like_resume(self):
        self.assertEqual(RESUME_PURGE_LENGTH, 20)
        self.assertEqual(self.purge(), [
            "C5_TOOL_PURGE KEEP_Z=1 LENGTH=20.0",
            "_C5_RESUME_FAN_BLAST",
            "C5_LEAVE_PURGE_BUCKET",
            "SAVE_GCODE_STATE NAME=OC_RUNOUT_PURGE",
            "G90",
            "G1 X250.000 Y250.000 F36000.0",
            "M83",
            "G1 E5.0 F300",
            "RESTORE_GCODE_STATE NAME=OC_RUNOUT_PURGE MOVE=0",
            "SET_FAN_SPEED FAN=fanM106 SPEED=0.5",
        ])

    def test_never_moves_z_and_leaves_the_return_to_afc(self):
        out = self.purge()
        self.assertFalse([line for line in out if line.startswith("G1") and "Z" in line])
        for command in ("PAUSE", "RESUME", "RESUME_BASE", "G28", "C5_AUTO_NOZZLE_Z"):
            self.assertNotIn(command, [line.split()[0] for line in out])

    def test_part_fan_goes_back_to_the_print_speed_last(self):
        for fan in (0.0, 0.35, 1.0):
            with self.subTest(fan=fan):
                self.assertEqual(self.purge(fan)[-1],
                                 "SET_FAN_SPEED FAN=fanM106 SPEED=%s" % fan)


class RunoutSwitchSequenceTests(unittest.TestCase):
    def test_automatic_switch_purges_the_new_tool_once_then_clears(self):
        for state in ("paused", "printing"):
            for armed in (0, 1):
                with self.subTest(state=state, armed=armed):
                    klippy = Klippy(state=state, armed=armed)
                    klippy.macros["C5_FILAMENT_RUNOUT"].update(tool=1, temp=220.)
                    klippy.run("_OC_RUNOUT_SWITCH TO=2")
                    log = klippy.log
                    self.assertEqual(
                        [line for line in log if line.startswith("C5_TOOL_PURGE")],
                        ["C5_TOOL_PURGE KEEP_Z=1 LENGTH=20.0"])
                    self.assertNotIn("_OC_NOTOWER_PURGE T=2", log)
                    order = [log.index(line) for line in (
                        "C5_RUNOUT_SWITCH TOOL=1 TO=2 TEMP=220.0",
                        "C5_TOOL_SELECT T=2",
                        "C5_TOOL_PURGE KEEP_Z=1 LENGTH=20.0",
                        "G1 E5.0 F300")]
                    self.assertEqual(order, sorted(order))
                    self.assertEqual(klippy.purge_tool, -1)

    def test_switch_to_t0_reads_its_heater_as_extruder(self):
        klippy = Klippy()
        klippy.macros["C5_FILAMENT_RUNOUT"].update(tool=3, temp=220.)
        klippy.run("_OC_RUNOUT_SWITCH TO=0")
        self.assertIn("C5_TOOL_SELECT T=0", klippy.log)
        self.assertIn("C5_TOOL_PURGE KEEP_Z=1 LENGTH=20.0", klippy.log)
        self.assertEqual(klippy.purge_tool, -1)

    def test_later_tool_changes_in_the_print_are_not_runout_purges(self):
        klippy = Klippy(state="paused")
        klippy.macros["C5_FILAMENT_RUNOUT"].update(tool=1, temp=220.)
        klippy.run("_OC_RUNOUT_SWITCH TO=2")
        klippy.log.clear()
        klippy.state = "printing"
        klippy.run("_OC_TOOL_SWAP T=2")
        self.assertEqual(klippy.log, ["_OC_TOOL_SWAP T=2", "C5_TOOL_SELECT T=2"])

    def test_switch_without_a_pickup_still_clears_the_flag(self):
        # A failed change is reported by AFC without raising
        klippy = Klippy(switch_picks_up=False)
        klippy.macros["C5_FILAMENT_RUNOUT"].update(tool=1, temp=220.)
        klippy.run("_OC_RUNOUT_SWITCH TO=2")
        self.assertNotIn("_OC_RUNOUT_PURGE", klippy.log)
        self.assertEqual(klippy.purge_tool, -1)

    def refused_switch(self):
        # e.g. no AFC lane for the tool when ACE lanes replace it
        klippy = Klippy(switch_raises=True)
        klippy.macros["C5_FILAMENT_RUNOUT"].update(tool=1, temp=220.)
        with self.assertRaises(RuntimeError):
            klippy.run("_OC_RUNOUT_SWITCH TO=2")
        self.assertEqual(klippy.purge_tool, 2)
        klippy.switch_raises = False
        klippy.log.clear()
        return klippy

    def test_a_refused_switch_is_cleared_by_the_next_runout(self):
        klippy = self.refused_switch()
        klippy.run("C5_FILAMENT_RUNOUT TOOL=2")
        self.assertEqual(klippy.purge_tool, -1)

    def test_a_refused_switchs_flag_never_purges_a_later_pickup(self):
        # The next pickup uses the flag up. Another tool, or the named tool
        # cold (e.g. a select before heating, where a purge would fail): no
        # purge. Either way the pickup after it is ordinary.
        for tool, hot in ((3, True), (3, False), (2, False)):
            with self.subTest(tool=tool, hot=hot):
                klippy = self.refused_switch()
                klippy.hot = hot
                for _ in range(2):
                    klippy.log.clear()
                    klippy.run("_OC_TOOL_SWAP T=%d" % tool)
                    self.assertEqual(klippy.log, [
                        "_OC_TOOL_SWAP T=%d" % tool, "C5_TOOL_SELECT T=%d" % tool])
                    self.assertEqual(klippy.purge_tool, -1)

    def test_a_refused_switchs_flag_purges_a_hot_named_tool_only_once(self):
        # Picking the same tool up by hand while still paused and hot: one
        # harmless purge at the bucket, Z untouched, then nothing more
        klippy = self.refused_switch()
        klippy.run("_OC_TOOL_SWAP T=2")
        self.assertIn("C5_TOOL_PURGE KEEP_Z=1 LENGTH=20.0", klippy.log)
        klippy.log.clear()
        klippy.run("_OC_TOOL_SWAP T=2")
        self.assertEqual(klippy.log, ["_OC_TOOL_SWAP T=2", "C5_TOOL_SELECT T=2"])


if __name__ == "__main__":
    unittest.main()
