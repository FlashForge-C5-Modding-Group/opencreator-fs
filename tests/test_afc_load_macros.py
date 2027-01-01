import pathlib
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.afc-standalone.cfg"
ACE_MACROS = CONFIG.parent / "ace" / "ace-macros.cfg"


def render(macro, state="idle", homed="xyz", lanes=(), current=None, loaded=(), at_switch=False,
           is_paused=False, config=CONFIG, **params):
    text = config.read_text(encoding="utf-8")
    gcode = text.split("[gcode_macro %s]\n" % macro, 1)[1].split("\n[", 1)[0].split("gcode:\n", 1)[1]
    # comments between sections belong to the next macro
    gcode = "\n".join(l for l in gcode.splitlines() if not l.startswith("#"))
    template = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode))
    printer = {"print_stats": {"state": state}, "toolhead": {"homed_axes": homed, "extruder": "extruder1"},
               "pause_resume": {"is_paused": is_paused},
               "creator5_toolchanger": {"active_tool": 1}, "gcode": {"commands": {}},
               "AFC_extruder extruder1": {"tool_start_status": at_switch},
               "AFC": {"current_load": current}}
    printer.update({"AFC_lane " + lane: {"tool_loaded": lane in loaded, "extruder": "extruder1"} for lane in lanes})
    out = template.render(params=params, printer=printer, rawparams=" ".join("%s=%s" % kv for kv in params.items()),
                          action_respond_info=lambda msg: "")
    return [l.strip() for l in out.splitlines() if l.strip() and not l.strip().startswith("#")]


class ToolLoadTest(unittest.TestCase):
    def test_idle_loads_with_c5(self):
        self.assertEqual(render("TOOL_LOAD", LANE="extruder1"), ["_C5_REQUIRE_HOMED", "C5_LOAD_FILAMENT TOOL=1"])

    def test_print_or_pause_stays_afc(self):
        for state in ("printing", "paused"):
            self.assertEqual(render("TOOL_LOAD", state=state, LANE="extruder1"), ["_AFC_TOOL_LOAD LANE=extruder1"])

    def test_bad_lane_stays_afc(self):
        self.assertEqual(render("TOOL_LOAD", LANE="foo"), ["_AFC_TOOL_LOAD LANE=foo"])
        self.assertEqual(render("TOOL_LOAD"), ["_AFC_TOOL_LOAD"])


class ChangeToolTest(unittest.TestCase):
    def test_idle_loads_with_c5(self):
        lines = render("CHANGE_TOOL", LANE="extruder2", NEW_EXTRUDER_TEMP="255", PURGE_LENGTH="20")
        self.assertEqual(lines, ["_C5_REQUIRE_HOMED", "C5_LOAD_FILAMENT TOOL=2 TEMP=255 LENGTH=20"])

    def test_print_stays_afc(self):
        self.assertEqual(render("CHANGE_TOOL", state="printing", LANE="extruder2"), ["_AFC_CHANGE_TOOL LANE=extruder2"])


class AceToolLoadTest(unittest.TestCase):
    def load(self, **params):
        return render("TOOL_LOAD", config=ACE_MACROS, **params)

    def test_ace_lane_is_purged_and_docked_when_idle(self):
        self.assertEqual(self.load(lanes=("lane1",), LANE="lane1"), ["_ACE_AUTOLOAD LANE=lane1"])
        self.assertEqual(self.load(lanes=("lane1",), LANE="lane1", TEMP="230"),
                         ["AFC_SET_SPOOL_TEMP LANE=lane1 EXTRUDER_TEMP=230", "_ACE_AUTOLOAD LANE=lane1"])

    def test_ace_lane_keeps_afc_load_in_print_or_pause_or_when_loaded(self):
        for busy in ({"state": "printing"}, {"state": "paused"}, {"is_paused": True}, {"loaded": ("lane1",)}):
            self.assertEqual(self.load(lanes=("lane1",), LANE="lane1", **busy), ["_AFC_TOOL_LOAD LANE=lane1"])

    def test_heads_without_ace_lane_are_unchanged(self):
        self.assertEqual(self.load(lanes=("extruder0",), LANE="extruder0"), ["_AFC_TOOL_LOAD LANE=extruder0"])
        self.assertEqual(self.load(lanes=("extruder1",), LANE="extruder1"),
                         ["_C5_REQUIRE_HOMED", "C5_LOAD_FILAMENT TOOL=1"])

    def test_purge_only_after_a_good_load(self):
        for loaded, purge in ((("lane1",), ["C5_TOOL_PURGE KEEP_Z=1"]), ((), [])):
            self.assertEqual(render("_ACE_PURGE", config=ACE_MACROS, lanes=("lane1",), loaded=loaded, LANE="lane1"),
                             purge)

    def test_autoload_does_not_call_itself(self):
        self.assertEqual(render("_ACE_AUTOLOAD", config=ACE_MACROS, LANE="lane1"),
                         ["_AFC_TOOL_LOAD LANE=lane1", "_ACE_PURGE LANE=lane1", "_ACE_AUTOLOAD_DOCK"])


