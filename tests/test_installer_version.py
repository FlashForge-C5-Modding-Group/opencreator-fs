import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

STARTUP = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "opencreator" / "startup"
SCRIPT = "scripts/00-installer-version.sh"


class InstallerVersionTest(unittest.TestCase):
    """install.json follows updates, so the USB installer doesn't offer them again."""

    def setUp(self):
        self.oc = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.oc, True)
        (self.oc / "startup" / "scripts").mkdir(parents=True)
        for name in (SCRIPT, "moonraker-repo.sh"):
            shutil.copy(str(STARTUP / name), str(self.oc / "startup" / name))
        (self.oc / "startup" / "installer-version").write_text("0.3.0\n")
        self.state = self.oc / "install.json"

    def after(self, version, script=SCRIPT, *args):
        """The whole install.json, as the installer writes it, once the script ran."""
        self.state.write_text('{\n  "installer_version": "%s",\n  "mode": "soc",\n  "backup": "none"\n}\n' % version)
        subprocess.run(["sh", str(self.oc / "startup" / script), *args], check=True,
                       env={"PATH": "/usr/bin:/bin", "OC_MOONRAKER": str(self.oc / "none"), "OC_NOTES_RESTART": "1"})
        self.assertEqual(list(self.oc.glob("install.json?*")), [])
        return json.loads(self.state.read_text())

    def test_older_is_raised_and_the_rest_kept(self):
        for old in ("0.0.7.9", "0.1.18", "0.2.3"):
            self.assertEqual(self.after(old), {"installer_version": "0.3.0", "mode": "soc", "backup": "none"})

    def test_same_or_newer_is_kept(self):
        for version in ("0.3.0", "0.3.1", "0.10.0", "1.0"):
            self.assertEqual(self.after(version)["installer_version"], version)

    def test_an_update_does_it_at_once(self):
        self.assertEqual(self.after("0.2.3", "moonraker-repo.sh", "live")["installer_version"], "0.3.0")
        self.assertEqual(self.after("0.2.3", "moonraker-repo.sh", "exclude")["installer_version"], "0.2.3")

    def test_nothing_is_made_after_a_rollback(self):
        subprocess.run(["sh", str(self.oc / "startup" / SCRIPT)], check=True)
        self.assertFalse(self.state.exists())

    def test_the_shipped_version_is_one(self):
        self.assertRegex((STARTUP / "installer-version").read_text(), r"^\d+\.\d+\.\d+\n$")


if __name__ == "__main__":
    unittest.main()
