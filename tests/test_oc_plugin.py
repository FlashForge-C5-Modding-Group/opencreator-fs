import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "fs" / "usr" / "data" / "opencreator" / "plugin-manager" / "oc_plugin.py"
SPEC = importlib.util.spec_from_file_location("oc_plugin", MODULE)
oc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(oc)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class PluginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        t = self.tmp
        (t / "klipper" / "klippy" / "extras").mkdir(parents=True)
        (t / "klipper" / "klippy" / "plugins").mkdir()
        write(t / "klipper" / "klippy" / "extras" / "probe.py", "")
        (t / "moonraker" / "moonraker" / "components").mkdir(parents=True)
        write(t / "config" / "printer.cfg", "[include printer.base.cfg]\n\n#*# <---------------------- SAVE_CONFIG\n#*# [probe]\n")
        write(t / "config" / "moonraker.conf", "[server]\n")
        env = {"OC_PLUGINS_DIR": str(t / "plugins"), "OC_KLIPPER_DIR": str(t / "klipper"),
               "OC_CONFIG_DIR": str(t / "config"), "OC_MOONRAKER_DIR": str(t / "moonraker"),
               "OC_MOONRAKER_URL": "http://127.0.0.1:1", "OC_HAPPYSCREEN_DIR": str(t / "happyscreen")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.src = t / "src"
        self.make_plugin(self.src)

    def make_plugin(self, root, pid="hello", module="oc_hello.py"):
        write(root / "klippy" / module, "def load_config(config):\n    return None\n")
        write(root / "config" / "hello.cfg", "[oc_hello]\n")
        write(root / "moonraker" / module, "def load_component(config):\n    return None\n")
        write(root / "moonraker" / "hello.conf", "[oc_hello]\n")
        write(root / oc.MANIFEST, json.dumps({
            "id": pid, "name": "Hello", "version": "1.0.0",
            "klippy_extras": ["klippy/" + module], "klipper_config": "config/hello.cfg",
            "moonraker_components": ["moonraker/" + module], "moonraker_config": "moonraker/hello.conf"}))

    def run_cli(self, *args):
        return oc.main(list(args))

    def test_install_links_everything(self):
        self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)
        t = self.tmp
        link = t / "klipper" / "klippy" / "plugins" / "oc_hello.py"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), (t / "plugins" / "hello" / "klippy" / "oc_hello.py").resolve())
        self.assertTrue((t / "moonraker" / "moonraker" / "components" / "oc_hello.py").is_symlink())
        self.assertTrue((t / "config" / "plugins" / "hello.cfg").is_symlink())
        self.assertIn("[oc_hello]", (t / "config" / "plugins" / "moonraker" / "hello.conf").read_text())
        printer = (t / "config" / "printer.cfg").read_text()
        # the include goes before SAVE_CONFIG, once
        self.assertLess(printer.index(oc.KLIPPER_INCLUDE), printer.index("#*# <"))
        self.run_cli("sync")
        self.assertEqual((t / "config" / "printer.cfg").read_text().count(oc.KLIPPER_INCLUDE), 1)
        self.assertIn(oc.MOONRAKER_INCLUDE, (t / "config" / "moonraker.conf").read_text())

    def test_disable_and_remove_unlink(self):
        self.run_cli("install", str(self.src), "--no-restart")
        t = self.tmp
        link = t / "klipper" / "klippy" / "plugins" / "oc_hello.py"
        self.run_cli("disable", "hello", "--no-restart")
        self.assertFalse(os.path.lexists(link))
        self.assertFalse((t / "config" / "plugins" / "hello.cfg").exists())
        self.run_cli("enable", "hello", "--no-restart")
        self.assertTrue(link.is_symlink())
        self.run_cli("remove", "hello", "--no-restart")
        self.assertFalse(os.path.lexists(link))
        self.assertFalse((t / "plugins" / "hello").exists())
        self.assertFalse((t / "config" / "plugins" / "moonraker" / "hello.conf").exists())
        # Moonraker's include must still match a file
        self.assertTrue((t / "config" / "plugins" / "moonraker" / oc.KEEP).is_file())

    def screen_plugin(self, **more):
        src = self.tmp / "tile"
        write(src / "happy" / "plugin.json", "{}")
        write(src / oc.MANIFEST, json.dumps(
            dict({"id": "tile", "name": "Tile", "version": "1.0.0", "happyscreen": "happy"}, **more)))
        return str(src)

    def test_happyscreen_plugin_is_linked_and_unlinked(self):
        src = self.screen_plugin()
        (self.tmp / "happyscreen").mkdir()
        mine = self.tmp / "happyscreen" / "plugins" / "mine"
        write(mine / "plugin.json", "{}")  # put there by hand
        for tunneled in ("", "1"):  # the touchscreen is on the printer either way
            with self.subTest(tunneled=tunneled), mock.patch.dict(os.environ, {"OC_TUNNELED": tunneled}):
                link = self.tmp / "happyscreen" / "plugins" / "tile"
                self.assertEqual(self.run_cli("install", src, "--no-restart"), 0)
                self.assertEqual(link.resolve(), (self.tmp / "plugins" / "tile" / "happy").resolve())
                self.assertEqual(oc.services_for(oc.load_manifest(src)), set())  # nothing to restart
                self.run_cli("disable", "tile", "--no-restart")
                self.assertFalse(os.path.lexists(link))
                self.run_cli("enable", "tile", "--no-restart")
                self.assertTrue(link.is_symlink())
                self.run_cli("remove", "tile", "--no-restart")
                self.assertFalse(os.path.lexists(link))
                self.assertTrue((mine / "plugin.json").is_file())

    def test_happyscreen_plugin_waits_for_happyscreen(self):
        self.assertEqual(self.run_cli("install", self.screen_plugin(), "--no-restart"), 0)
        self.assertFalse((self.tmp / "happyscreen").exists())
        (self.tmp / "happyscreen").mkdir()
        self.run_cli("sync", "--only", "moonraker")
        self.assertFalse((self.tmp / "happyscreen" / "plugins").exists())
        self.run_cli("sync", "--only", "klipper")
        self.assertTrue((self.tmp / "happyscreen" / "plugins" / "tile").is_symlink())

    def test_happyscreen_plugin_never_replaces_one_put_there_by_hand(self):
        own = self.tmp / "happyscreen" / "plugins" / "tile"
        write(own / "plugin.json", "mine")
        self.assertEqual(self.run_cli("install", self.screen_plugin(), "--no-restart"), 1)
        self.assertEqual((own / "plugin.json").read_text(), "mine")
        self.assertFalse((self.tmp / "plugins" / "tile").exists())

    def test_refuses_a_bad_happyscreen_folder(self):
        for bad in ("nowhere", "..", "/tmp", 5):
            src = self.screen_plugin(happyscreen=bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(oc.PluginError, "happyscreen"):
                oc.load_manifest(src)

    def test_refuses_name_of_builtin_module(self):
        other = self.tmp / "clash"
        self.make_plugin(other, pid="clash", module="probe.py")
        self.assertEqual(self.run_cli("install", str(other), "--no-restart"), 1)
        self.assertFalse(os.path.lexists(self.tmp / "klipper" / "klippy" / "plugins" / "probe.py"))
        # rolled back: nothing of it is left
        self.assertFalse((self.tmp / "plugins" / "clash").exists())
        self.assertFalse((self.tmp / "config" / "plugins" / "clash.cfg").exists())

    def test_module_names_can_have_capitals(self):
        other = self.tmp / "unit"
        self.make_plugin(other, pid="unit", module="AFC_Hello.py")
        self.assertEqual(self.run_cli("install", str(other), "--no-restart"), 0)
        self.assertTrue((self.tmp / "klipper" / "klippy" / "plugins" / "AFC_Hello.py").is_symlink())
        for bad in ("AFC-Hello.py", "AFC Hello.py", "AFC.Hello.py"):
            self.make_plugin(self.tmp / "bad", pid="bad", module=bad)
            with self.assertRaisesRegex(oc.PluginError, "module names"):
                oc.load_manifest(str(self.tmp / "bad"))

    def test_never_replaces_files_it_did_not_make(self):
        own = self.tmp / "klipper" / "klippy" / "plugins" / "oc_hello.py"
        write(own, "# someone's own module\n")
        self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 1)
        self.assertEqual(own.read_text(), "# someone's own module\n")
        self.assertFalse((self.tmp / "plugins" / "hello").exists())

    def test_rejects_paths_outside_the_plugin(self):
        data = json.loads((self.src / oc.MANIFEST).read_text())
        write(self.tmp / "outside.cfg", "")
        data["klipper_config"] = "../outside.cfg"
        (self.src / oc.MANIFEST).write_text(json.dumps(data))
        with self.assertRaisesRegex(oc.PluginError, "outside"):
            oc.load_manifest(str(self.src))

    def test_rejects_bad_id(self):
        data = json.loads((self.src / oc.MANIFEST).read_text())
        data["id"] = "../evil"
        (self.src / oc.MANIFEST).write_text(json.dumps(data))
        self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 1)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_git_install_adds_update_manager_and_updates(self):
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.src)], check=True)
        subprocess.run(g + ["-C", str(self.src), "add", "-A"], check=True)
        subprocess.run(g + ["-C", str(self.src), "commit", "-qm", "1"], check=True)
        self.assertEqual(self.run_cli("install", "file://" + str(self.src), "--no-restart"), 0)
        conf = (self.tmp / "config" / "plugins" / "moonraker" / "hello.conf").read_text()
        self.assertIn("[update_manager oc-plugin-hello]", conf)
        self.assertIn("primary_branch: main", conf)
        self.assertIn("managed_services: klipper moonraker", conf)
        data = json.loads((self.src / oc.MANIFEST).read_text())
        data["version"] = "1.1.0"
        (self.src / oc.MANIFEST).write_text(json.dumps(data))
        subprocess.run(g + ["-C", str(self.src), "commit", "-qam", "2"], check=True)
        self.assertEqual(self.run_cli("update", "hello", "--no-restart"), 0)
        self.assertEqual(oc.load_manifest(str(self.tmp / "plugins" / "hello"))["version"], "1.1.0")

    # ---- ZMOD plugins

    def test_installs_a_zmod_plugin_by_its_cfg(self):
        src = self.tmp / "zsrc" / "g28_tenz"
        write(src / "g28_tenz.cfg", "[gcode_macro G28_TENZ]\ngcode:\n  G28\n")
        write(src / "install.sh", "#!/bin/sh\nexit 1\n")
        self.assertEqual(self.run_cli("install", str(src), "--no-restart"), 0)
        link = self.tmp / "config" / "plugins" / "g28_tenz.cfg"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), (self.tmp / "plugins" / "g28_tenz" / "g28_tenz.cfg").resolve())
        plugins = json.loads((self.tmp / "plugins" / ".menu.json").read_text())["plugins"]
        self.assertEqual([(p["id"], p["label"]) for p in plugins], [("g28_tenz", "g28_tenz zmod (unofficial)")])
        self.assertIn("ZMOD plugin: its Klipper config only", plugins[0]["lines"])
        self.run_cli("disable", "g28_tenz", "--no-restart")
        self.assertFalse(os.path.lexists(link))
        self.run_cli("remove", "g28_tenz", "--no-restart")
        self.assertFalse((self.tmp / "plugins" / "g28_tenz").exists())

    def test_translated_zmod_plugin_uses_english(self):
        src = self.tmp / "zsrc" / "Cut_Filament"
        write(src / "en" / "cut_filament.cfg", "[gcode_macro CUT]\ngcode:\n  M400\n")
        write(src / "ru" / "cut_filament.cfg", "[gcode_macro CUT]\ngcode:\n  M400\n")
        self.assertEqual(self.run_cli("install", str(src), "--no-restart"), 0)
        link = self.tmp / "config" / "plugins" / "cut_filament.cfg"
        self.assertEqual(link.resolve(), (self.tmp / "plugins" / "cut_filament" / "en" / "cut_filament.cfg").resolve())

    def test_folder_without_manifest_or_zmod_cfg_is_refused(self):
        src = self.tmp / "zsrc" / "nothing"
        write(src / "other.cfg", "[gcode_macro X]\ngcode:\n  M400\n")
        self.assertEqual(self.run_cli("install", str(src), "--no-restart"), 1)
        self.assertFalse((self.tmp / "plugins" / "nothing").exists())

    # ---- OC_PLUGINS dialog

    def menu(self):
        """The generated config as Klipper reads it, and what a command of its module puts on the screen."""
        import configparser
        path = self.tmp / "config" / "plugins" / oc.MENU
        cfg = configparser.RawConfigParser(strict=False, inline_comment_prefixes=(";", "#"))
        cfg.read_string(path.read_text())
        link = self.tmp / "klipper" / "klippy" / "plugins" / "oc_plugin_menu.py"
        spec = importlib.util.spec_from_file_location("oc_plugin_menu", link)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        commands, shown, timers = {}, [], []
        gcode = mock.Mock(error=RuntimeError, register_command=commands.__setitem__, respond_raw=shown.append,
                          respond_info=shown.append)
        self.print_state = "standby"
        stats = mock.Mock(get_status=lambda now: {"state": self.print_state})
        reactor = mock.Mock(NEVER=9e9, NOW=0., monotonic=lambda: 0.,
                            register_timer=lambda look, when: timers.append(look))
        config = mock.Mock()
        config.get = lambda key: cfg.get("oc_plugin_menu", key)
        config.get_printer.return_value = mock.Mock(
            get_reactor=lambda: reactor, lookup_object=lambda name, *d: {"gcode": gcode, "print_stats": stats}[name])
        # this checkout's oc-plugin script
        script = MODULE.parent / "oc-plugin"
        module.OC_PLUGIN = str(script)
        module.load_config(config)

        def finish():
            """What the job said and the dialog at its end."""
            del shown[:]
            look, end = timers.pop(), time.time() + 30
            while look(0.) != reactor.NEVER:
                self.assertLess(time.time(), end, shown)
                time.sleep(.05)
            return list(shown)

        def run(command, **params):
            macro = "gcode_macro " + command
            if cfg.has_section(macro):
                command = cfg.get(macro, "gcode").strip()
            del shown[:]
            commands[command](mock.Mock(error=RuntimeError, get=lambda k, d=None: params.get(k, d)))
            return list(shown)
        run.finish = finish
        return run

    def test_menu_lists_plugins(self):
        manifest = json.loads((self.src / oc.MANIFEST).read_text())
        manifest["description"] = 'Says "hi" #1; a|b'
        manifest["author"] = "Someone"
        (self.src / oc.MANIFEST).write_text(json.dumps(manifest))
        self.run_cli("install", str(self.src), "--no-restart")
        run = self.menu()
        lines = run("OC_PLUGINS")
        self.assertEqual((lines[0], lines[1], lines[-1]),
                         ("// action:prompt_end", "// action:prompt_begin Plugins (1)", "// action:prompt_show"))
        self.assertIn("// action:prompt_button Hello 1.0.0 (unofficial)|OC_PLUGIN_INFO ID=hello|warning", lines)
        info = run("OC_PLUGIN_INFO", ID="HELLO")
        self.assertIn("// action:prompt_begin Hello", info)
        self.assertIn("// action:prompt_text Says 'hi' #1; a/b", info)
        self.assertIn("// action:prompt_text By Someone", info)
        self.assertIn("// action:prompt_text Adds: Klipper module oc_hello; Klipper config; Moonraker component "
                      "oc_hello; Moonraker config", info)
        self.assertIn("// action:prompt_footer_button Back|OC_PLUGINS", info)
        with self.assertRaises(RuntimeError):
            run("OC_PLUGIN_INFO", ID="nope")
        self.assertEqual(run("_OC_PLUGINS_CLOSE"), ["// action:prompt_end"])

    def test_menu_shows_disabled_broken_and_none(self):
        self.run_cli("sync")
        self.assertTrue(any("No plugins are installed" in l for l in self.menu()("OC_PLUGINS")))
        self.run_cli("install", str(self.src), "--no-restart")
        self.run_cli("disable", "hello", "--no-restart")
        write(self.tmp / "plugins" / "junk" / oc.MANIFEST, "{not json")
        self.run_cli("sync")
        run = self.menu()
        lines = run("OC_PLUGINS")
        self.assertIn("// action:prompt_button Hello 1.0.0 (unofficial) (disabled)|OC_PLUGIN_INFO ID=hello", lines)
        self.assertIn("// action:prompt_button junk (broken)|OC_PLUGIN_INFO ID=junk|error", lines)
        self.assertIn("// action:prompt_button Turn on|OC_PLUGIN_ENABLE ID=hello|primary", run("OC_PLUGIN_INFO", ID="hello"))
        self.assertIn("// action:prompt_button Remove|_OC_PLUGIN_REMOVE ID=junk|error", run("OC_PLUGIN_INFO", ID="junk"))
        # a regular file, so pruning plugin links leaves it alone
        self.assertFalse((self.tmp / "config" / "plugins" / oc.MENU).is_symlink())

    def test_market_follows_the_catalog_without_a_restart_and_stays_out_of_the_config(self):
        self.run_cli("sync")
        run = self.menu()
        entries = [{"id": "late", "name": "Late", "url": "https://example.com/late", "description": "Added later"}]
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = json.dumps({"plugins": entries}).encode()
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": "https://example.invalid/catalog.json"}), \
                mock.patch.object(oc.urllib.request, "urlopen", return_value=resp), mock.patch("sys.stdout"):
            self.run_cli("search")
        self.assertIn("// action:prompt_begin Unofficial plugins (1)", run("OC_PLUGIN_UNOFFICIAL"))
        self.assertIn("// action:prompt_text Added later", run("OC_PLUGIN_MARKET_INFO", ID="late"))
        self.assertNotIn("Late", (self.tmp / "config" / "plugins" / oc.MENU).read_text())

    def test_switchhost_asks_first(self):
        self.run_cli("sync")
        run = self.menu()
        said = run("_OC_SWITCHHOST")
        self.assertIn("// action:prompt_button Move Klipper|switchhost host=printer CONFIRM=1|warning", said)
        self.assertIn("// action:prompt_button Move Klipper|switchhost host=printer CONFIRM=1|warning",
                      run("_OC_SWITCHHOST", HOST="printer"))
        for bad in ("sbc", "other"):
            with self.assertRaises(RuntimeError):
                run("_OC_SWITCHHOST", HOST=bad)

    def test_switchhost_is_only_there_with_two_machines(self):
        cfg = self.tmp / "config" / "plugins" / oc.MENU
        self.run_cli("sync")
        self.assertNotIn("switchhost", cfg.read_text())

    def test_switchscreen_macro(self):
        script = self.tmp / "oc-switchscreen"
        write(script, 'echo "asked for $1"; [ "$1" != helix ]\n')
        with mock.patch.dict(os.environ, {"OC_SWITCHSCREEN": str(script), "OC_HOST": "printer"}):
            self.run_cli("sync")
            run = self.menu()
            self.assertIn("// action:prompt_button HappyScreen|switchscreen screen=happy|primary", run("_OC_SWITCHSCREEN"))
            with self.assertRaisesRegex(RuntimeError, "screen is"):
                run("_OC_SWITCHSCREEN", SCREEN="other")
            run("_OC_SWITCHSCREEN", SCREEN="GRUMPY")
            said = run.finish()
            self.assertIn("// action:prompt_text asked for grumpy", said)
            self.assertIn("// action:prompt_begin Switching to GrumpyScreen: done", said)
            run("_OC_SWITCHSCREEN", SCREEN="helixscreen")
            self.assertTrue(any("it didn't work" in line for line in run.finish()))

    def test_config_sync_is_offered_once_the_tunnel_worked(self):
        menu = self.tmp / "config" / "plugins" / oc.MENU
        with mock.patch.dict(os.environ, {"OC_HOST": "sbc", "OC_INSTALL_MODE": "sbc"}):
            self.run_cli("sync")
            self.assertNotIn("OC_CONFIG_SYNC", menu.read_text())
            p = oc.Paths()
            with mock.patch.object(oc, "_api", return_value={"result": {"state": "startup"}}):
                self.assertFalse(oc.tunnel_seen(p))
            with mock.patch.object(oc, "_api", return_value={"result": {"state": "ready"}}):
                self.assertTrue(oc.tunnel_seen(p))
            self.assertTrue(oc.tunnel_seen(p))      # also when Klipper is off
            self.assertIn("[gcode_macro OC_CONFIG_SYNC]", menu.read_text())
            run = self.menu()
            self.assertTrue(any("USB cable" in line for line in run("_OC_CONFIG_SYNC")))
            write(self.tmp / "plugins" / ".link.json", '{"key": "ab", "address": "127.0.0.1"}')
            self.assertTrue(any("OC_CONFIG_SYNC TO=PRINTER" in line for line in run("_OC_CONFIG_SYNC")))
            self.assertTrue(any("OC_CONFIG_SYNC FROM=PRINTER CONFIRM=1" in line
                                for line in run("_OC_CONFIG_SYNC", FROM="printer")))
            with self.assertRaisesRegex(RuntimeError, "Use one of"):
                run("_OC_CONFIG_SYNC", TO="PRINTER", AUTO="1")
            run("_OC_CONFIG_SYNC", AUTO="0")
            run.finish()
            self.assertIs(oc.oc_config.read_status(p)["auto"], False)
        with mock.patch.dict(os.environ, {"OC_HOST": "printer"}):
            self.assertFalse(oc.tunnel_seen(oc.Paths()))    # a printer that runs Klipper itself

    def test_install_and_remove_from_the_dialogs(self):
        with self.write_catalog([{"id": "hello", "name": "Hello", "url": str(self.src)}]):
            write(pathlib.Path(oc.Paths().catalog_cache), (self.tmp / "catalog.json").read_text())
            self.run_cli("sync")
            run = self.menu()
            install = "_OC_PLUGIN_INSTALL ID=hello CONFIRM=1"
            # nobody checked an unofficial one: the macro alone only asks
            asked = run("_OC_PLUGIN_INSTALL", ID="hello")
            self.assertIn("// action:prompt_button Install|%s|warning" % install, asked)
            self.assertTrue(any("Unofficial" in line for line in asked), asked)
            self.assertFalse((self.tmp / "plugins" / "hello").exists())
            with self.assertRaisesRegex(RuntimeError, "No plugin with ID newer in the catalog"):
                run("_OC_PLUGIN_INSTALL", ID="newer", CONFIRM="1")

            self.assertIn("// action:prompt_begin Installing Hello", run("_OC_PLUGIN_INSTALL", ID="HELLO", CONFIRM="1"))
            with self.assertRaisesRegex(RuntimeError, "still busy with installing Hello"):
                run("_OC_PLUGIN_UPDATE")
            said = run.finish()
            self.assertIn("// action:prompt_begin Installing Hello: done", said)
            self.assertIn("// action:prompt_text Installed Hello 1.0.0", said)
            self.assertTrue(any("Moonraker and Klipper have to restart" in line for line in said), said)
            self.assertIn("// action:prompt_button Restart now|OC_PLUGIN_RESTART|primary", said)
            self.assertTrue((self.tmp / "klipper" / "klippy" / "plugins" / "oc_hello.py").is_symlink())
            self.assertIn("// action:prompt_button Restart to finish|OC_PLUGIN_RESTART|warning", run("OC_PLUGINS"))

            run("_OC_PLUGIN_INSTALL", ID="hello", CONFIRM="1")          # what went wrong is on the screen too
            said = run.finish()
            self.assertIn("// action:prompt_begin Installing Hello: it didn't work", said)
            self.assertTrue(any("prompt_text error: hello is already installed" in line for line in said), said)

            self.assertIn("// action:prompt_begin Remove Hello?", run("_OC_PLUGIN_REMOVE", ID="hello"))
            self.assertTrue((self.tmp / "plugins" / "hello").exists())
            run("_OC_PLUGIN_REMOVE", ID="hello", CONFIRM="1")
            self.assertIn("// action:prompt_text Removed hello", run.finish())
            self.assertFalse((self.tmp / "plugins" / "hello").exists())

    def test_dialogs_refuse_during_a_print_and_anything_but_an_id(self):
        self.run_cli("install", str(self.src), "--no-restart")
        run = self.menu()
        for state in ("printing", "paused"):
            self.print_state = state
            for command in ("_OC_PLUGIN_INSTALL", "_OC_PLUGIN_UPDATE", "_OC_PLUGIN_REMOVE", "OC_PLUGIN_DISABLE"):
                with self.assertRaisesRegex(RuntimeError, "Not while printing"):
                    run(command, ID="hello", CONFIRM="1")
        self.print_state = "standby"
        for wrong in ("https://evil.example/x.git", "--force", "../src", str(self.src), "a b"):
            with self.assertRaisesRegex(RuntimeError, "ID is a plugin's name"):
                run("_OC_PLUGIN_INSTALL", ID=wrong, CONFIRM="1")
        self.assertIn("// action:prompt_begin Plugins (1)", run("_OC_PLUGIN_REMOVE"))       # no ID: choose one

    def test_dialogs_work_in_folders_that_are_not_the_usual_ones(self):
        """An SBC's Klipper isn't started with the folders that its oc-plugin command knows."""
        self.run_cli("install", str(self.src), "--no-restart")
        run = self.menu()
        home = self.tmp / "home"
        home.mkdir()
        klipper = {k: v for k, v in os.environ.items() if not k.startswith("OC_")}
        with mock.patch.dict(os.environ, dict(klipper, HOME=str(home)), clear=True):
            run("OC_PLUGIN_DISABLE", ID="hello")
            said = run.finish()
        self.assertIn("// action:prompt_begin Turning off hello: done", said)
        self.assertFalse((self.tmp / "config" / "plugins" / "hello.cfg").exists())
        self.assertFalse((self.tmp / "klipper" / "klippy" / "plugins" / "oc_hello.py").exists())
        self.assertEqual(list(home.iterdir()), [])

    def test_one_job_at_a_time_and_it_leaves_the_restart_to_the_button(self):
        with mock.patch.object(oc, "_api") as api:
            self.assertEqual(self.run_cli("--job", "install", str(self.src)), 0)
        api.assert_not_called()
        self.assertEqual(json.loads((self.tmp / "plugins" / ".job.json").read_text()), {"restart": ["klipper", "moonraker"]})
        lock = oc.start_job(oc.Paths())
        with mock.patch("sys.stderr") as err:
            self.assertEqual(self.run_cli("--job", "remove", "hello"), 1)
        self.assertIn("still being changed", "".join(c.args[0] for c in err.write.call_args_list))
        lock.close()
        answers = {"print_stats": {"state": "standby"}}
        with mock.patch.object(oc, "_api", return_value={"result": {"status": answers}}) as api, \
                mock.patch.object(oc.time, "sleep"):
            self.assertEqual(self.run_cli("--job", "restart-services", "klipper", "moonraker"), 0)
        posts = [c.args[1] for c in api.call_args_list if "restart" in c.args[1]]
        self.assertEqual([p.rsplit("=")[-1] for p in posts], ["moonraker", "klipper"])

    def test_unofficial_plugins_have_a_screen_of_their_own(self):
        entries = [{"id": "ours", "name": "Ours", "official": True, "url": "https://github.com/FlashForge-C5-Modding-Group/ours"},
                   {"id": "theirs", "name": "Theirs", "official": False, "url": "https://example.com/theirs"}]
        write(pathlib.Path(oc.Paths().catalog_cache), json.dumps({"plugins": entries}))
        self.run_cli("sync")
        run = self.menu()
        first, second = "\n".join(run("OC_PLUGIN_MARKET")), "\n".join(run("OC_PLUGIN_UNOFFICIAL"))
        self.assertIn("begin Official plugins (1)", first)
        self.assertIn("Ours|", first)
        self.assertNotIn("Theirs", first)
        self.assertIn("footer_button Unofficial|OC_PLUGIN_UNOFFICIAL", first)
        self.assertIn("Theirs|", second)
        self.assertNotIn("Ours|", second)
        self.assertIn("They can be dangerous", second)
        self.assertIn("// action:prompt_footer_button Back|OC_PLUGIN_UNOFFICIAL", run("OC_PLUGIN_MARKET_INFO", ID="theirs"))

        # installed: official only with the address of the official one
        manifest = json.loads((self.src / oc.MANIFEST).read_text())
        manifest["id"] = "ours"
        (self.src / oc.MANIFEST).write_text(json.dumps(manifest))
        self.run_cli("install", str(self.src), "--no-restart")
        for origin, says in (("https://github.com/flashforge-c5-modding-group/ours.git", "Official"),
                             ("https://github.com/someone/ours.git", "Unofficial")):
            with mock.patch.object(oc, "git_info", return_value={"origin": origin, "branch": "main", "commit": "abc"}):
                plugin = oc.plugin_summaries(oc.Paths())[0]
            self.assertTrue(plugin["lines"][0].startswith(says + " plugin"), plugin)
            self.assertEqual("(unofficial)" in plugin["label"], says == "Unofficial")

    def test_no_menu_config_without_its_module(self):
        """Klipper refuses to start on a section it has no module for."""
        path = self.tmp / "config" / "plugins" / oc.MENU
        with mock.patch.object(oc, "MENU_MODULE", str(self.tmp / "oc_plugin_menu.py")):
            self.run_cli("sync")
            self.assertNotIn("[", path.read_text())
        link = self.tmp / "klipper" / "klippy" / "plugins" / "oc_plugin_menu.py"
        link.symlink_to(self.tmp / "moved" / "oc_plugin_menu.py")          # one that leads nowhere
        self.run_cli("sync")
        self.assertIn("[oc_plugin_menu]", path.read_text())
        self.assertTrue(link.is_file())

    # ---- compatibility

    def set_requires(self, root, req):
        data = json.loads((root / oc.MANIFEST).read_text())
        data["requires"] = req
        (root / oc.MANIFEST).write_text(json.dumps(data))

    def test_requires_refuses_the_wrong_model_unless_forced(self):
        self.set_requires(self.src, {"models": ["Creator5Pro"]})
        with mock.patch.dict(os.environ, {"OC_PRINTER_MODEL": "Creator5"}):
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 1)
            self.assertFalse((self.tmp / "plugins" / "hello").exists())
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart", "--force"), 0)
        with mock.patch.dict(os.environ, {"OC_PRINTER_MODEL": "Creator5Pro"}):
            self.run_cli("remove", "hello", "--no-restart")
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)

    def test_requires_refuses_the_wrong_mode(self):
        self.set_requires(self.src, {"modes": ["soc"]})
        with mock.patch.dict(os.environ, {"OC_INSTALL_MODE": "sbc"}):
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 1)
        with mock.patch.dict(os.environ, {"OC_INSTALL_MODE": "soc"}):
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)

    def meminfo(self, kb):
        path = self.tmp / "meminfo"
        write(path, "MemTotal:       %d kB\nMemFree:         100000 kB\n" % kb)
        return mock.patch.object(oc, "MEMINFO", str(path))

    def test_requires_refuses_a_256_mb_printer_unless_forced(self):
        # 229,000 kB is the 256 MB unit, 484,000 kB the 512 MB one
        self.set_requires(self.src, {"memory_mb": 512})
        with self.meminfo(229000):
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 1)
            self.assertFalse((self.tmp / "plugins" / "hello").exists())
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart", "--force"), 0)
            self.run_cli("remove", "hello", "--no-restart")
        with self.meminfo(484000):
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)

    def test_requires_accepts_a_256_mb_plugin_anywhere(self):
        self.set_requires(self.src, {"memory_mb": 256})
        with self.meminfo(229000):
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)

    def test_memory_requirement_must_be_256_or_512(self):
        for bad in (128, "512", 0):
            self.set_requires(self.src, {"memory_mb": bad})
            with self.assertRaisesRegex(oc.PluginError, "memory_mb"):
                oc.load_manifest(str(self.src))

    def test_model_comes_from_printer_model_cfg(self):
        p = oc.Paths()
        for text, model in (("# Written at boot: Creator 5 Pro\n[include printer.pro.cfg]\n", "Creator5Pro"),
                            ("# Written at boot: Creator 5 (no chamber heater)\n", "Creator5"),
                            ("# Written at boot: model unknown, assumed Creator 5 Pro\n", None)):
            write(self.tmp / "config" / "printer.model.cfg", text)
            with mock.patch.object(oc, "STOCK_SCRIPTS", ()):
                self.assertEqual(oc.printer_model(p), model)

    def test_bad_requires_is_rejected(self):
        for req in ({"models": ["Creator6"]}, {"modes": []}, {"cpu": ["x"]}, ["soc"]):
            self.set_requires(self.src, req)
            with self.assertRaises(oc.PluginError):
                oc.load_manifest(str(self.src))

    def test_update_keeps_the_old_version_when_the_new_one_is_incompatible(self):
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.src)], check=True)
        subprocess.run(g + ["-C", str(self.src), "add", "-A"], check=True)
        subprocess.run(g + ["-C", str(self.src), "commit", "-qm", "1"], check=True)
        self.assertEqual(self.run_cli("install", "file://" + str(self.src), "--no-restart"), 0)
        self.set_requires(self.src, {"modes": ["soc"]})
        subprocess.run(g + ["-C", str(self.src), "commit", "-qam", "2"], check=True)
        installed = self.tmp / "plugins" / "hello"
        with mock.patch.dict(os.environ, {"OC_INSTALL_MODE": "sbc"}):
            self.assertEqual(self.run_cli("update", "hello", "--no-restart"), 0)
        self.assertEqual(oc.load_manifest(str(installed))["requires"], {})
        (self.src / oc.MANIFEST).write_text("{broken")
        subprocess.run(g + ["-C", str(self.src), "commit", "-qam", "3"], check=True)
        self.assertEqual(self.run_cli("update", "hello", "--no-restart"), 0)
        self.assertEqual(oc.load_manifest(str(installed))["requires"], {})

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_update_follows_a_rewritten_history(self):
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.src)], check=True)
        subprocess.run(g + ["-C", str(self.src), "add", "-A"], check=True)
        subprocess.run(g + ["-C", str(self.src), "commit", "-qm", "old"], check=True)
        self.assertEqual(self.run_cli("install", "file://" + str(self.src), "--no-restart"), 0)
        installed = self.tmp / "plugins" / "hello"
        write(installed / "data" / "settings.json", "{}")        # untracked user data survives
        # the upstream history is replaced by one fresh commit, as after a force push of an orphan branch
        subprocess.run(g + ["-C", str(self.src), "checkout", "-q", "--orphan", "fresh"], check=True)
        data = json.loads((self.src / oc.MANIFEST).read_text())
        data["version"] = "2.0.0"
        (self.src / oc.MANIFEST).write_text(json.dumps(data))
        subprocess.run(g + ["-C", str(self.src), "add", "-A"], check=True)
        subprocess.run(g + ["-C", str(self.src), "commit", "-qm", "fresh"], check=True)
        subprocess.run(g + ["-C", str(self.src), "branch", "-q", "-M", "fresh", "main"], check=True)
        self.assertEqual(self.run_cli("update", "hello", "--no-restart"), 0)
        self.assertEqual(oc.load_manifest(str(installed))["version"], "2.0.0")
        self.assertTrue((installed / "data" / "settings.json").exists())
        # an edit to a tracked file blocks the reset instead of being thrown away
        subprocess.run(g + ["-C", str(self.src), "checkout", "-q", "--orphan", "again"], check=True)
        subprocess.run(g + ["-C", str(self.src), "commit", "-qm", "again"], check=True)
        subprocess.run(g + ["-C", str(self.src), "branch", "-q", "-M", "again", "main"], check=True)
        edited = (installed / oc.MANIFEST).read_text() + "\n"
        (installed / oc.MANIFEST).write_text(edited)
        self.assertNotEqual(self.run_cli("update", "hello", "--no-restart"), 0)
        self.assertEqual((installed / oc.MANIFEST).read_text(), edited)

    # ---- plugins whose repository moved

    def installed_from(self, origin):
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.src)], check=True)
        subprocess.run(g + ["-C", str(self.src), "add", "-A"], check=True)
        subprocess.run(g + ["-C", str(self.src), "commit", "-qm", "1"], check=True)
        self.assertEqual(self.run_cli("install", "file://" + str(self.src), "--no-restart"), 0)
        self.root = str(self.tmp / "plugins" / "hello")
        oc.git("remote", "set-url", "origin", origin, cwd=self.root)

    def github(self, *answers):
        """Each answer: the address GitHub ends up at, or what goes wrong."""
        opened = []
        for a in answers:
            r = mock.MagicMock()
            r.__enter__.return_value.geturl.return_value = a
            opened.append(a if isinstance(a, Exception) else r)
        return mock.patch.object(oc.urllib.request, "urlopen", side_effect=opened)

    def origin(self):
        return oc.git("remote", "get-url", "origin", cwd=self.root)

    def test_boot_follows_a_renamed_repository(self):
        self.installed_from("https://github.com/some-group/old-name.git")
        down = oc.urllib.error.URLError("no network yet")
        with self.github(down, down, "https://github.com/some-group/new-name"), mock.patch.object(oc.time, "sleep"):
            oc.follow_moves(oc.Paths())
        self.assertEqual(self.origin(), "https://github.com/some-group/new-name.git")
        self.assertEqual(self.run_cli("sync", "--only", "moonraker"), 0)
        conf = (self.tmp / "config" / "plugins" / "moonraker" / "hello.conf").read_text()
        self.assertIn("origin: https://github.com/some-group/new-name.git\n", conf)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_plugin_updates_itself(self):
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.src)], check=True)
        data = json.loads((self.src / oc.MANIFEST).read_text())
        data.update(startup=[{"name": "main", "exec": "main.sh"}], scripts={"update": "update.sh"})

        def version(number, then):
            write(self.src / oc.MANIFEST, json.dumps(dict(data, version=number)))
            write(self.src / "main.sh", 'echo "%s" >> "$OC_PLUGIN_DATA/ran"\n%s\nexec sleep 60\n' % (number, then))
            write(self.src / "update.sh", 'echo "from the script"\necho "script" >> "$OC_PLUGIN_DATA/ran"\n')
            subprocess.run(g + ["-C", str(self.src), "add", "-A"], check=True)
            subprocess.run(g + ["-C", str(self.src), "commit", "-qm", number], check=True)
        version("1.0.0", 'until [ -e "$OC_PLUGIN_DATA/go" ]; do sleep 0.1; done\n"%s" "%s" update "$OC_PLUGIN_ID" --no-restart | cat'
                % (sys.executable, MODULE))
        self.addCleanup(self.run_cli, "stop", "hello")
        self.assertEqual(self.run_cli("install", "file://%s" % self.src, "--no-restart"), 0)
        version("2.0.0", "")
        folder = self.tmp / "plugins" / ".data" / "hello"
        write(folder / "go", "")
        for _ in range(100):
            if "2.0.0" in (folder / "ran").read_text() if (folder / "ran").exists() else False:
                break
            time.sleep(0.1)
        self.assertEqual((folder / "ran").read_text().split(), ["1.0.0", "script", "2.0.0"])
        p = oc.Paths()
        with open(oc.log_path(p, "hello", "main")) as f:
            self.assertIn("from the script", f.read())
        self.assertTrue(oc.item_pid(p, "hello", "main"))

    def test_update_follows_a_renamed_repository(self):
        self.installed_from("https://github.com/some-group/old-name")
        with self.github("https://github.com/some-group/new-name"), mock.patch.object(oc, "pull"):
            self.assertEqual(self.run_cli("update", "hello", "--no-restart"), 0)
        self.assertEqual(self.origin(), "https://github.com/some-group/new-name")

    def test_origin_stays_when_the_repository_did_not_move(self):
        old = "https://github.com/some-group/old-name.git"
        self.installed_from(old)
        gone = oc.urllib.error.HTTPError(old, 404, "Not Found", {}, None)
        for answer in (old[:-4], "https://github.com/Some-Group/Old-Name", gone,
                       "https://github.com/login?return_to=x", "https://example.com/some-group/new-name"):
            with self.github(answer), mock.patch.object(oc.time, "sleep", side_effect=AssertionError("retried")):
                oc.follow_moves(oc.Paths())
            self.assertEqual(self.origin(), old, answer)

    def test_gives_up_quietly_without_a_network(self):
        old = "https://github.com/some-group/old-name.git"
        self.installed_from(old)
        with self.github(*[OSError("down")] * 3), mock.patch.object(oc.time, "sleep"):
            oc.follow_moves(oc.Paths(), tries=3)
        self.assertEqual(self.origin(), old)

    # ---- catalog

    def write_catalog(self, entries):
        path = self.tmp / "catalog.json"
        path.write_text(json.dumps({"plugins": entries}))
        return mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": str(path)})

    def test_install_by_catalog_id(self):
        with self.write_catalog([{"id": "hello", "name": "Hello", "official": True, "url": str(self.src)}]):
            self.assertEqual(self.run_cli("install", "hello", "--no-restart"), 0)
            self.assertTrue((self.tmp / "plugins" / "hello").is_dir())
            self.assertEqual(self.run_cli("install", "nope", "--no-restart"), 1)

    def test_catalog_requires_is_checked_before_downloading(self):
        entry = {"id": "hello", "url": "https://example.invalid/hello.git", "requires": {"modes": ["soc"]}}
        with self.write_catalog([entry]), mock.patch.dict(os.environ, {"OC_INSTALL_MODE": "sbc"}), \
                mock.patch.object(oc, "git", side_effect=AssertionError("cloned")):
            self.assertEqual(self.run_cli("install", "hello", "--no-restart"), 1)

    def test_search_splits_official_and_unofficial(self):
        entries = [{"id": "hello", "name": "Hello", "official": True, "url": "u1", "description": "says hello"},
                   {"id": "other", "name": "Other", "url": "u2", "note": "run its setup"}]
        with self.write_catalog(entries), mock.patch("sys.stdout") as out:
            self.assertEqual(self.run_cli("search"), 0)
        text = "".join(c.args[0] for c in out.write.call_args_list)
        self.assertLess(text.index("Official"), text.index("hello"))
        self.assertLess(text.index("hello"), text.index("Unofficial"))
        self.assertLess(text.index("Unofficial"), text.index("other"))
        self.assertIn("run its setup", text)
        with self.write_catalog(entries), mock.patch("sys.stdout") as out:
            self.run_cli("search", "says")
        self.assertNotIn("other", "".join(c.args[0] for c in out.write.call_args_list))

    def test_shipped_catalog_is_valid(self):
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": oc.CATALOG}):
            entries = oc.load_catalog(oc.Paths())
        ids = [e["id"] for e in entries]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(any(e["official"] for e in entries))

    def test_catalog_is_downloaded_and_cached(self):
        body = json.dumps({"plugins": [{"id": "fresh", "url": "u"}]}).encode()
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = body
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": "https://example.invalid/catalog.json"}):
            with mock.patch.object(oc.urllib.request, "urlopen", return_value=resp):
                self.assertEqual([e["id"] for e in oc.load_catalog(oc.Paths())], ["fresh"])
            # offline: the last download is used
            with mock.patch.object(oc.urllib.request, "urlopen", side_effect=OSError("offline")), \
                    mock.patch("sys.stderr"):
                self.assertEqual([e["id"] for e in oc.load_catalog(oc.Paths())], ["fresh"])
                (self.tmp / "plugins" / ".catalog.json").unlink()
                # nothing downloaded yet: the shipped copy
                self.assertIn("sep-ai", [e["id"] for e in oc.load_catalog(oc.Paths())])

    def test_folder_catalog_loads_official_and_unofficial(self):
        root = self.tmp / "plugin-catalog"
        write(root / "official" / "hello" / oc.CATALOG_MANIFEST,
              json.dumps({"id": "hello", "official": True, "url": "u1"}))
        write(root / "unofficial" / "other" / oc.CATALOG_MANIFEST,
              json.dumps({"id": "other", "official": False, "url": "u2", "note": "n"}))
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": str(root)}):
            entries = oc.load_catalog(oc.Paths())
        self.assertEqual([(e["id"], e["official"]) for e in entries],
                         [("hello", True), ("other", False)])

    def test_folder_catalog_sets_official_from_folder(self):
        root = self.tmp / "plugin-catalog"
        manifest = root / "official" / "hello" / oc.CATALOG_MANIFEST
        write(manifest, json.dumps({"id": "other", "url": "u"}))
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": str(root)}):
            with self.assertRaises(oc.PluginError):
                oc.load_catalog(oc.Paths())
        write(manifest, json.dumps({"id": "hello", "official": False, "url": "u"}))
        write(root / "unofficial" / "other" / oc.CATALOG_MANIFEST,
              json.dumps({"id": "other", "official": True, "url": "u2"}))
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": str(root)}):
            entries = oc.load_catalog(oc.Paths())
        self.assertEqual([(e["id"], e["official"]) for e in entries],
                         [("hello", True), ("other", False)])

    def test_repo_catalog_is_downloaded_and_cached(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for path, entry in (
                    ("plugin-catalog-main/official/hello/opencreator-plugin.json",
                     {"id": "hello", "official": True, "url": "u1"}),
                    ("plugin-catalog-main/unofficial/other/opencreator-plugin.json",
                     {"id": "other", "official": False, "url": "u2"})):
                data = json.dumps(entry).encode()
                info = tarfile.TarInfo(path)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = buf.getvalue()
        with mock.patch.dict(os.environ, {"OC_PLUGIN_CATALOG": "https://github.com/example/plugin-catalog"}):
            with mock.patch.object(oc.urllib.request, "urlopen", return_value=resp) as urlopen:
                entries = oc.load_catalog(oc.Paths())
            self.assertEqual([(e["id"], e["official"]) for e in entries],
                             [("hello", True), ("other", False)])
            self.assertEqual(urlopen.call_args[0][0],
                             "https://codeload.github.com/example/plugin-catalog/tar.gz/refs/heads/main")
            with mock.patch.object(oc.urllib.request, "urlopen", side_effect=OSError("offline")), \
                    mock.patch("sys.stderr"):
                self.assertEqual([e["id"] for e in oc.load_catalog(oc.Paths())], ["hello", "other"])

    # ---- tunneled

    def test_tunneled_printer_is_sbc_and_links_nothing(self):
        with mock.patch.dict(os.environ, {"OC_TUNNELED": "1", "OC_INSTALL_MODE": ""}),                 mock.patch.object(oc, "TUNNELED", "/nonexistent"):
            del os.environ["OC_INSTALL_MODE"]
            self.assertEqual(oc.Paths().mode, "sbc")
            self.set_requires(self.src, {"modes": ["soc", "sbc"]})
            self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)
        self.assertFalse((self.tmp / "klipper" / "klippy" / "plugins" / "oc_hello.py").exists())
        self.assertNotIn("plugins", (self.tmp / "config" / "printer.cfg").read_text())

    def test_printer_only_plugin_is_refused_on_the_sbc(self):
        entry = {"id": "hello", "url": str(self.src), "install_on": "printer", "requires": {"modes": ["soc", "sbc"]}}
        self.set_requires(self.src, {"modes": ["soc", "sbc"]})
        data = json.loads((self.src / oc.MANIFEST).read_text())
        data["install_on"] = "printer"
        (self.src / oc.MANIFEST).write_text(json.dumps(data))
        with self.write_catalog([entry]):
            with mock.patch.dict(os.environ, {"OC_HOST": "sbc"}):
                for source in ("hello", str(self.src)):      # from the catalog, and from its own manifest
                    with mock.patch("sys.stderr") as err:
                        self.assertEqual(self.run_cli("install", source, "--no-restart"), 1)
                    self.assertIn("runs on the printer itself", "".join(c.args[0] for c in err.write.call_args_list))
                p = oc.Paths()
                oc.load_catalog(p)
                shown = oc.market_summaries(p)[0]
                self.assertIn("(on the printer)", shown["label"])
                self.assertTrue(any("not on the SBC" in line for line in shown["lines"]), shown)
            with mock.patch.dict(os.environ, {"OC_TUNNELED": "1"}):
                self.assertEqual(oc.Paths().host, "printer")
                self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)

    def test_unknown_catalog_keys_are_ignored(self):
        with self.write_catalog([{"id": "hello", "url": "u1", "install_on": "moon", "later": 1}]):
            self.assertEqual([e["id"] for e in oc.load_catalog(oc.Paths())], ["hello"])

    def test_search_says_where_it_runs(self):
        entries = [{"id": "hello", "url": "u1", "requires": {"modes": ["soc"]}},
                   {"id": "other", "url": "u2"}]
        with self.write_catalog(entries), mock.patch("sys.stdout") as out:
            self.run_cli("search")
        text = "".join(c.args[0] for c in out.write.call_args_list)
        self.assertIn("runs on: SoC\n", text)
        self.assertIn("runs on: SoC, SBC", text)

    def test_moonraker_url_is_saved_for_tunneled_plugins(self):
        with mock.patch.dict(os.environ, {"OC_TUNNELED": "1"}):
            del os.environ["OC_MOONRAKER_URL"]
            self.assertEqual(self.run_cli("moonraker", "nonsense"), 1)
            self.assertEqual(self.run_cli("moonraker", "http://10.0.0.5:7125/"), 0)
            self.assertEqual(oc.Paths().url, "http://10.0.0.5:7125")
            one = [("http://10.0.0.9:7125", "pi")]
            with mock.patch.object(oc, "is_tunnel_moonraker", lambda url: False),                     mock.patch.object(oc, "find_tunnels", lambda: one):
                self.assertEqual(self.run_cli("moonraker", "--find"), 0)
            self.assertEqual(oc.Paths().url, "http://10.0.0.9:7125")

    def test_several_tunnel_sbcs(self):
        two = [("http://10.0.0.7:7125", "pi-a"), ("http://10.0.0.9:7125", "pi-b")]
        with mock.patch.dict(os.environ, {"OC_TUNNELED": "1"}),                 mock.patch.object(oc, "find_tunnels", lambda: two),                 mock.patch.object(oc, "is_tunnel_moonraker", lambda url: True):
            del os.environ["OC_MOONRAKER_URL"]
            with mock.patch("sys.stdin") as stdin, mock.patch("sys.stderr"):
                stdin.isatty.return_value = False
                self.assertEqual(self.run_cli("moonraker", "--find"), 2)
                stdin.isatty.return_value = True
                with mock.patch("builtins.input", side_effect=["x", "2"]), mock.patch("sys.stdout"):
                    self.assertEqual(self.run_cli("moonraker", "--scan"), 0)
            self.assertEqual(oc.Paths().url, "http://10.0.0.9:7125")
            with mock.patch("sys.stdin") as stdin, mock.patch("sys.stdout"):
                stdin.isatty.return_value = False      # the saved one answers: no scan, no question
                self.assertEqual(self.run_cli("moonraker", "--find"), 0)

    def test_find_tunnels_checks_open_ports(self):
        with mock.patch.object(oc, "_port_open", lambda ip: ip in ("10.0.0.7", "10.0.0.9")),                 mock.patch.object(oc, "is_tunnel_moonraker", lambda url: "10.0.0.9" in url),                 mock.patch.object(oc, "sbc_name", lambda url: "pi"):
            self.assertEqual(oc.find_tunnels(["10.0.0.2"]), [("http://10.0.0.9:7125", "pi")])

    def test_candidates_try_neighbours_first(self):
        arp = self.tmp / "arp"
        arp.write_text("IP address HW type Flags HW address Mask Device\n"
                       "192.168.2.89 0x1 0x2 aa:bb wlan0\n10.9.9.9 0x1 0x2 cc:dd eth0\n")
        ips = oc.candidates(["192.168.2.92"], str(arp))
        self.assertEqual(ips[0], "192.168.2.89")
        self.assertNotIn("192.168.2.92", ips)
        self.assertNotIn("10.9.9.9", ips)
        self.assertEqual(len(ips), 253)

    def test_tunnel_moonraker_is_recognised(self):
        import http.server
        import threading
        answers = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = answers.get(self.path)
                self.send_response(200 if body else 404)
                self.end_headers()
                self.wfile.write(json.dumps(body or {}).encode())

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        url = "http://127.0.0.1:%d" % srv.server_port
        answers["/server/config"] = {"result": {"config": {"server": {}}}}
        self.assertFalse(oc.is_tunnel_moonraker(url))
        answers["/printer/objects/query?configfile=settings"] = {"result": {"status": {"configfile": {
            "settings": {"mcu": {"serial": "/dev/ttyGS2"}, "printer": {}}}}}}
        self.assertTrue(oc.is_tunnel_moonraker(url))
        del answers["/printer/objects/query?configfile=settings"]
        answers["/server/config"] = {"result": {"config": {"update_manager opencreator-updater": {}}}}
        self.assertTrue(oc.is_tunnel_moonraker(url))

    # ---- logs

    def test_logs_rotate_and_tail(self):
        logs = self.tmp / "logs"
        with mock.patch.dict(os.environ, {"OC_PLUGIN_LOGS": str(logs)}):
            data = json.loads((self.src / oc.MANIFEST).read_text())
            write(self.src / "run.sh", "sleep 1\n")
            data["startup"] = [{"name": "svc", "exec": "run.sh"}]
            (self.src / oc.MANIFEST).write_text(json.dumps(data))
            with mock.patch.object(oc, "start_items"):
                self.assertEqual(self.run_cli("install", str(self.src), "--no-restart"), 0)
            path = oc.log_path(oc.Paths(), "hello", "svc")
            write(pathlib.Path(path), "old\n" * (oc.LOG_MAX // 4 + 1))
            oc.rotate_log(path)
            self.assertTrue(os.path.exists(path + ".1"))
            self.assertFalse(os.path.exists(path))
            write(pathlib.Path(path), "new 1\nnew 2\n")
            with mock.patch("sys.stdout") as out:
                self.assertEqual(self.run_cli("logs", "hello", "-n", "3"), 0)
            text = "".join(c.args[0] for c in out.write.call_args_list)
            self.assertEqual(text.split("\n")[:3], ["old", "new 1", "new 2"])
            self.assertEqual(self.run_cli("logs", "hello", "nope"), 1)


class ExamplePluginTest(unittest.TestCase):
    def test_example_manifest_is_valid(self):
        example = ROOT.parent / "opencreator-plugin-example"
        if not example.is_dir():
            self.skipTest("opencreator-plugin-example is not checked out next to opencreator-fs")
        m = oc.load_manifest(str(example))
        self.assertEqual(m["id"], "hello")


if __name__ == "__main__":
    unittest.main()