class ToolUnloadTest(unittest.TestCase):
    def test_head_lane_is_unloaded_by_hand(self):
        for state in ("idle", "printing", "paused"):
            self.assertEqual(render("TOOL_UNLOAD", state=state, LANE="extruder1"),
                             ["_C5_UNLOAD_PROMPT TOOL=1"])

    def test_current_head_lane_without_lane(self):
        self.assertEqual(render("TOOL_UNLOAD", current="extruder3"), ["_C5_UNLOAD_PROMPT TOOL=3"])
        self.assertEqual(render("TOOL_UNLOAD"), ["_C5_UNLOAD_PROMPT TOOL=?"])

    def test_ace_lane_keeps_afc_unload(self):
        # nothing loaded: nothing to dock after
        lanes = ("lane1", "lane2", "lane3", "lane4")
        self.assertEqual(render("TOOL_UNLOAD", lanes=lanes, LANE="lane2"), ["_AFC_TOOL_UNLOAD LANE=lane2"])
        self.assertEqual(render("TOOL_UNLOAD", lanes=lanes, current="lane4"), ["_AFC_TOOL_UNLOAD"])

    def test_ace_lane_docks_after_unload_when_idle(self):
        for state in ("standby", "complete", "cancelled", "error"):
            self.assertEqual(render("TOOL_UNLOAD", state=state, lanes=("lane2",), loaded=("lane2",), LANE="lane2"),
                             ["_AFC_TOOL_UNLOAD LANE=lane2", "_DOCK_AFTER_UNLOAD LANE=lane2"])
        self.assertEqual(render("TOOL_UNLOAD", lanes=("lane2",), loaded=("lane2",), current="lane2"),
                         ["_AFC_TOOL_UNLOAD", "_DOCK_AFTER_UNLOAD LANE=lane2"])

    def test_ace_lane_stays_mounted_in_print_or_pause(self):
        for busy in ({"state": "printing"}, {"state": "paused"}, {"is_paused": True}):
            self.assertEqual(render("TOOL_UNLOAD", lanes=("lane2",), loaded=("lane2",), LANE="lane2", **busy),
                             ["_AFC_TOOL_UNLOAD LANE=lane2"])

    def test_head_without_ace_lane_is_not_docked(self):
        # AFC also lists such a head as a lane, named after its AFC_extruder
        self.assertEqual(render("TOOL_UNLOAD", lanes=("extruder1",), loaded=("extruder1",), LANE="extruder1"),
                         ["_AFC_TOOL_UNLOAD LANE=extruder1"])

    def test_dock_after_good_unload_with_heater_off(self):
        self.assertEqual(render("_DOCK_AFTER_UNLOAD", lanes=("lane2",), LANE="lane2"),
                         ["SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=0", "AFC_UNSELECT_TOOL"])

    def test_no_dock_after_failed_unload(self):
        for failed in ({"loaded": ("lane2",)}, {"at_switch": True}, {"loaded": ("lane2",), "at_switch": True}):
            self.assertEqual(render("_DOCK_AFTER_UNLOAD", lanes=("lane2",), LANE="lane2", **failed), [])

    def test_prompt_says_cut_and_pull(self):
        text = "\n".join(render("_C5_UNLOAD_PROMPT", TOOL="1"))
        self.assertIn("prompt_begin Unload T1", text)
        self.assertIn("Cut the filament where it enters T1, then pull it back out", text)
        self.assertIn("Close|_C5_UNLOAD_CLOSE", text)


class RequireHomedTest(unittest.TestCase):
    def test_homed_does_nothing(self):
        self.assertEqual(render("_C5_REQUIRE_HOMED", homed="xyz"), [])

    def test_unhomed_prompts_then_aborts(self):
        for homed in ("", "x", "y", "z"):
            self.assertEqual(render("_C5_REQUIRE_HOMED", homed=homed), ["_C5_HOME_PROMPT", "_C5_HOME_ABORT"])

    def test_prompt_buttons(self):
        text = "\n".join(render("_C5_HOME_PROMPT"))
        self.assertIn("prompt_begin Home required", text)
        self.assertIn("Home now|_C5_HOME_GO", text)
        self.assertIn("prompt_show", text)

    def test_home_go(self):
        self.assertEqual(render("_C5_HOME_GO")[-1], "G28")


if __name__ == "__main__":
    unittest.main()
