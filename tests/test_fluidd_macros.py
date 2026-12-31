import copy
import importlib.util
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
FLUIDD = ROOT / "fs" / "usr" / "data" / "opencreator" / "fluidd"
spec = importlib.util.spec_from_file_location("fluidd_macros", FLUIDD / "fluidd_macros.py")
fluidd_macros = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fluidd_macros)

SEED = json.loads((FLUIDD / "macros.json").read_text(encoding="utf-8"))


def calibration_names(value):
    cat = next(c["id"] for c in value["categories"] if c["name"] == "Calibrations")
    return [m["name"] for m in value["stored"] if m["categoryId"] == cat]


class FluiddMacrosTest(unittest.TestCase):
    def older_printer(self):
        # Seeded before VFA + Graphs, with the user's own category ids, VFA moved to Misc
        value = copy.deepcopy(SEED)
        ids = {c["id"]: "user-%d" % i for i, c in enumerate(value["categories"])}
        for c in value["categories"]:
            c["id"] = ids[c["id"]]
        value["stored"] = [dict(m, categoryId=ids[m["categoryId"]]) for m in value["stored"]
                           if m["name"] != "VFA_GRAPH_MENU"]
        misc = next(c["id"] for c in value["categories"] if c["name"] == "Misc")
        next(m for m in value["stored"] if m["name"] == "VFA_MENU")["categoryId"] = misc
        return value

    def test_new_macros_join_their_category_and_placed_ones_stay(self):
        value, changed = fluidd_macros.merge(SEED, self.older_printer())
        self.assertTrue(changed)
        self.assertIn("VFA_GRAPH_MENU", calibration_names(value))
        added = next(m for m in value["stored"] if m["name"] == "VFA_GRAPH_MENU")
        self.assertEqual(added["alias"], "VFA + Graphs")
        self.assertNotIn("VFA_MENU", calibration_names(value))  # the user's choice
        self.assertEqual(len({c["id"] for c in value["categories"]}), len(SEED["categories"]))
        self.assertFalse(fluidd_macros.merge(SEED, value)[1])

    def test_a_deleted_category_comes_back_for_its_new_macro(self):
        value = self.older_printer()
        cal = next(c for c in value["categories"] if c["name"] == "Calibrations")
        value["categories"].remove(cal)
        value["stored"] = [m for m in value["stored"] if m["categoryId"] != cal["id"]
                           or m["name"] == "VFA_MENU"]
        value, changed = fluidd_macros.merge(SEED, value)
        self.assertTrue(changed)
        self.assertIn("VFA_GRAPH_MENU", calibration_names(value))
        self.assertEqual(value["expanded"][-1], len(value["categories"]))

    def groups(self, value):
        return {g["name"]: [m["name"] for m in g["macros"]] for g in value["macrogroups"].values()}

    def test_a_new_mainsail_gets_groups_with_every_macro(self):
        loaded = ["MY_OWN", "switchscreen", "VFA_MENU", "_HIDDEN", "VFA_MOTORS_MENU"]
        value, done, changed = fluidd_macros.sort_mainsail(SEED, None, None, loaded)
        self.assertTrue(changed)
        self.assertEqual(value["mode"], "expert")
        got = self.groups(value)
        self.assertEqual(got["Other"], ["MY_OWN"])      # expert mode shows only what is in a group
        self.assertIn("VFA_MENU", got["Calibrations"])
        self.assertIn("switchscreen", got["Misc"])
        self.assertFalse(any(n in names for names in got.values() for n in ("_HIDDEN", "VFA_MOTORS_MENU")))
        self.assertFalse(fluidd_macros.sort_mainsail(SEED, value, done, loaded)[2])

        # taken out by the user, then an update brings one
        for g in value["macrogroups"].values():
            g["macros"] = [m for m in g["macros"] if m["name"] != "VFA_MENU"]
        value, done, changed = fluidd_macros.sort_mainsail(SEED, value, done, loaded + ["OC_PLUGINS"])
        self.assertTrue(changed)
        self.assertEqual(self.groups(value)["Plugins"], ["OC_PLUGINS"])
        self.assertNotIn("VFA_MENU", self.groups(value).get("Calibrations", []))

    def test_a_mainsail_layout_of_the_user_stays(self):
        for own in ({"mode": "simple"}, {"hiddenMacros": ["A"]}, {"macrogroups": {"x": {"name": "Mine", "macros": []}}}):
            with self.subTest(own=own):
                self.assertEqual(fluidd_macros.sort_mainsail(SEED, dict(own), None, ["A"]), (own, None, False))
        self.assertFalse(fluidd_macros.sort_mainsail(SEED, {"mode": "simple"}, ["B"], ["A"])[2])

    def test_every_vfa_and_shaper_macro_is_in_calibrations(self):
        # anything left out lands uncategorised in Fluidd
        configs = (ROOT / "fs" / "usr" / "data" / "config").glob("*.cfg")
        macros = {m for cfg in configs for m in re.findall(
            r"^\[gcode_macro ((?:VFA|CALIBRATE_INPUT_SHAPER|SHAPER)\w*)\]", cfg.read_text(encoding="utf-8"), re.M)}
        self.assertTrue({"VFA_MOTORS", "VFA_MOTORS_GRAPH", "VFA_MENU", "VFA_GRAPH_MENU"} <= macros)
        self.assertEqual(macros - set(calibration_names(SEED)), set())
        self.assertFalse(set(fluidd_macros.RETIRED) & {m["name"] for m in SEED["stored"]})

    def test_removed_macros_are_hidden(self):
        # a printer whose printer.vibration.cfg conflicted still defines them
        value = self.older_printer()
        cal = next(c["id"] for c in value["categories"] if c["name"] == "Calibrations")
        value["stored"].append({"alias": "", "visible": True, "disabledWhilePrinting": False,
                                "color": "", "categoryId": cal, "name": "VFA_COMPENSATION_GRAPH"})
        value, changed = fluidd_macros.merge(SEED, value)
        hidden = {m["name"] for m in value["stored"] if m["visible"] is False}
        self.assertTrue({"VFA_COMPENSATION", "VFA_COMPENSATION_GRAPH", "VFA_MOTORS_MENU"} <= hidden)
        self.assertFalse(fluidd_macros.merge(SEED, value)[1])


if __name__ == "__main__":
    unittest.main()
