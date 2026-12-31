import contextlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import pathlib
import shutil
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "fs" / "usr" / "data" / "opencreator" / "plugin-manager" / "oc_plugin.py"
SPEC = importlib.util.spec_from_file_location("oc_plugin", MODULE)
oc = importlib.util.module_from_spec(SPEC)
sys.modules["oc_plugin"] = oc       # it hands itself to oc_link
SPEC.loader.exec_module(oc)
ol = oc.oc_link
import oc_commands as commands  # noqa: E402


class PluginWeb(http.server.BaseHTTPRequestHandler):
    """A plugin's own web server."""

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(201)
        self.send_header("Content-Type", "text/x-test")
        self.end_headers()
        self.wfile.write(("%s %s" % (self.path, data.decode())).encode())

    def log_message(self, *a):
        pass


class TwoMachines(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.key = "ab" * 16
        self.printer, self.sbc = self.side("printer"), self.side("sbc")
        patcher = mock.patch.object(oc, "is_tunnel_moonraker", lambda url: True)
        patcher.start()
        self.addCleanup(patcher.stop)
        for here, there in ((self.printer, self.sbc), (self.sbc, self.printer)):
            ol.save(here.p, {"key": self.key, "address": "127.0.0.1", "port": there.server_port})

    def env(self, host):
        t = self.tmp / host
        return {"OC_PLUGINS_DIR": str(t / "plugins"), "OC_KLIPPER_DIR": str(t / "klipper"),
                "OC_CONFIG_DIR": str(t / "config"), "OC_MOONRAKER_DIR": str(t / "moonraker"),
                "OC_HOST": host, "OC_TUNNELED": "1" if host == "printer" else ""}

    def side(self, host):
        (self.tmp / host / "plugins").mkdir(parents=True)
        with mock.patch.dict(os.environ, self.env(host)):
            p = oc.Paths()
        return self.start(ol.Server(p, oc, ("127.0.0.1", 0)))

    def start(self, server):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def plugin(self, side, **extra):
        root = pathlib.Path(side.p.plugins) / "hello"
        root.mkdir()
        (root / oc.MANIFEST).write_text(json.dumps(dict({"id": "hello", "name": "Hello", "version": "1.0"}, **extra)))

    def raw(self, server, method, path, body=b"", **headers):
        c = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        self.addCleanup(c.close)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read()


class ServeTest(unittest.TestCase):
    def test_the_server_starts_and_answers_without_what_only_commands_need(self):
        code = ("import sys, threading; sys.path.insert(0, %r); import oc_serve; ol, oc = oc_serve.oc_link, oc_serve.oc_plugin\n"
                "p = oc.Paths(); ol.save(p, {'key': 'ab' * 16}); server = ol.Server(p, oc, ('127.0.0.1', 0))\n"
                "threading.Thread(target=server.serve_forever, daemon=True).start()\n"
                "link = {'key': 'ab' * 16, 'address': '127.0.0.1', 'port': server.server_port}\n"
                "other = 'sbc' if p.host == 'printer' else 'printer'\n"
                "print(ol.call_json(link, other, 'GET', '/link/status')['host'] == p.host,\n"
                "      [m for m in ('ssl', 'argparse', 'tarfile', 'tempfile', 'urllib.request') if sys.modules.get(m)])"
                % str(MODULE.parent))
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-B", "-c", code], env=dict(os.environ, OC_PLUGINS_DIR=tmp),
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "True []")


