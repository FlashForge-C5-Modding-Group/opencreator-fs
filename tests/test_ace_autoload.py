import pathlib
import textwrap
import unittest

import jinja2


CONFIG = (pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" /
          "config" / "ace" / "ace-macros.cfg")


def render(macro, printer, params):
    text = CONFIG.read_text(encoding="utf-8")
    section = text.split("[gcode_macro %s]\n" % macro, 1)[1].split("\n[", 1)[0]
    gcode = section.split("gcode:\n", 1)[1]
    template = jinja2.Environment(
        "{%", "%}", "{", "}", undefined=jinja2.StrictUndefined
    ).from_string(textwrap.dedent(gcode))
    messages = []

    def raise_error(message):
        raise ValueError(message)

    output = template.render(
        printer=printer, params=params,
        rawparams=" ".join("%s=%s" % item for item in params.items()),
        action_raise_error=raise_error,
        action_respond_info=lambda message: messages.append(message) or "")
    lines = [line.strip() for line in output.splitlines()
             if line.strip() and not line.strip().startswith("#")]
    return lines, messages


def render_purge(tool=2, commands=("C5_CLEAR_NEED_PURGE",), loaded=True):
    printer = {
        "AFC_lane lane3": {"tool_loaded": loaded},
        "creator5_toolchanger": {"active_tool": tool},
        "gcode": {"commands": {name: {} for name in commands}},
    }
    return render("_ACE_PURGE", printer, {"LANE": "lane3"})[0]


def render_switch(saved=None, **params):
    printer = {}
    if saved is not None:
        variables = {} if saved == "absent" else {"c5_afc_autoload": saved}
        printer["save_variables"] = {"variables": variables}
    return render("AFC_AUTOLOAD", printer, params)


class AcePurgeTests(unittest.TestCase):
    def test_the_load_purge_clears_the_new_filament_mark(self):
        lines = render_purge()
        self.assertLess(lines.index("C5_TOOL_PURGE KEEP_Z=1"),
                        lines.index("C5_CLEAR_NEED_PURGE T=2"))

    def test_an_older_kalico_without_the_command_still_purges(self):
        lines = render_purge(commands=())
        self.assertIn("C5_TOOL_PURGE KEEP_Z=1", lines)
        self.assertFalse(any("C5_CLEAR_NEED_PURGE" in line for line in lines))

    def test_a_failed_load_keeps_the_mark_and_is_not_purged(self):
        self.assertEqual(render_purge(loaded=False), [])


class AfcAutoloadSwitchTests(unittest.TestCase):
    def test_no_parameter_only_reports(self):
        for saved, state in ((1, "ON"), (0, "OFF"), ("absent", "ON"),
                             (None, "ON")):
            with self.subTest(saved=saved):
                lines, messages = render_switch(saved=saved)
                self.assertEqual(lines, [])
                self.assertEqual(
                    messages, ["ACE auto-load at print start: %s" % state])

    def test_enable_saves_the_new_state_and_reports_it(self):
        for enable, state in (("0", "OFF"), ("1", "ON")):
            with self.subTest(enable=enable):
                lines, messages = render_switch(saved=1 - int(enable),
                                                ENABLE=enable)
                self.assertEqual(
                    lines, ["SAVE_VARIABLE VARIABLE=c5_afc_autoload VALUE=%s"
                            % enable])
                self.assertEqual(
                    messages, ["ACE auto-load at print start: %s" % state])

    def test_a_bad_value_is_refused_without_saving(self):
        for enable in ("", "2", "on", "yes"):
            with self.subTest(enable=enable):
                with self.assertRaisesRegex(ValueError, "ENABLE=0 or ENABLE=1"):
                    render_switch(saved=1, ENABLE=enable)


if __name__ == "__main__":
    unittest.main()
