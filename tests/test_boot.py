import os
import pathlib
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

OC = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "opencreator"


@unittest.skipUnless(os.name == "posix", "runs the startup's shell scripts")
class BootTest(unittest.TestCase):
    """The boot screen's and the flash's scripts, with stand-ins for the programs."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        for d in ("bin", "firmware", "pending", "logs", "proc"):
            (self.tmp / d).mkdir()
        # only this test's processes: PIDS holds "name pid" lines
        self.pids = self.tmp / "pids"
        self.pids.write_text("")
        self.program(self.tmp / "bin" / "pidof", '''found=1
for name in "$@"; do
    while read -r n p; do
        [ "$n" = "$name" ] && kill -0 "$p" 2>/dev/null && { printf "%s " "$p"; found=0; }
    done < "$PIDS"
done
exit $found''')

    def program(self, path, body):
        path.write_text("#!/bin/sh\n%s\n" % body)
        path.chmod(0o755)

    def script(self, source, **changes):
        text = (OC / source).read_text()
        for old, new in {
                "/usr/data/opencreator/mcu-flash-pending": self.tmp / "pending",
                "/usr/data/opencreator/firmware": self.tmp / "firmware",
                "/usr/data/logs": self.tmp / "logs", "/proc/mounts": self.tmp / "mounts",
                "/tmp/opencreator": self.tmp / "opencreator",
                "/tmp/mcu-flash": self.tmp / "mcu-flash"}.items():
            text = text.replace(old, str(new))
        for old, new in changes.items():
            self.assertIn(old, text)
            text = text.replace(old, new)
        path = self.tmp / pathlib.Path(source).name
        path.write_text(text)
        return ["sh", str(path)]

    def env(self):
        return dict(os.environ, PIDS=str(self.pids),
                    PATH="%s:%s" % (self.tmp / "bin", os.environ["PATH"]))

    def flasher(self, body):
        self.program(self.tmp / "pending" / "IAPCommand", 'echo "IAPCommand $$" >> "$PIDS"\n' + body)

    def test_a_flasher_that_never_ends_is_stopped(self):
        self.flasher("exec sleep 100")
        self.program(self.tmp / "pending" / "flash.sh", '''[ -e "%s/opencreator-flashing" ] && echo shown > "%s/seen"
"%s/pending/IAPCommand"; echo $? > "%s/code"''' % ((self.tmp,) * 4))
        start = time.monotonic()
        subprocess.run(self.script("startup/flash-pending.sh", **{"LIMIT=60": "LIMIT=2"}),
                       env=self.env(), check=True, timeout=30)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual((self.tmp / "code").read_text().strip(), "137")
        self.assertIn("stopped the flasher", (self.tmp / "logs" / "oc-mcu-flash-pending.log").read_text())
        self.assertEqual((self.tmp / "seen").read_text(), "shown\n")
        self.assertFalse((self.tmp / "opencreator-flashing").exists())

    def test_flashers_that_end_get_their_own_time_each(self):
        self.flasher("sleep 1.5")
        self.program(self.tmp / "pending" / "flash.sh", '''for i in 1 2 3; do
"%s/pending/IAPCommand" || exit 1; done; echo all > "%s/done"''' % ((self.tmp,) * 2))
        subprocess.run(self.script("startup/flash-pending.sh", **{"LIMIT=60": "LIMIT=3"}),
                       env=self.env(), check=True, timeout=30)
        self.assertEqual((self.tmp / "done").read_text(), "all\n")

    def test_nothing_to_flash(self):
        subprocess.run(self.script("startup/flash-pending.sh"), env=self.env(), check=True, timeout=5)
        self.assertFalse((self.tmp / "opencreator.log").exists())

    def boot(self):
        """The boot screen's script running, and what it told the program so far."""
        (self.tmp / "mounts").write_text("")
        said = self.tmp / "said"
        self.program(self.tmp / "firmware" / "bootscreen", '''echo "bootscreen $$" >> "$PIDS"
trap 'echo last >> "%s"; exit 0' USR1
while read -r line; do echo "$line" >> "%s"; done''' % (said, said))
        boot = subprocess.Popen(self.script("firmware/bootlogo.sh"), env=self.env(), start_new_session=True)
        self.addCleanup(lambda: boot.poll() is None and os.killpg(boot.pid, signal.SIGKILL))

        def last(text):
            end = time.monotonic() + 5
            while time.monotonic() < end:
                lines = said.read_text().splitlines() if said.exists() else [""]
                if text in lines[-1]:
                    return lines
                time.sleep(.05)
            self.fail("%r, not %r" % (lines, text))
        return boot, last

    def log(self, line):
        with open(self.tmp / "opencreator.log", "a") as f:
            f.write(line + "\n")

    def test_the_screen_follows_the_boot(self):
        boot, last = self.boot()
        last("Starting up")
        (self.tmp / "mounts").write_text("/dev/x /etc ext4 rw 0 0\n")
        last("Preparing the system")
        (self.tmp / "opencreator.boot").mkdir()
        last("Starting OpenCreator")
        self.log("FE: Launching Startup Scripts...")
        last("Starting services")
        flashing = self.tmp / "opencreator-flashing"
        flashing.touch()
        last("Updating board firmware")
        flashing.unlink()
        last("Starting services")
        self.log("Launched: 42-happyscreen.sh (has +x)")
        steps = last("Starting the touchscreen")
        self.assertEqual(len(steps), 7)  # each said once
        # what 42-happyscreen.sh runs before its program
        subprocess.run(["sh", str(self.tmp / "bootlogo.sh"), "done"], env=self.env(), check=True, timeout=5)
        last("last")
        self.pids.write_text("happyscreen %d\n" % os.getpid())
        self.assertEqual(boot.wait(5), 0)

    def test_the_screen_of_a_tunneled_printer(self):
        _, last = self.boot()
        self.log("FE: Launching Tunneled Script (/x/tunneled.sh)...")
        last("Starting services")

    def test_done_without_a_boot_screen(self):
        subprocess.run(self.script("firmware/bootlogo.sh") + ["done"], env=self.env(), check=True, timeout=5)


if __name__ == "__main__":
    unittest.main()
