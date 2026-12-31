import http.server
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

OC = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "opencreator"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


menu = load("oc_plugin_menu", OC / "plugin-manager" / "oc_plugin_menu.py")
up = load("opencreator_updater", OC / "startup" / "opencreator_updater.py")


class WarningTest(unittest.TestCase):
    """oc_plugin_menu.py: a warning for as long as a restart is needed, and one dialog."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.now, self.process = 100., 90.
        for name, value in (("_uptime", lambda: self.now), ("_process_start", lambda: self.process),
                            ("_boot_id", lambda: "b1"), ("PRINTER", str(self.tmp) + "/"),
                            ("OC_PLUGIN", str(self.tmp / "plugin-manager" / "oc-plugin"))):
            patch = mock.patch.object(menu, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        (self.tmp / "plugins").mkdir()
        self.start()

    def start(self):
        """Klipper reads its config."""
        self.state, self.idle, self.shown, self.commands = "standby", "Ready", [], {}
        self.klipper_own = {"type": "deprecated_option", "message": "its own"}
        self.configfile = mock.Mock(runtime_warnings=[], status_warnings=[self.klipper_own])
        objects = {"gcode": mock.Mock(error=RuntimeError, register_command=self.commands.__setitem__,
                                      respond_raw=self.shown.append),
                   "print_stats": mock.Mock(get_status=lambda now: {"state": self.state}),
                   "idle_timeout": mock.Mock(get_status=lambda now: {"state": self.idle}),
                   "configfile": self.configfile}
        config = mock.Mock(get=lambda key: str(self.tmp / "plugins" / ".menu.json"))
        reactor = mock.Mock(monotonic=lambda: self.now)
        config.get_printer.return_value = mock.Mock(get_reactor=lambda: reactor,
                                                    lookup_object=lambda name, *d: objects[name])
        self.menu = menu.PluginMenu(config)
        self.menu._ready()

    def look(self):
        """The warnings, and what the dialog says if one opens."""
        del self.shown[:]
        self.menu._look_restart(self.now)
        self.assertIn(self.klipper_own, self.configfile.status_warnings)
        return [w["message"] for w in self.configfile.status_warnings if w is not self.klipper_own], "\n".join(self.shown)

    def needs(self, at=200., boot="b1", **what):
        (self.tmp / "plugins" / ".restart.json").write_text(json.dumps(dict({"boot": boot}, **{k: at for k in what})))

    def test_an_update_asks_once_and_warns_until_the_restart(self):
        self.assertEqual(self.look(), ([], ""))
        self.needs(reboot=1)
        warnings, dialog = self.look()
        self.assertIn("Restart the printer to finish", warnings[0])
        self.assertIn("button Restart the printer|_OC_RESTART WHAT=reboot", dialog)
        self.assertEqual(self.look(), (warnings, ""))
        self.now = 300.                                         # Klipper alone was restarted: not enough
        self.start()
        self.assertEqual(self.look(), (warnings, ""))
        self.needs(boot="another", reboot=1)
        self.assertEqual(self.look(), ([], ""))

    def test_a_restart_of_klipper(self):
        self.look()
        self.needs(config=1)
        self.assertIn("WHAT=klipper", self.look()[1])
        self.now = 300.
        self.start()                                            # RESTART reads the configs again
        self.assertEqual(self.look(), ([], ""))
        self.needs(klipper=1)                                   # but not Klipper's code
        self.assertEqual(len(self.look()[0]), 1)
        self.process = 290.
        self.assertEqual(self.look()[0], [])

    def test_not_over_a_print_or_a_calibration(self):
        self.look()
        self.needs(reboot=1)
        self.state = "printing"
        warnings, dialog = self.look()
        self.assertEqual((len(warnings), dialog), (1, ""))
        with self.assertRaisesRegex(RuntimeError, "Not while printing"):
            self.commands["_OC_RESTART"](mock.Mock(error=RuntimeError, get=lambda k, d=None: "reboot"))
        self.state, self.idle = "complete", "Printing"
        self.assertEqual(self.look()[1], "")
        self.idle = "Ready"
        self.assertIn("Restart needed", self.look()[1])
        with mock.patch.object(menu.subprocess, "Popen") as popen:
            self.commands["_OC_RESTART"](mock.Mock(error=RuntimeError, get=lambda k, d=None: "reboot"))
        self.assertIn("/sbin/reboot", popen.call_args[0][0][-1])

    def test_board_firmware_needs_the_power_switch(self):
        self.look()
        self.needs(reboot=1)
        self.look()
        (self.tmp / "mcu-flash-pending").mkdir()
        (self.tmp / "mcu-flash-pending" / "flash.sh").write_text("")
        warnings, dialog = self.look()
        self.assertEqual((len(warnings), "Switch the printer off" in warnings[0]), (1, True))
        self.assertIn("Switch the printer off", dialog)
        self.assertNotIn("_OC_RESTART", dialog)                 # a reboot would not do it

    def test_an_sbc_says_it_for_the_printer_too(self):
        with mock.patch.object(menu, "OC_PLUGIN", "/home/pi/x/oc-plugin"):
            self.look()
            self.needs(config=1)
            (self.tmp / "plugins" / ".printer-restart.json").write_text('{"need": "reboot"}')
            warnings, dialog = self.look()
            self.assertEqual(len(warnings), 2)
            self.assertIn("printer was updated too", dialog)
            self.assertIn("WHAT=klipper", dialog)
            self.assertNotIn("WHAT=reboot", dialog)             # that would restart the SBC
            (self.tmp / "plugins" / ".printer-restart.json").write_text('{"need": null}')
            self.assertEqual(len(self.look()[0]), 1)

    def test_a_plugin_waiting_for_a_restart(self):
        self.look()
        self.menu.waiting = ["moonraker"]
        self.assertIn("OC_PLUGIN_RESTART", self.look()[1])
        with mock.patch.object(self.menu, "_start"):
            self.commands["OC_PLUGIN_RESTART"](mock.Mock(error=RuntimeError))
        self.assertEqual(self.look()[0], [])


class UpdaterNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fs, self.oc = self.tmp / "clone", self.tmp / "oc"
        self.oc.mkdir()
        none = self.tmp / "none"
        self.s = up.SocUpdater(config_dir=self.tmp / "config", clone=self.fs, ocdir=self.oc, log_path=self.tmp / "log")
        self.s.nginx = self.s.grumpyscreen = none
        self.s.firmware_exe = self.s.early_hook = none / "x" / "y"
        self.s.api = lambda *a, **k: {}

    def updated(self, *files):
        for name in files:
            path = self.fs / "fs" / "usr" / "data" / "opencreator" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("new %s\n" % time.time())
        self.s.sync_loopscript()
        self.s.note_restart()
        path = self.oc / "plugins" / ".restart.json"
        return set(json.loads(path.read_text())) if path.exists() else set()

    def test_only_what_needs_it(self):
        self.assertEqual(self.updated("mcu-flash/oc-mcu-flash", "fluidd/macros.json"), set())
        self.assertEqual(self.updated("plugin-manager/oc_plugin.py"), {"boot", "klipper"})
        self.assertEqual(self.updated("startup/scripts/10-klipper.sh"), {"boot", "klipper", "reboot"})

    def test_an_sbc_notes_it_where_its_klipper_looks(self):
        config = self.tmp / "config"
        self.assertIsNone(up.PiUpdater(config_dir=str(config), repo=self.fs).restart_dir)       # no plugins yet
        (config / "plugins").mkdir(parents=True)
        (config / "plugins" / "_oc-plugins.cfg").write_text(
            "# Written by oc-plugin\n\n[oc_plugin_menu]\npath: %s/.menu.json\n\n[gcode_macro OC_PLUGINS]\n" % self.oc)
        updater = up.PiUpdater(config_dir=str(config), repo=self.fs)
        updater._needs.add("klipper")
        updater.note_restart()
        self.assertIn("klipper", json.loads((self.oc / ".restart.json").read_text()))

    def test_an_earlier_boot_is_forgotten(self):
        (self.oc / "plugins").mkdir()
        (self.oc / "plugins" / ".restart.json").write_text('{"boot": "old", "reboot": 5}')
        self.assertEqual(self.updated("plugin-manager/oc_plugin.py"), {"boot", "klipper"})


@unittest.skipUnless(shutil.which("curl"), "needs curl")
class OlderUpdaterTest(unittest.TestCase):
    """startup/restart-needed.sh: the dialog for updaters and a Klipper that don't have it yet."""

    def test_asks_when_the_updater_is_done_and_the_print_over(self):
        oc = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, oc, True)
        (oc / "startup").mkdir()
        script = oc / "startup" / "restart-needed.sh"
        shutil.copy(str(OC / "startup" / "restart-needed.sh"), str(script))
        scripts = []

        class Moonraker(http.server.BaseHTTPRequestHandler):
            def answer(self):
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                scripts.extend(query.get("script", []))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"result": {"status": {"print_stats": {"state": "standby"}}}}')
            do_GET = do_POST = answer

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Moonraker)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        updater = subprocess.Popen(["sleep", "2"])
        env = dict(os.environ, OC_MOONRAKER_URL="http://127.0.0.1:%d" % server.server_port)

        def run():
            subprocess.run(["sh", str(script), str(updater.pid)], check=True, env=env, timeout=5)
        run()
        self.assertFalse((oc / "plugins").exists())             # back to stock: nothing to say
        (oc / "install.json").write_text("{}")
        run()
        self.assertIn("reboot", json.loads((oc / "plugins" / ".restart.json").read_text()))
        self.assertEqual(scripts, [])
        updater.wait()
        end = time.time() + 15
        while not scripts and time.time() < end:
            time.sleep(.1)
        lines = scripts[0].splitlines()
        self.assertEqual((lines[1], lines[-1]), ('RESPOND TYPE=command MSG="action:prompt_begin Restart needed"',
                                                 'RESPOND TYPE=command MSG="action:prompt_show"'))


if __name__ == "__main__":
    unittest.main()
