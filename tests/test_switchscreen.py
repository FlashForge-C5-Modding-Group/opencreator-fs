import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

DATA = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data"
COMMAND = DATA / "opencreator" / "startup" / "commands" / "oc-switchscreen"
RELEASE = "https://github.com/FlashForge-C5-Modding-Group/HappyScreen/releases"
CURL = r"""#!/bin/sh
for url in "$@"; do :; done
case "$*" in
    *print_stats*) echo "{\"state\": \"$TEST_STATE\"}" ;;
    *redirect_url*) [ "$TEST_RELEASE" != none ] || exit 22
        echo "$url" | sed 's|/latest/download/|/download/1.2.3/|' ;;
    *) while [ "$1" != -o ]; do shift; done
        echo "$url" >> "$TEST_URLS"
        [ "$TEST_RELEASE" = html ] && echo '<html>' > "$2" || printf '\177ELF' > "$2" ;;
esac
"""


@unittest.skipIf(os.name == "nt", "needs a POSIX shell")
class SwitchScreenTest(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.data = self.root / "usr" / "data"
        self.oc = self.data / "opencreator"
        self.bins = {"happy": self.data / "happyscreen" / "happyscreen",
                     "grumpy": self.data / "grumpyscreen" / "grumpyscreen",
                     "helix": self.data / "helixscreen" / "bin" / "helix-screen"}
        self.add("grumpy", 0o755)
        self.add("helix", 0o644)
        config = self.oc / "klipper" / "config"
        config.mkdir(parents=True)
        self.moonraker = config / "moonraker.conf"
        self.moonraker.write_text("[server]\n")
        (self.oc / "install.json").write_text('{\n  "mode": "tunnel",\n  "touchscreen": "yes"\n}\n')
        shutil.copytree(DATA / "happyscreen", self.oc / "opencreator-fs" / "fs" / "usr" / "data" / "happyscreen")
        curl = self.root / "bin" / "curl"
        curl.parent.mkdir()
        curl.write_text(CURL)
        curl.chmod(0o755)
        self.command = self.root / "oc"  # as git gives it to a printer
        self.command.write_bytes(COMMAND.read_bytes().replace(b"\r\n", b"\n"))

    def add(self, name, mode):
        self.bins[name].parent.mkdir(parents=True, exist_ok=True)
        self.bins[name].write_bytes(b"\x7fELF")
        self.bins[name].chmod(mode)

    def run_it(self, *args, state="standby", release="ok"):
        env = dict(os.environ, OC_ROOT=str(self.root), TEST_STATE=state, TEST_RELEASE=release,
                   TEST_URLS=str(self.root / "urls"), PATH="%s:%s" % (self.root / "bin", os.environ["PATH"]))
        return subprocess.run(["sh", str(self.command), *args], env=env, text=True, capture_output=True)

    def on(self):
        return [n for n, b in self.bins.items() if b.is_file() and os.access(str(b), os.X_OK)]

    def recorded(self):
        return json.loads((self.oc / "install.json").read_text())["touchscreen"]

    def test_happy_is_downloaded_once(self):
        r = self.run_it("happy")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.on(), self.recorded()), (["happy"], "happy"))
        self.assertEqual((self.root / "urls").read_text().split(), [RELEASE + "/latest/download/happyscreen"])
        folder = self.data / "happyscreen"
        self.assertEqual(json.loads((folder / "release_info.json").read_text())["version"], "1.2.3")
        self.assertTrue((folder / "happyscreen.cfg").is_file())
        self.assertTrue((folder / "languages" / "ja-22.bin").is_file())
        for name, record in (("grumpy", "yes"), ("helix", "helix"), ("happy", "happy")):
            r = self.run_it(name)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual((self.on(), self.recorded()), ([name], record))
        self.assertEqual(len((self.root / "urls").read_text().split()), 1)
        self.assertEqual(self.moonraker.read_text().count("[update_manager happyscreen]"), 1)

    def test_nothing_changes_when_it_cannot(self):
        for kw, message in (({"state": "printing"}, "print is running"), ({"release": "none"}, "could not find"),
                            ({"release": "html"}, "could not download")):
            r = self.run_it("happy", **kw)
            self.assertEqual(r.returncode, 1)
            self.assertIn(message, r.stderr)
            self.assertEqual((self.on(), self.recorded()), (["grumpy"], "yes"))
            self.assertFalse(self.bins["happy"].exists())
            self.assertEqual(self.moonraker.read_text(), "[server]\n")
        shutil.rmtree(self.oc / "opencreator-fs")
        self.assertIn("too old", self.run_it("happy").stderr)

    def test_update(self):
        folder = self.data / "happyscreen"
        self.assertIn("isn't installed", self.run_it("update").stderr)
        self.assertFalse(self.bins["happy"].exists())
        for mode, on in ((0o755, ["happy", "grumpy"]), (0o644, ["grumpy"])):
            self.add("happy", mode)
            (folder / "happyscreen.cfg").write_text("mine\n")
            (folder / "release_info.json").write_text('{"version": "1.2.2"}\n')
            for release in ("none", "html"):
                self.assertEqual(self.run_it("update", release=release).returncode, 1)
                self.assertEqual(json.loads((folder / "release_info.json").read_text())["version"], "1.2.2")
                self.assertEqual(self.on(), on)
            before = self.bins["happy"].stat().st_ino
            r = self.run_it("update")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotEqual(self.bins["happy"].stat().st_ino, before)
            self.assertEqual(self.on(), on)
            self.assertEqual(json.loads((folder / "release_info.json").read_text())["version"], "1.2.3")
            self.assertEqual((folder / "happyscreen.cfg").read_text(), "mine\n")
            self.assertEqual(self.recorded(), "yes")
            downloads = (self.root / "urls").read_text()
            self.assertIn("already up to date", self.run_it("update").stdout)
            self.assertEqual((self.root / "urls").read_text(), downloads)

    def test_status_names_all_three(self):
        out = self.run_it().stdout
        self.assertIn("HappyScreen:  missing", out)
        self.assertIn("GrumpyScreen: on", out)
        self.assertIn("HelixScreen:  off", out)