class LinkTest(TwoMachines):
    def test_each_side_sees_the_other(self):
        self.plugin(self.printer)
        link = ol.load(self.sbc.p)
        self.assertEqual(ol.call_json(link, "sbc", "GET", "/link/status")["host"], "printer")
        self.assertEqual([m["id"] for m in ol.call_json(link, "sbc", "GET", "/link/plugins")], ["hello"])
        self.assertEqual(ol.call_json(ol.load(self.printer.p), "printer", "GET", "/link/status")["host"], "sbc")

    def test_key_file_is_private(self):
        self.assertEqual(stat.S_IMODE(os.stat(ol.path(self.sbc.p)).st_mode), 0o600)

    def test_wrong_key_is_refused_both_ways(self):
        link = dict(ol.load(self.sbc.p), key="cd" * 16)
        with self.assertRaisesRegex(ol.LinkError, "same key"):
            ol.call_json(link, "sbc", "GET", "/link/status")

    def test_unsigned_replayed_reflected_and_changed_requests_are_refused(self):
        def headers(body=b"", me="sbc", target="/link/status"):
            c = self.raw(self.printer, "GET", "/link/challenge")[1].decode()
            return {"Content_Type": "x", "X_OC_Challenge": c,
                    "X_OC_Sign": ol.sign(self.key, "request", me, "GET", target, c, "x", body)}
        self.assertEqual(self.raw(self.printer, "GET", "/link/status")[0], 403)
        good = headers()
        self.assertEqual(self.raw(self.printer, "GET", "/link/status", **good)[0], 200)
        self.assertEqual(self.raw(self.printer, "GET", "/link/status", **good)[0], 403)
        self.assertEqual(self.raw(self.printer, "GET", "/link/plugins", **headers())[0], 403)
        self.assertEqual(self.raw(self.printer, "GET", "/link/status", b"more", **headers())[0], 403)
        self.assertEqual(self.raw(self.printer, "GET", "/link/status", **headers(me="printer"))[0], 403)
        with mock.patch.object(ol, "CHALLENGE_LIFE", 0):
            self.assertEqual(self.raw(self.printer, "GET", "/link/status", **headers())[0], 403)

    def test_plugin_reaches_its_other_half(self):
        web = self.start(http.server.HTTPServer(("127.0.0.1", 0), PluginWeb))
        self.plugin(self.printer, link_port=web.server_port)
        self.assertEqual(self.raw(self.sbc, "POST", "/peer/plugin/hello/beep?n=2", b"hi", Content_Type="text/plain"),
                         (201, b"/beep?n=2 hi"))
        self.assertEqual(json.loads(self.raw(self.sbc, "GET", "/peer/status")[1])["host"], "printer")

    def test_buzzer(self):
        got = []

        class Bridge(socketserver.StreamRequestHandler):
            def handle(self):
                got.append(self.rfile.readline())
                self.wfile.write(b"OK\n" if b"LEVEL=100" in got[-1] else b"ERROR parameter out of range\n")
        bridge = self.start(socketserver.TCPServer(("127.0.0.1", 0), Bridge))
        with mock.patch.object(ol, "BEEP_PORT", bridge.server_address[1]):
            self.assertEqual(self.raw(self.sbc, "POST", "/peer/beep", b'{"duration": 50}'), (200, b'{"ok": true}'))
            self.assertEqual(got, [b"BEEP DURATION=50 FREQUENCY=2500 LEVEL=100\n"])
            status, body = self.raw(self.sbc, "POST", "/peer/beep", b'{"level": 900}')
            self.assertEqual((status, b"out of range" in body), (502, True))
            self.assertEqual(self.raw(self.sbc, "POST", "/peer/beep", b'{"level": "loud"}')[0], 400)
            self.assertEqual(self.raw(self.printer, "POST", "/peer/beep", b"{}")[0], 404)    # the SBC has no buzzer
        with mock.patch.object(ol, "BEEP_PORT", 1):
            self.assertEqual(self.raw(self.sbc, "POST", "/peer/beep", b"{}")[0], 502)

    def test_settings_go_to_the_printer_only(self):
        for side in (self.printer, self.sbc):
            config = pathlib.Path(side.p.config)
            config.mkdir(exist_ok=True)
            (config / "printer.cfg").write_text("[printer]\n")
        (pathlib.Path(self.sbc.p.config) / "mine.cfg").write_text("[mine]\n")
        given = {"given": ol.oc_config.gather(self.sbc.p), "sure": True}
        got = ol.call_json(ol.load(self.sbc.p), "sbc", "POST", "/link/config", given)
        self.assertEqual(got["changed"], ["mine.cfg"])
        self.assertIn("mine.cfg", ol.call_json(ol.load(self.sbc.p), "sbc", "GET", "/link/config")["files"])
        with self.assertRaisesRegex(ol.LinkError, "not found"):     # nobody writes to the SBC from there
            ol.call_json(ol.load(self.printer.p), "printer", "POST", "/link/config", given)

    def test_plugins_read_the_settings_and_switch_the_screen_but_never_write_settings(self):
        (pathlib.Path(self.printer.p.config)).mkdir(exist_ok=True)
        (pathlib.Path(self.printer.p.config) / "mine.cfg").write_text("[mine]\n")
        self.assertIn("mine.cfg", json.loads(self.raw(self.sbc, "GET", "/peer/config")[1])["files"])
        self.assertEqual(self.raw(self.sbc, "POST", "/peer/config", b"{}")[0], 404)
        with mock.patch.object(ol, "switch_screen", return_value=(0, "on")) as switch:
            self.assertEqual(self.raw(self.sbc, "POST", "/peer/screen", b'{"screen": "happy"}'),
                             (200, b'{"code": 0, "output": "on"}'))
            for bad in (b'{"screen": "; reboot"}', b'{"screen": ["happy", "--force"]}', b'{}'):
                self.assertEqual(self.raw(self.sbc, "POST", "/peer/screen", bad)[0], 400)
            switch.assert_called_once_with("happy")
        self.assertEqual(self.raw(self.printer, "POST", "/peer/screen", b'{"screen": "happy"}')[0], 404)

    def command(self, *argv):
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env("sbc")), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = commands.main(list(argv))
        return code, out.getvalue()

    def test_commands_of_the_sbc(self):
        with mock.patch.object(ol, "switch_screen", return_value=(0, "GrumpyScreen is on\n")) as switch:
            self.assertEqual(self.command("switchscreen", "grumpy"), (0, "GrumpyScreen is on\n"))
            self.command("switchscreen")
            self.assertEqual([c.args for c in switch.call_args_list], [("grumpy",), ("status",)])
        for side in (self.printer, self.sbc):
            pathlib.Path(side.p.config).mkdir()
            (pathlib.Path(side.p.config) / "printer.cfg").write_text("[printer]\n")
        (pathlib.Path(self.sbc.p.config) / "mine.cfg").write_text("[mine]\n")
        code, said = self.command("config-sync", "to-printer")
        self.assertEqual((code, "never worked" in said), (1, True), said)
        ol.oc_config.write_status(self.sbc.p, tunnel=True)
        code, said = self.command("config-sync", "to-printer")
        self.assertEqual((code, "Changed on the printer: mine.cfg" in said), (0, True), said)
        self.assertIn("Last time: ", self.command("config-sync")[1])
        self.assertIn("same already", self.command("config-sync", "from-printer")[1])
        self.assertIn("no longer", self.command("config-sync", "auto", "off")[1])
        self.assertIn("are not copied", self.command("config-sync")[1])

    def test_only_enabled_plugins_with_a_port_are_reached(self):
        self.assertEqual(self.raw(self.sbc, "GET", "/peer/plugin/hello/")[0], 404)
        self.plugin(self.printer)
        status, body = self.raw(self.sbc, "GET", "/peer/plugin/hello/")
        self.assertEqual(status, 404)
        self.assertIn(b"no link_port", body)
        oc.write_state(self.printer.p, {"disabled": ["hello"]})
        self.assertIn(b"enabled on the printer", self.raw(self.sbc, "GET", "/peer/plugin/hello/")[1])

    def test_local_address_isnt_for_web_pages_or_commands(self):
        self.assertEqual(self.raw(self.sbc, "GET", "/peer/status", Origin="http://evil.example")[0], 403)
        self.assertEqual(self.raw(self.sbc, "GET", "/peer/status", Host="evil.example:7135")[0], 403)
        for path in ("/peer/run", "/peer/hello"):
            self.assertEqual(self.raw(self.sbc, "POST", path, b'{"argv": ["list"]}')[0], 404)

    def test_run_on_the_other_machine(self):
        self.plugin(self.printer)
        with mock.patch.dict(os.environ, self.env("printer")), mock.patch("sys.stdout") as out:
            self.assertEqual(oc.run_there(self.sbc.p, ["list"]), 0)
        self.assertIn("hello", "".join(c.args[0] for c in out.write.call_args_list))

    def test_what_the_other_machine_may_run(self):
        for argv in (["install", "hello"], ["logs", "hello", "-n", "9"], ["restart", "hello"], ["update"]):
            self.assertIsNone(ol.check_remote(argv, oc), argv)
        for argv in ([], None, ["link", "--remove"], ["boot"], ["install", "https://evil.example/x.git"],
                     ["install", "/tmp/x"], ["install", "--force", "/tmp/x"], ["stop"], ["logs", "hello", "-f"],
                     ["logs", "hello", "-nf"], ["logs", "hello", "--follow"], ["list", "--on", "sbc"]):
            self.assertIsNotNone(ol.check_remote(argv, oc), argv)
            self.assertEqual(self.printer.run(argv)[0], 403)

    def test_a_new_address_is_learned(self):
        ol.save(self.printer.p, {"key": self.key, "address": "10.9.9.9", "port": 1})
        self.sbc.hello()
        link = ol.load(self.printer.p)
        self.assertEqual((link["address"], link["port"]), ("127.0.0.1", self.sbc.server_port))
        self.assertEqual(oc._first_line(self.printer.p.url_file), "http://127.0.0.1:7125")

    def test_linking_with_the_shown_key(self):
        os.unlink(ol.path(self.sbc.p))
        shown = "-".join(self.key[i:i + 4] for i in range(0, 32, 4))
        with mock.patch.dict(os.environ, self.env("sbc")), mock.patch.object(ol, "PORT", self.printer.server_port), \
                mock.patch.object(oc, "start_link"), mock.patch("builtins.input", side_effect=["f" * 32, shown]):
            self.assertEqual(oc.main(["link", "127.0.0.1"]), 1)
            self.assertIsNone(ol.load(self.sbc.p))
            self.assertEqual(oc.main(["link", "127.0.0.1"]), 0)
        self.assertEqual(ol.load(self.sbc.p)["key"], self.key)

    def test_a_printer_running_klipper_itself_is_linked_too(self):
        with mock.patch.dict(os.environ, dict(self.env("printer"), OC_TUNNELED="")):
            self.assertEqual(oc.main(["link"]), 0)
            self.assertEqual(oc.main(["--on", "sbc", "list"]), 0)
            os.unlink(ol.path(self.printer.p))
            self.assertEqual(oc.main(["--on", "sbc", "list"]), 1)


if __name__ == "__main__":
    unittest.main()
