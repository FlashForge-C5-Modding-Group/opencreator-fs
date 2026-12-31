import json
import os
import pathlib
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "fs" / "usr" / "data" / "opencreator" / "plugin-manager"))
import oc_config as cs  # noqa: E402

TOOL = "# Tool changes\n[creator5_toolchanger]\ntravel_speed: 600\npurge_length: 50\n\n[gcode_macro T0]\ngcode:\n  C5_T0\n"
BASE = {"printer": "[mcu]\nserial: /dev/ttyS2\nbaud: 1\n\n[fan]\nmax_power: 1\n",
        "sbc": "[mcu]\nserial: /dev/ttyGS0\nbaud: 1\n\n[fan]\nmax_power: 1\n"}
MAIN = "[include printer.base.cfg]\n\n[printer]\nmax_velocity: 600\n"
SAVED = cs.SAVED + " ---->\n#*#\n#*# [bed_mesh default]\n#*# version = 1\n"


class ConfigSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = mock.patch.dict(os.environ, {"OC_OFFSETS_DIR": str(self.tmp / "offsets")})
        env.start()
        self.addCleanup(env.stop)
        (self.tmp / "offsets").mkdir()
        self.printer, self.sbc = self.side("printer"), self.side("sbc")

    def side(self, host):
        t = self.tmp / host
        (t / "plugins").mkdir(parents=True)
        p = types.SimpleNamespace(host=host, config=str(t / "config"), plugins=str(t / "plugins"))
        for rel, text in (("printer.cfg", MAIN), ("printer.base.cfg", BASE[host]), ("printer.tool.cfg", TOOL)):
            self.put(p, rel, text, template=True)
        return p

    def put(self, p, rel, text, template=False):
        for folder in ("", ".opencreator-updater/base/")[:2 if template else 1]:
            path = pathlib.Path(p.config) / (folder + rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def get(self, p, rel):
        return (pathlib.Path(p.config) / rel).read_text()

    def send(self, sure=False):
        return cs.apply(self.printer, json.loads(json.dumps(cs.gather(self.sbc))), sure)

    def test_changes_and_calibrations_go_over_and_back(self):
        self.put(self.sbc, "printer.cfg", "[include mine.cfg]\n" + MAIN + "\n" + SAVED)
        self.put(self.sbc, "printer.tool.cfg", TOOL.replace("600", "450"))
        self.put(self.sbc, "mine.cfg", "[gcode_macro MINE]\ngcode:\n  M117 hi\n")
        self.put(self.sbc, "c5_misc_variables.cfg", "[Variables]\nbed_soak = 1\n")
        got = self.send()
        self.assertEqual(got["changed"], ["c5_misc_variables.cfg", "mine.cfg", "printer.cfg", "printer.tool.cfg"])
        self.assertEqual(self.get(self.printer, "printer.tool.cfg"), TOOL.replace("600", "450"))
        self.assertIn("[include mine.cfg]", self.get(self.printer, "printer.cfg"))
        self.assertTrue(self.get(self.printer, "printer.cfg").endswith(SAVED))
        self.assertIn("ttyS2", self.get(self.printer, "printer.base.cfg"))
        self.assertEqual(self.send()["changed"], [])
        self.assertEqual(cs.apply(self.sbc, cs.gather(self.printer), True)["changed"], [])
        # and when it is put back
        self.put(self.sbc, "printer.tool.cfg", TOOL)
        self.assertEqual(self.send()["changed"], ["printer.tool.cfg"])
        self.assertEqual(self.get(self.printer, "printer.tool.cfg"), TOOL)

    def test_what_belongs_to_a_machine_stays(self):
        self.put(self.sbc, "printer.base.cfg", BASE["sbc"].replace("ttyGS0", "ttyGS9").replace("power: 1", "power: 0.5"))
        self.put(self.sbc, "usb.cfg", "[mcu usb]\nserial: /dev/serial/by-id/x\n")
        got = self.send()
        self.assertEqual(self.get(self.printer, "printer.base.cfg"), BASE["printer"].replace("power: 1", "power: 0.5"))
        self.assertEqual(got["left"], ["printer.base.cfg [mcu]", "usb.cfg"])
        self.assertFalse((pathlib.Path(self.printer.config) / "usb.cfg").exists())

    def test_an_option_goes_into_a_section_that_differs(self):
        # the SBC's section has another serial port, only the baud rate was changed
        self.put(self.sbc, "printer.base.cfg", BASE["sbc"].replace("baud: 1", "baud: 2"))
        self.send()
        self.assertEqual(self.get(self.printer, "printer.base.cfg"), BASE["printer"].replace("baud: 1", "baud: 2"))

    def test_changes_the_other_machine_cannot_know_stay(self):
        only_here = BASE["printer"] + "\n[c5_mcu_flash]\ntries: 3\n"
        self.put(self.printer, "printer.base.cfg", only_here, template=True)
        changed = only_here.replace("tries: 3", "tries: 5").replace("ttyS2", "ttyS9")
        self.put(self.printer, "printer.base.cfg", changed)
        self.assertEqual(self.send(sure=True)["changed"], [])       # untouched on the SBC
        self.put(self.sbc, "printer.base.cfg", BASE["sbc"].replace("power: 1", "power: 0.5"))
        self.send(sure=True)
        self.assertEqual(self.get(self.printer, "printer.base.cfg"), changed.replace("power: 1", "power: 0.5"))

    def test_a_newer_template_there_is_kept(self):
        newer = TOOL.replace("purge_length: 50", "purge_length: 60\nnew_option: 1")
        self.put(self.printer, "printer.tool.cfg", newer, template=True)
        self.put(self.sbc, "printer.tool.cfg", TOOL.replace("600", "450"))
        self.send()
        self.assertEqual(self.get(self.printer, "printer.tool.cfg"), newer.replace("600", "450"))

    def test_the_first_time_it_asks_before_replacing_settings(self):
        self.put(self.printer, "printer.cfg", MAIN + "\n" + SAVED)
        self.assertEqual(self.send(), {"ask": ["printer.cfg"]})
        self.assertIn("bed_mesh", self.get(self.printer, "printer.cfg"))
        self.assertEqual(self.send(sure=True)["changed"], ["printer.cfg"])
        self.assertNotIn("bed_mesh", self.get(self.printer, "printer.cfg"))
        kept = list(pathlib.Path(self.printer.config).glob(".oc-config-sync/2*/printer.cfg"))
        self.assertIn("bed_mesh", kept[0].read_text())
        self.put(self.sbc, "printer.tool.cfg", TOOL.replace("600", "450"))
        self.assertEqual(self.send()["changed"], ["printer.tool.cfg"])      # asked once

    def test_an_sbcs_example_tool_offsets_never_reach_the_printer(self):
        shipped = self.tmp / "pi" / "config" / "firmwareRes" / "extruder.json"
        shipped.parent.mkdir(parents=True)
        shipped.write_text('{"t0": 1}')
        mine = self.tmp / "offsets" / "extruder.json"
        mine.write_text('{"t0": 7}')
        self.put(self.sbc, "firmwareRes/extruder.json", '{ "t0": 1 }')
        with mock.patch.object(cs, "__file__", str(self.tmp / "pi" / "plugin-manager" / "oc_config.py")):
            self.assertEqual(self.send(sure=True)["changed"], [])
            self.assertEqual(mine.read_text(), '{"t0": 7}')
            self.put(self.sbc, "firmwareRes/extruder.json", '{"t0": 2}')    # calibrated there
            self.assertEqual(self.send(sure=True)["changed"], ["extruder.json"])
            self.assertEqual(mine.read_text(), '{"t0": 2}')

    def test_bad_paths_are_refused(self):
        one = {"live": "x", "base": None}
        given = {"files": {"../x.cfg": one, "/tmp/x.cfg": one, "moonraker.conf": one, "plugins/x.cfg": one},
                 "offsets": {"../x.json": "{}"}, "plain": {"../../x.cfg": []}}
        self.assertEqual(cs.apply(self.printer, given, True)["changed"], [])

    def test_a_printer_that_never_ran_klipper_is_left_alone(self):
        shutil.rmtree(self.printer.config)
        self.assertEqual(self.send(), {"none": True})
        self.assertFalse(os.path.exists(self.printer.config))

    def follower(self, **now):
        self.now = dict({"tunnel": True, "busy": False}, **now)
        self.sends, self.said = [], []

        def send(given):
            self.sends.append(given)
            return cs.apply(self.printer, given)
        return cs.Follower(self.sbc, send, lambda: self.now["tunnel"], lambda: self.now["busy"], self.said.append)

    def test_it_follows_changes_once_they_settle_but_not_in_a_print(self):
        f = self.follower(busy=True)
        for _ in range(3):
            f.look()
        self.assertEqual(self.sends, [])
        self.now["busy"] = False
        f.look()
        f.look()
        self.assertEqual(len(self.sends), 1)
        self.put(self.sbc, "mine.cfg", "[a]\n")
        f.look()                        # it may still be being written
        self.assertEqual(len(self.sends), 1)
        f.look()
        self.assertEqual(len(self.sends), 2)
        cs.write_status(self.sbc, auto=False)
        self.put(self.sbc, "mine.cfg", "[ab]\n")
        f.look()
        f.look()
        self.assertEqual(len(self.sends), 2)

    def test_nothing_is_copied_before_the_tunnel_worked_once(self):
        f = self.follower(tunnel=False)
        for _ in range(3):
            f.look()
        self.assertEqual(self.sends, [])
        self.now["tunnel"] = True
        f.look()
        f.look()
        self.assertEqual(len(self.sends), 1)


if __name__ == "__main__":
    unittest.main()
