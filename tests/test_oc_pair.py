import http.server
import json
import os
import pathlib
import shutil
import stat
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_oc_link as base  # noqa: E402

oc, ol, commands = base.oc, base.ol, base.commands
op = ol.oc_pair
TOKEN = "0123456789abcdef" * 2


class Moonraker(http.server.BaseHTTPRequestHandler):
    """The SBC's, and the printer's camera."""

    def answer(self):
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        s = self.server
        s.asked.append(self.path)
        if self.path.startswith("/?action=snapshot"):
            out = b"\xff\xd8jpeg"
        elif self.path == "/server/webcams/list":
            out = {"webcams": s.cameras}
        elif self.path == "/server/webcams/item":
            new = json.loads(data.decode())
            old = next((c for c in s.cameras if c["uid"] == new.get("uid")), None)
            if old is None:
                old = {"uid": "u%d" % len(s.cameras)}
                s.cameras.append(old)
            old.update(new, uid=old["uid"])
            out = {"webcam": old}
        elif "print_stats" in self.path:
            out = {"status": {"print_stats": {"state": s.state}}}
        elif self.path == "/printer/info":
            out = {"state": "ready"}
        else:
            out = {}
        body = out if isinstance(out, bytes) else json.dumps({"result": out}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = answer

    def log_message(self, *a):
        pass


class PairTest(base.TwoMachines):
    """Both machines, each with its files in a folder."""

    def setUp(self):
        super().setUp()
        self.moonraker = self.start(http.server.ThreadingHTTPServer(("127.0.0.1", 0), Moonraker))
        self.moonraker.asked, self.moonraker.cameras, self.moonraker.state = [], [], "standby"
        self.sbc.p.url = "http://127.0.0.1:%d" % self.moonraker.server_port
        self.printer.p.url = self.sbc.p.url
        self.root = self.tmp / "root"
        for name, value in (("ROOT", str(self.root)), ("SCREEN_DIRS", str(self.root / "usr/data")),
                            ("CAMERA_PORT", self.moonraker.server_port),
                            ("TUNNELED", str(self.root / "usr/data/opencreator/tunneled/tunneled.sh")),
                            ("OC_TUNNELED", str(self.root / "usr/data/opencreator/tunneled/oc-tunneled")),
                            ("INSTALL_STATE", str(self.root / "usr/data/opencreator/install.json"))):
            self.patch(op, name, value)
        self.reboot = self.patch(op, "reboot", mock.Mock())
        self.patch(op, "_restart_screens", mock.Mock())
        self.put("usr/data/opencreator/tunneled/tunneled.sh", "").chmod(0o755)
        self.put("usr/data/opencreator/install.json", '{\n  "mode": "tunnel",\n  "touchscreen": "happy"\n}\n')
        self.usb = self.tmp / "usb"
        (self.usb / "2-1").mkdir(parents=True)
        for name, text in (("idVendor", "1d6b"), ("idProduct", "0104"), ("manufacturer", "c5-tunnel"),
                           ("serial", "c5tunnel-" + TOKEN)):
            (self.usb / "2-1" / name).write_text(text + "\n")
        (self.tmp / "token").write_text(TOKEN + "\n")
        env = mock.patch.dict(os.environ, {"OC_USB_DEVICES": str(self.usb), "OC_TOKEN_FILE": str(self.tmp / "token")})
        env.start()
        self.addCleanup(env.stop)

    def patch(self, where, name, value):
        p = mock.patch.object(where, name, value)
        p.start()
        self.addCleanup(p.stop)
        return value

    def put(self, path, text):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def own_klipper(self):
        for path in ("usr/data/opencreator/klipper/klipper/klippy/klippy.py",
                     "usr/data/opencreator/klipper/klippy-env/bin/python",
                     "usr/data/opencreator/klipper/config/printer.cfg", "usr/prog/moonraker/moonraker-env/bin/python"):
            self.put(path, "")

    def ask(self, method, target, body=None):
        return ol.call_json(ol.load(self.sbc.p), "sbc", method, target, body)

    def there(self):
        return self.ask("GET", "/link/status")

    def tunneled(self):
        return os.access(op.TUNNELED, os.X_OK)

    # ---- 1: linking

    def unlink(self):
        for side in (self.printer, self.sbc):
            os.unlink(ol.path(side.p))
        self.patch(ol, "PORT", self.sbc.server_port)
        oc.save_url(self.printer.p, "http://127.0.0.1:7125")

    def test_they_link_over_the_cable(self):
        self.unlink()
        self.assertTrue(self.printer.look_for_sbc())
        a, b = ol.load(self.printer.p), ol.load(self.sbc.p)
        self.assertEqual(a["key"], b["key"])
        self.assertEqual(b["port"], self.printer.server_port)
        self.assertEqual(self.there()["host"], "printer")
        self.assertEqual(stat.S_IMODE(os.stat(ol.path(self.sbc.p)).st_mode), 0o600)

    def test_the_key_is_new_each_time_and_not_the_token(self):
        keys = set()
        for _ in range(2):
            self.unlink()
            self.printer.look_for_sbc()
            keys.add(ol.load(self.sbc.p)["key"])
        self.assertEqual(len(keys - {TOKEN}), 2)

    def test_another_cable_or_none_doesnt_link(self):
        for change in (lambda: (self.usb / "2-1/serial").write_text("c5tunnel-" + "f" * 32),
                       lambda: (self.usb / "2-1/serial").write_text("c5tunnel"),
                       lambda: (self.usb / "2-1/manufacturer").write_text("other")):
            self.unlink()
            change()
            self.patch(oc, "find_tunnels", lambda: [])
            self.printer.search_at = 0
            self.assertFalse(self.printer.look_for_sbc())
            self.assertIsNone(ol.load(self.sbc.p))
            for side in (self.printer, self.sbc):
                ol.save(side.p, {"key": self.key})

    def test_a_request_to_link_works_once_and_not_changed(self):
        self.unlink()
        _, public = ol._secret()

        def body(**new):
            c = self.raw(self.sbc, "GET", "/link/challenge")[1].decode()
            return dict({"challenge": c, "public": public, "port": 7, "proof": ol.sign(TOKEN, "pair", c, public, 7)}, **new)
        for bad in (body(port=8), body(public="2"), body(challenge="x"), body(proof="é"), body(proof=None), [], {"challenge": 1}):
            self.assertIn(self.raw(self.sbc, "POST", "/link/pair", json.dumps(bad).encode())[0], (400, 403), bad)
        for weak in ("0", "1", "%x" % (ol.PRIME - 1), "%x" % ol.PRIME):
            c = self.raw(self.sbc, "GET", "/link/challenge")[1].decode()
            bad = {"challenge": c, "public": weak, "port": 7, "proof": ol.sign(TOKEN, "pair", c, weak, 7)}
            self.assertEqual(self.raw(self.sbc, "POST", "/link/pair", json.dumps(bad).encode())[0], 403)
        self.assertIsNone(ol.load(self.sbc.p))
        good = json.dumps(body()).encode()
        self.assertEqual(self.raw(self.sbc, "POST", "/link/pair", good)[0], 200)
        self.assertEqual(self.raw(self.sbc, "POST", "/link/pair", good)[0], 403)
        self.assertEqual(self.raw(self.printer, "POST", "/link/pair", json.dumps(body()).encode())[0], 403)

    def test_unlinked_by_the_owner_stays_unlinked(self):
        self.unlink()
        with mock.patch.dict(os.environ, self.env("sbc")), mock.patch("sys.stdout"):
            self.assertEqual(oc.main(["link", "--remove"]), 0)
        self.patch(oc, "find_tunnels", lambda: [])
        self.assertFalse(self.printer.look_for_sbc())
        ol.save(self.printer.p, {"off": True})
        self.printer.search_at = 0
        with mock.patch.object(ol, "pair") as pair:
            self.assertFalse(self.printer.look_for_sbc())
            pair.assert_not_called()

    def test_the_search_slows_down(self):
        self.unlink()
        self.patch(oc, "find_tunnels", mock.Mock(return_value=[]))
        with mock.patch.object(ol, "pair", side_effect=ol.LinkError("no")) as pair:
            for _ in range(5):
                self.printer.look_for_sbc()
            self.assertEqual(pair.call_count, 1)

    # ---- 2: updates

    def updated(self, script, commit="c1"):
        self.put("usr/data/opencreator/tunneled/oc-tunneled", script)
        said = []
        with mock.patch.object(oc, "say", lambda p, text: said.append(text)):
            for _ in range(40):
                op.update_printer(self.sbc.p, oc, self.ask, commit)
                state = op._state(self.sbc.p, ".printer-update.json")
                if state.get("done") or state.get("failed"):
                    break
                time.sleep(.05)
        return state, said

    def test_the_printer_updates_once_for_each_update_of_the_sbc(self):
        script = 'echo x >> "%s"\necho "nothing new"\n' % (self.tmp / "runs")
        self.assertEqual(self.updated(script), ({"done": "c1"}, []))
        self.updated(script)
        self.assertEqual((self.tmp / "runs").read_text(), "x\n")
        self.updated(script, "c2")
        self.assertEqual((self.tmp / "runs").read_text(), "x\nx\n")

    def test_what_is_left_to_do_is_said(self):
        self.assertIn("off and on", self.updated('echo "%s"' % oc_power_on())[1][0])
        self.assertIn("Restart it", self.updated('echo "updated; reboot the printer to run it"', "c2")[1][0])
        state, said = self.updated('echo "fetch failed (no network?)"; exit 1', "c3")
        self.assertEqual((state["failed"], "no network" in said[0]), ("c3", True))
        with mock.patch.object(oc, "say") as say:       # not again every minute
            op.update_printer(self.sbc.p, oc, self.ask, "c3")
            say.assert_not_called()

    def test_the_sbc_knows_what_the_printer_waits_for(self):
        def said():
            op.note_printer(self.sbc.p, self.there())
            return op._state(self.sbc.p, ".printer-restart.json")["need"]
        self.assertIsNone(said())
        with open("/proc/sys/kernel/random/boot_id") as f:
            boot = f.read().strip()
        path = self.put("usr/data/opencreator/plugins/.restart.json", json.dumps({"boot": boot, "reboot": 1}))
        self.assertEqual(said(), "reboot")
        self.put("usr/data/opencreator/mcu-flash-pending/flash.sh", "")
        self.assertEqual(said(), "power")
        shutil.rmtree(str(self.root / "usr/data/opencreator/mcu-flash-pending"))
        path.write_text(json.dumps({"boot": "the one before", "reboot": 1}))
        self.assertIsNone(said())

    def test_not_during_a_print(self):
        self.moonraker.state = "printing"
        self.put("usr/data/opencreator/tunneled/oc-tunneled", "echo x >> %s" % (self.tmp / "runs"))
        op.update_printer(self.sbc.p, oc, self.ask, "c1")
        self.assertFalse(self.ask("GET", "/link/update")["running"] or "for" in self.ask("GET", "/link/update"))

    # ---- 3: screen and camera

    def test_the_screen_follows_the_sbc_but_not_over_the_owner(self):
        text = "[ui]\nhost: 127.0.0.1\n[moonraker]\n  host: %s # here\nport: 7125\n"
        cfg = self.put("usr/data/happyscreen/happyscreen.cfg", text % "127.0.0.1")
        own = self.put("usr/data/grumpyscreen/grumpyscreen.cfg", text % "10.0.0.7")
        for address in ("10.0.0.5", "10.0.0.6", "10.0.0.6"):
            op.point_screens(self.printer.p, address)
            self.assertEqual(cfg.read_text(), text % address)
        self.assertEqual(own.read_text(), text % "10.0.0.7")
        op.point_screens(self.printer.p, "127.0.0.1")
        self.assertEqual(cfg.read_text(), text % "127.0.0.1")
        op.point_screens(self.printer.p, "10.0.0.6")
        self.assertEqual(cfg.read_text(), text % "10.0.0.6")

    def test_the_camera_is_added_once(self):
        add = lambda address="127.0.0.1": op.add_camera(self.sbc.p, oc, address)  # noqa: E731
        cameras = self.moonraker.cameras
        add()
        add()
        self.assertEqual([c["name"] for c in cameras], ["Printer"])
        self.assertEqual(cameras[0]["snapshot_url"], "http://127.0.0.1:%d/?action=snapshot" % op.CAMERA_PORT)
        add("localhost")                                    # a new address
        self.assertEqual((len(cameras), "localhost" in cameras[0]["stream_url"]), (1, True))
        cameras.clear()                                     # removed by the owner
        add()
        add("localhost")
        self.assertEqual(cameras, [])

    def test_a_camera_that_is_there_is_left_alone(self):
        self.moonraker.cameras.append({"uid": "x", "name": "Mine", "stream_url": "http://127.0.0.1:%d/" % op.CAMERA_PORT})
        op.add_camera(self.sbc.p, oc, "127.0.0.1")
        self.assertEqual(len(self.moonraker.cameras), 1)

    # ---- 6: moving Klipper

    def host(self, side, *argv):
        env = dict(self.env(side), OC_MOONRAKER_URL=self.sbc.p.url)
        if not self.tunneled():
            env["OC_TUNNELED"] = "" if side == "printer" else env["OC_TUNNELED"]
        out = base.io.StringIO()
        with mock.patch.dict(os.environ, env), base.contextlib.redirect_stdout(out), \
                base.contextlib.redirect_stderr(out), mock.patch.object(time, "sleep"):
            return commands.main(["switchhost"] + list(argv)), out.getvalue()

    def configs(self):
        for side in (self.printer, self.sbc):
            folder = pathlib.Path(side.p.config)
            folder.mkdir(exist_ok=True)
            (folder / "printer.cfg").write_text("[printer]\n")

    def test_there_and_back(self):
        self.own_klipper()
        self.configs()
        self.put("usr/prog/c5-tunnel-socat/c5_socat.py", "")
        self.put("usr/prog/c5-tunnel-socat/identify_monitor", "")
        mine, theirs = (pathlib.Path(s.p.config) / "mine.cfg" for s in (self.sbc, self.printer))
        mine.write_text("[mine]\na: 1\n")
        code, said = self.host("sbc", "printer")
        self.assertEqual(code, 0, said)
        self.assertEqual(theirs.read_text(), "[mine]\na: 1\n")
        self.assertFalse(self.tunneled())
        self.assertIn('"mode": "soc"', pathlib.Path(op.INSTALL_STATE).read_text())
        self.assertIn("/machine/services/stop?service=klipper", self.moonraker.asked)
        self.reboot.assert_called_once()
        self.assertIn("on the printer", self.host("sbc")[1])

        # Until the printer is gone it still answers: Klipper must not start here again
        self.moonraker.asked.clear()
        self.sbc.tend(self.there(), self.sbc.follower(), None)
        self.assertEqual(self.moonraker.asked, [])

        theirs.write_text("[mine]\na: 2\n")                 # changed while Klipper ran there
        code, said = self.host("printer", "sbc")
        self.assertEqual(code, 0, said)
        self.assertTrue(self.tunneled())
        self.assertIn('"mode": "tunnel"', pathlib.Path(op.INSTALL_STATE).read_text())
        self.sbc.tend(self.there(), self.sbc.follower(), None)
        self.assertEqual(mine.read_text(), "[mine]\na: 2\n")
        self.assertIn("/machine/services/restart?service=klipper", self.moonraker.asked)
        self.assertFalse(self.there()["settings_newer"])
        self.assertIn("on the SBC", self.host("sbc")[1])

    def on_the_printer(self):
        self.printer.p.tunneled = False
        os.chmod(op.TUNNELED, 0o644)

    def test_linked_while_the_printer_runs_klipper(self):
        self.on_the_printer()
        self.configs()
        op.away(self.sbc.p, True)
        there = self.sbc.hello()
        self.assertEqual((there["host"], there["klipper"]), ("printer", True))
        self.assertFalse(self.printer.hello()["klipper"])
        self.moonraker.asked.clear()
        self.sbc.tend(there, self.sbc.follower(), "c1")         # Klipper stays off here, and nothing is sent there
        self.assertEqual(self.moonraker.asked, [])
        self.assertTrue(op.klipper_away(self.sbc.p))
        for target, body in (("/link/config", {"given": {}, "sure": True}), ("/link/move", {})):
            with self.assertRaisesRegex(ol.LinkError, "runs Klipper itself"):
                self.ask("POST", target, body)
        self.assertIn("files", self.ask("GET", "/link/config"))
        self.assertEqual(self.ask("GET", "/link/plugins"), [])
        self.assertEqual(ol.call_json(ol.load(self.printer.p), "printer", "GET", "/link/status")["host"], "sbc")

    def test_the_sbc_is_told_the_hours_of_stock(self):
        self.patch(op, "STOCK_TOTALS", str(self.root / "total.json"))
        self.assertIsNone(self.there()["stock_totals"])
        self.put("total.json", '{ "printTotalFilament" : 20, "printTotalTime" : 90 }\n/* Printer total */\n')
        self.assertEqual(self.there()["stock_totals"], [90, 20])

    def test_the_buzzer_of_a_printer_that_runs_klipper(self):
        self.on_the_printer()
        with mock.patch.object(op, "_post") as post:
            self.ask("POST", "/link/beep", {"duration": 200, "level": 50})
        self.assertEqual(post.call_args[0][1:], ("/printer/gcode/script", {
            "script": "C5_BUZZER DURATION=200 FREQUENCY=2500 LEVEL=50"}))
        self.printer.p.url = "http://127.0.0.1:1"
        with self.assertRaisesRegex(ol.LinkError, "buzzer"):
            self.ask("POST", "/link/beep", {})

    def test_found_again_with_the_old_key_without_the_cable(self):
        self.on_the_printer()
        shutil.rmtree(str(self.usb))                            # unplugged
        lost = dict(ol.load(self.printer.p), address="127.0.0.9", port=self.sbc.server_port)
        self.patch(oc, "find_tunnels", lambda: [("http://127.0.0.1:7125", "")])
        oc.save_url(self.printer.p, "")
        for key, found in (("f" * 32, False), (self.key, True)):    # another SBC on the network, then ours
            ol.save(self.printer.p, dict(lost, key=key))
            self.printer.search_at = 0
            with mock.patch.object(ol, "pair") as pair:
                self.assertEqual(self.printer.look_for_sbc(), found)
                pair.assert_not_called()
            self.assertEqual(ol.load(self.printer.p)["address"], "127.0.0.1" if found else "127.0.0.9")
        self.assertEqual(self.printer.hello()["host"], "sbc")
        self.assertEqual(ol.load(self.printer.p)["key"], self.key)

    def test_the_link_starts_only_with_an_sbc(self):
        with mock.patch.object(oc, "start_items") as start:
            self.printer.p.tunneled = False
            oc.start_link(self.printer.p)                       # linked
            self.assertEqual(start.call_count, 1)
            self.unlink()
            oc.start_link(self.printer.p)                       # an SBC on the cable
            self.assertEqual(start.call_count, 2)
            shutil.rmtree(str(self.usb))
            oc.start_link(self.printer.p)                       # a printer by itself
            self.assertEqual(start.call_count, 2)

    def test_refused_when_it_cant_work(self):
        code, said = self.host("sbc", "printer")
        self.assertEqual((code, "no Klipper of its own" in said), (1, True), said)
        self.own_klipper()
        self.moonraker.state = "printing"
        for side in ("sbc", "printer"):
            self.assertIn("a print is running", self.host(side, "printer")[1])
        self.moonraker.state = "standby"
        with self.printer.running:
            self.assertIn("busy", self.host("sbc", "printer")[1])
        self.assertFalse(op.klipper_away(self.sbc.p))
        self.assertTrue(self.tunneled())
        os.chmod(op.TUNNELED, 0o644)                        # a printer that runs Klipper
        self.assertIn("no tunnel yet", self.host("printer", "sbc")[1])
        self.put("usr/prog/c5-tunnel-socat/c5_socat.py", "")
        self.put("usr/prog/c5-tunnel-socat/identify_monitor", "")
        self.shut(self.sbc)
        self.assertIn("doesn't answer", self.host("printer", "sbc")[1])
        (self.usb / "2-1/idVendor").write_text("1234")
        self.assertIn("is the cable in", self.host("printer", "sbc")[1])
        self.assertFalse(self.tunneled())
        self.reboot.assert_not_called()

    def shut(self, side):
        side.shutdown()
        side.server_close()

    def test_a_dead_sbc_doesnt_keep_the_printer(self):
        self.own_klipper()
        self.shut(self.sbc)
        code, said = self.host("printer", "printer")
        self.assertEqual((code, "without the SBC" in said, self.tunneled()), (0, True, False), said)

    def test_the_printer_tells_a_living_sbc(self):
        self.own_klipper()
        with mock.patch.object(op, "service") as service:
            self.assertEqual(self.host("printer", "printer")[0], 0)
            for _ in range(50):
                if service.called:
                    break
                base.threading.Event().wait(.05)
            self.assertEqual(service.call_args[0][2], "stop")
        self.assertTrue(op.klipper_away(self.sbc.p))


def oc_power_on():
    text = (base.ROOT / "fs/usr/data/opencreator/startup/opencreator_updater.py").read_text(encoding="utf-8")
    return "MCU firmware queued. When nothing is printing, " + text.split('POWER_ON = ("When nothing is printing, ')[1].split('"')[0]


if __name__ == "__main__":
    unittest.main()
