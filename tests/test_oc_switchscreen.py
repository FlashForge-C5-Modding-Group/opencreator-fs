import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
STARTUP = ROOT / "fs" / "usr" / "data" / "opencreator" / "startup"
SWITCH = STARTUP / "commands" / "oc-switchscreen"
SCRIPTS = STARTUP / "scripts"
BINARIES = {
    "grumpy": "usr/data/grumpyscreen/grumpyscreen",
    "helix": "usr/data/helixscreen/bin/helix-screen",
    "c5": "usr/data/c5screen/c5screen",
}


def gnu_sed():
    try:
        return subprocess.run(["sed", "--version"], capture_output=True).returncode == 0
    except OSError:
        return False


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class SwitchScreenTest(unittest.TestCase):
    """One screen on at a time; the other two are left installed, not executable."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "root"
        for rel in BINARIES.values():
            path = self.root / rel
            path.parent.mkdir(parents=True)
            path.write_bytes(b"\x7fELF")
            path.chmod(0o755)
        self.state = self.root / "usr" / "data" / "opencreator" / "install.json"
        self.state.parent.mkdir(parents=True)
        self.state.write_text('{\n  "touchscreen": "yes"\n}\n')
        # No Moonraker: never printing
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "curl").write_text("#!/bin/sh\nexit 7\n")
        (self.bin / "curl").chmod(0o755)

    def run_switch(self, *args):
        env = os.environ.copy()
        env.update(OC_ROOT=str(self.root), PATH=str(self.bin) + os.pathsep + env.get("PATH", ""))
        return subprocess.run(["sh", str(SWITCH)] + list(args), env=env,
                              capture_output=True, text=True, timeout=30)

    def executable(self):
        return {name: os.access(str(self.root / rel), os.X_OK) for name, rel in BINARIES.items()}

    def test_each_screen_turns_the_other_two_off(self):
        for name, arg in (("c5", "c5"), ("grumpy", "grumpy"), ("helix", "helix"), ("c5", "c5screen")):
            r = self.run_switch(arg, "--force")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.executable(), {n: n == name for n in BINARIES}, arg)

    def test_c5_not_installed(self):
        (self.root / BINARIES["c5"]).unlink()
        r = self.run_switch("c5")
        self.assertEqual(r.returncode, 1)
        self.assertIn("c5screen isn't installed", r.stderr)
        self.assertTrue(all(self.executable()[n] for n in ("grumpy", "helix")))

    def test_switching_to_c5_works_without_the_others(self):
        for name in ("grumpy", "helix"):
            (self.root / BINARIES[name]).unlink()
        r = self.run_switch("c5")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.executable()["c5"])

    def test_status_lists_all_three(self):
        (self.root / BINARIES["helix"]).chmod(0o644)
        (self.root / BINARIES["c5"]).unlink()
        out = self.run_switch().stdout
        self.assertIn("GrumpyScreen: on, running: no", out)
        self.assertIn("HelixScreen:  off, running: no", out)
        self.assertIn("c5screen:     missing, running: no", out)

    def test_usage_names_c5(self):
        r = self.run_switch("bogus")
        self.assertEqual(r.returncode, 2)
        self.assertIn("c5", r.stderr)

    @unittest.skipUnless(gnu_sed(), "sed -i as on the printer (GNU or busybox)")
    def test_choice_recorded(self):
        self.assertEqual(self.run_switch("c5").returncode, 0)
        self.assertIn('"touchscreen": "c5"', self.state.read_text())
        self.assertEqual(self.run_switch("grumpy").returncode, 0)
        self.assertIn('"touchscreen": "yes"', self.state.read_text())


class StartupGateTest(unittest.TestCase):
    """Each start script runs its screen only for its own install.json choice."""

    GATES = {
        "40-grumpyscreen.sh": {"", "yes"},
        "41-helixscreen.sh": {"", "helix"},
        "42-c5screen.sh": {"", "c5"},
    }

    def gate(self, script, choice):
        # The script's own case statement, run on its own
        text = (SCRIPTS / script).read_text()
        start = text.index("case $choice in")
        end = text.index("esac", start) + len("esac")
        prog = "choice=$1\n" + text[start:end].replace("chmod 644", "true") + "\necho on\n"
        return subprocess.run(["sh", "-c", prog, "sh", choice], capture_output=True,
                              text=True).stdout.strip() == "on"

    def test_gates(self):
        for script, on in self.GATES.items():
            for choice in ("", "yes", "helix", "c5", "other"):
                self.assertEqual(self.gate(script, choice), choice in on, (script, choice))


if __name__ == "__main__":
    unittest.main()
