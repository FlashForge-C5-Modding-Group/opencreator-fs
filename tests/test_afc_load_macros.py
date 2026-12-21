import pathlib
import textwrap
import unittest

import jinja2

CONFIG = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "config" / "printer.afc-standalone.cfg"


def render(macro, state="idle", homed="xyz", lanes=(), current=None, **params):
    text = CONFIG.read_text(encoding="utf-8")
    gcode = text.split("[gcode_macro %s]\n" % macro, 1)[1].split("\n[", 1)[0].split("gcode:\n", 1)[1]
    # comments between sections belong to the next macro
    gcode = "\n".join(l for l in gcode.splitlines() if not l.startswith("#"))
    template = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(gcode))
    printer = {"print_stats": {"state": state}, "toolhead": {"homed_axes": homed},
               "AFC": {"current_load": current}}
    printer.update({"AFC_lane " + lane: {} for lane in lanes})
    out = template.render(params=params, printer=printer, rawparams=" ".join("%s=%s" % kv for kv in params.items()),
                          action_respond_info=lambda msg: "")
    return [l.strip() for l in out.splitlines() if l.strip()]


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


class ToolUnloadTest(unittest.TestCase):
    def test_head_lane_is_unloaded_by_hand(self):
        for state in ("idle", "printing", "paused"):
            self.assertEqual(render("TOOL_UNLOAD", state=state, LANE="extruder1"),
                             ["_C5_UNLOAD_PROMPT TOOL=1"])

    def test_current_head_lane_without_lane(self):
        self.assertEqual(render("TOOL_UNLOAD", current="extruder3"), ["_C5_UNLOAD_PROMPT TOOL=3"])
        self.assertEqual(render("TOOL_UNLOAD"), ["_C5_UNLOAD_PROMPT TOOL=?"])

    def test_ace_lane_keeps_afc_unload(self):
        lanes = ("lane1", "lane2", "lane3", "lane4")
        self.assertEqual(render("TOOL_UNLOAD", lanes=lanes, LANE="lane2"), ["_AFC_TOOL_UNLOAD LANE=lane2"])
        self.assertEqual(render("TOOL_UNLOAD", lanes=lanes, current="lane4"), ["_AFC_TOOL_UNLOAD"])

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
