"""10-klipper.sh deletes a c_helper.so that does not load after Klipper died three times."""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).parents[1] / "fs/usr/data/opencreator/startup/scripts/10-klipper.sh"

# Loads c_helper.so like Klipper does: builds it when it is missing, dies when it does not load
KLIPPY = """
import ctypes, pathlib, subprocess, sys, time
here = pathlib.Path(__file__).parent
with open(here / "starts", "a") as f:
    f.write("x")
lib = here / "chelper/c_helper.so"
if not lib.exists():
    subprocess.check_call(["gcc", "-shared", "-o", str(lib), "-xc", "/dev/null"])
ctypes.CDLL(str(lib))
if (here / "die").exists():
    sys.exit(1)
(here / "running").touch()
time.sleep(60)
"""


@unittest.skipUnless(Path("/proc/uptime").exists() and shutil.which("gcc"), "needs Linux and gcc")
class KlipperStart(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.klippy = self.tmp / "data/opencreator/klipper/klipper/klippy"
        self.lib = self.klippy / "chelper/c_helper.so"
        self.lib.parent.mkdir(parents=True)
        python = self.tmp / "data/opencreator/klipper/klippy-env/bin/python"
        python.parent.mkdir(parents=True)
        python.symlink_to(sys.executable)
        (self.tmp / "data/opencreator/klipper/config").mkdir()
        (self.klippy / "klippy.py").write_text(KLIPPY)

    def start(self):
        text = SCRIPT.read_text().replace("/usr/data", str(self.tmp / "data"))
        text = text.replace("/tmp/opencreator.log", str(self.tmp / "log")).replace("sleep 3", "sleep 0.05")
        script = self.tmp / "10-klipper.sh"
        script.write_text(text)
        process = subprocess.Popen(
            ["sh", str(script)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.addCleanup(process.wait)
        self.addCleanup(os.killpg, process.pid, signal.SIGKILL)

    def wait_for(self, done):
        until = time.monotonic() + 20
        while not done():
            self.assertLess(time.monotonic(), until, "timed out")
            time.sleep(0.05)

    def starts(self):
        path = self.klippy / "starts"
        return len(path.read_text()) if path.exists() else 0

    def test_broken_c_helper_is_built_again(self):
        self.lib.write_bytes(b"\x7fELF cut short")
        self.start()
        self.wait_for((self.klippy / "running").exists)
        self.assertEqual(self.starts(), 4)  # three tries, then the one that builds it
        self.assertIn("c_helper.so is broken", (self.tmp / "log").read_text())

    def test_good_c_helper_is_kept_when_klipper_dies_of_something_else(self):
        subprocess.check_call(["gcc", "-shared", "-o", str(self.lib), "-xc", "/dev/null"])
        (self.klippy / "die").touch()
        before = self.lib.stat()
        self.start()
        self.wait_for(lambda: self.starts() >= 7)
        after = self.lib.stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))
        self.assertNotIn("broken", (self.tmp / "log").read_text())


if __name__ == "__main__":
    unittest.main()
