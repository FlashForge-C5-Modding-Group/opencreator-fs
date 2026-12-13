"""10-klipper.sh and 20-msmr.sh include the user's own files in custom/klipper
and custom/moonraker: before each start they add the include line once, below
the plugin manager's, and change nothing else.

Runs each script's function on its own, with its paths pointed at a temp folder."""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "fs/usr/data/opencreator/startup/scripts"
SAVE = "#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# [extruder]\n#*# pid_kp = 21.0\n"
KLIPPER = "[include custom/klipper/*.cfg]"
MOONRAKER = "[include custom/moonraker/*.conf]"


def function(script, name):
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % name, (SCRIPTS / script).read_text(), re.S | re.M)
    assert m, name
    return m.group(0)


class CustomConfig(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "config").mkdir()
        self.log = self.root / "launcher.log"

    def call(self, script, name, stub=""):
        body = 'OC=%s\nlog_launcher() { echo "$1" >> "%s"; }\n%s\n%s%s\n' % (
            self.root, self.log, stub, function(script, name), name)
        subprocess.run(["sh", "-c", body], timeout=10, check=True)
        return self.log.read_text().splitlines() if self.log.exists() else []

    def klipper(self, text):
        cfg = self.root / "config/printer.cfg"
        cfg.write_text(text)
        log = self.call("10-klipper.sh", "custom_klipper")
        return cfg.read_text(), log

    def moonraker(self, text):
        conf = self.root / "config/moonraker.conf"
        conf.write_text(text)
        log = self.call("20-msmr.sh", "custom_moonraker")
        return conf.read_text(), log

    # ---- printer.cfg

    def test_klipper_include_goes_below_the_plugins_and_above_save_config(self):
        text, log = self.klipper("[a]\nx: 1\n\n[include plugins/*.cfg]\n\n" + SAVE)
        self.assertEqual(text, "[a]\nx: 1\n\n[include plugins/*.cfg]\n\n" + KLIPPER + "\n\n" + SAVE)
        self.assertTrue((self.root / "config/custom/klipper").is_dir())
        self.assertEqual(log, ["printer.cfg: added " + KLIPPER])

    def test_klipper_include_added_once(self):
        first, _ = self.klipper("[a]\nx: 1\n\n" + SAVE)
        second, log = self.klipper(first)
        self.assertEqual(second, first)
        self.assertEqual(second.count(KLIPPER), 1)
        self.assertEqual(len(log), 1)

    def test_klipper_include_moved_by_hand_is_left_where_it_is(self):
        mine = KLIPPER + "  # mine\n[a]\nx: 1\n\n" + SAVE
        self.assertEqual(self.klipper(mine)[0], mine)

    def test_klipper_include_gets_a_blank_line_before_it(self):
        self.assertEqual(self.klipper("[a]\nx: 1\n" + SAVE)[0], "[a]\nx: 1\n\n" + KLIPPER + "\n\n" + SAVE)

    def test_klipper_include_at_the_end_without_save_config(self):
        self.assertEqual(self.klipper("[a]\nx: 1\n")[0], "[a]\nx: 1\n\n" + KLIPPER + "\n")

    def test_klipper_unfinished_copy_never_replaces_printer_cfg(self):
        cfg = self.root / "config/printer.cfg"
        text = "[a]\nx: 1\n\n" + SAVE
        # the disk fills up while awk writes; the power goes before the swap
        for stub in ("awk() { command awk \"$@\" | head -n 5; }", "mv() { return 1; }"):
            cfg.write_text(text)
            self.assertEqual(self.call("10-klipper.sh", "custom_klipper", stub), [])
            self.assertEqual(cfg.read_text(), text)
            self.assertEqual([p.name for p in cfg.parent.glob("printer.cfg*")], ["printer.cfg"])

    def test_klipper_without_printer_cfg_only_makes_the_folder(self):
        self.call("10-klipper.sh", "custom_klipper")
        self.assertTrue((self.root / "config/custom/klipper").is_dir())
        self.assertFalse((self.root / "config/printer.cfg").exists())

    def test_klipper_check_runs_after_the_plugin_sync(self):
        # the plugin manager adds its line before every start; ours must end up below it
        text = (SCRIPTS / "10-klipper.sh").read_text()
        loop = text[text.index("\nwhile true; do"):]
        self.assertLess(loop.index("sync --only klipper"), loop.index("\n        custom_klipper\n"))
        self.assertLess(loop.index("\n        custom_klipper\n"), loop.index("klippy.py"))

    # ---- moonraker.conf

    def test_moonraker_include_goes_at_the_end(self):
        text, log = self.moonraker("[server]\n\n[include plugins/moonraker/*.conf]\n")
        self.assertEqual(text, "[server]\n\n[include plugins/moonraker/*.conf]\n\n" + MOONRAKER + "\n")
        self.assertEqual(log, ["moonraker.conf: added " + MOONRAKER])

    def test_moonraker_folder_keeps_a_file_so_the_include_matches(self):
        self.moonraker("[server]\n")
        keep = self.root / "config/custom/moonraker/00-keep.conf"
        self.assertTrue(all(l.startswith("#") for l in keep.read_text().splitlines()))
        keep.unlink()
        self.moonraker("[server]\n")
        self.assertTrue(keep.exists())

    def test_moonraker_keep_file_edited_by_hand_is_left_alone(self):
        keep = self.root / "config/custom/moonraker/00-keep.conf"
        keep.parent.mkdir(parents=True)
        keep.write_text("# mine\n")
        self.moonraker("[server]\n")
        self.assertEqual(keep.read_text(), "# mine\n")

    def test_moonraker_include_added_once(self):
        first, _ = self.moonraker("[server]\n")
        second, log = self.moonraker(first)
        self.assertEqual(second, first)
        self.assertEqual(len(log), 1)

    def test_moonraker_include_with_a_comment_is_not_added_again(self):
        # Moonraker stops at the same include twice ("Recursive include")
        mine = "[server]\n\n" + MOONRAKER + " # mine\n"
        self.assertEqual(self.moonraker(mine), (mine, []))

    def test_moonraker_unfinished_copy_never_replaces_moonraker_conf(self):
        conf = self.root / "config/moonraker.conf"
        conf.write_text("[server]\n")
        self.assertEqual(self.call("20-msmr.sh", "custom_moonraker", "mv() { return 1; }"), [])
        self.assertEqual(conf.read_text(), "[server]\n")
        self.assertEqual([p.name for p in conf.parent.glob("moonraker.conf*")], ["moonraker.conf"])

    def test_moonraker_check_runs_after_the_plugin_sync(self):
        text = (SCRIPTS / "20-msmr.sh").read_text()
        loop = text[text.rindex("\nwhile true; do"):]
        self.assertLess(loop.index("sync --only moonraker"), loop.index("\n        custom_moonraker\n"))
        self.assertLess(loop.index("\n        custom_moonraker\n"), loop.index("moonraker.py"))


if __name__ == "__main__":
    unittest.main()
