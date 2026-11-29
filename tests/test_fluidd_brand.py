"""26-fluidd-brand.sh puts AFC's spool brand on Fluidd 1.38's lane cards, and
leaves other Fluidd builds and already-patched files alone."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "fs/usr/data/opencreator/startup/scripts/26-fluidd-brand.sh"

# The snippets as Fluidd 1.38.1 ships them, in some surrounding minified code
INDEX = ("let a=r?.filament?.material||t?.material||``;return{spoolId:n,spool:r,color:i,material:a,"
         "filamentVendor:r?.filament?.vendor?.name??void 0,filamentName:r?.filament?.name||t?.filament_name||void 0}")
DASHBOARD = ("t(`span`,{staticClass:`font-weight-bold`},[e._v(` `+e._s(e.spoolMaterial||`--`)+` `)]),"
             "t(`span`,{staticClass:`text--disabled`},[e._v(`--`)])")


class FluiddBrand(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.assets = self.root / "assets"
        self.assets.mkdir()
        (self.assets / "index-B5NJjjpu.js").write_text(INDEX)
        (self.assets / "Dashboard-Bu4hE5X6.js").write_text(DASHBOARD)
        (self.assets / "other.js").write_text("filamentVendor:x.vendor??void 0")

    def run_script(self):
        return subprocess.run(["sh", str(SCRIPT)], env=dict(os.environ, FLUIDD=str(self.root)),
                              check=True, capture_output=True, text=True).stdout

    def test_patches_the_lane_cards_once(self):
        out = self.run_script()
        self.assertIn("patched index-B5NJjjpu.js", out)
        self.assertIn("patched Dashboard-Bu4hE5X6.js", out)
        self.assertEqual((self.assets / "index-B5NJjjpu.js").read_text(), INDEX.replace(
            "vendor?.name??void 0", "vendor?.name||t?.spool_vendor||void 0"))
        self.assertEqual((self.assets / "Dashboard-Bu4hE5X6.js").read_text(), DASHBOARD.replace(
            "e._s(e.spoolMaterial||`--`)",
            "e._s((e.spoolFilamentVendor?e.spoolFilamentVendor+` `:``)+(e.spoolMaterial||`--`))"))
        for p in self.assets.iterdir():
            self.assertTrue(p.stat().st_mode & 0o004, "%s not readable by the web server" % p.name)
        before = {p.name: p.read_text() for p in self.assets.iterdir()}
        self.assertEqual(self.run_script(), "")
        self.assertEqual({p.name: p.read_text() for p in self.assets.iterdir()}, before)

    def test_other_fluidd_builds_are_left_alone(self):
        self.run_script()
        self.assertEqual((self.assets / "other.js").read_text(), "filamentVendor:x.vendor??void 0")
        shutil.rmtree(self.assets)
        self.assertEqual(self.run_script(), "")


if __name__ == "__main__":
    unittest.main()
