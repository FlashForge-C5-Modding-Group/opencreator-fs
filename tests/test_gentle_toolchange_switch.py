import json
import unittest

from tests.test_dock_on_cancel_switch import FLUIDD, MISC, ON_OFF, misc_printer, render


class GentleToolchangeSwitchTest(unittest.TestCase):
    def test_misc_status_shows_it(self):
        # None: a Kalico without the switch
        for value, shown in ((1., "ON"), (0., "OFF"), (None, "OFF")):
            with self.subTest(value=value):
                printer = misc_printer(True)
                if value is not None:
                    printer["output_pin gentle_toolchange"] = {"value": value}
                said, _ = render("C5_MISC", printer)
                self.assertTrue(said[0].endswith("; gentle toolchange: %s" % shown), said[0])

    def test_on_and_off_set_the_switch(self):
        for name, value in (("ON", 1), ("OFF", 0)):
            self.assertEqual(render("C5_MISC_GENTLE_TOOLCHANGE_" + name, {})[1],
                             ["SET_PIN PIN=gentle_toolchange VALUE=%d" % value, "C5_MISC"])

    def test_fluidd_shows_both_buttons(self):
        data = json.loads(FLUIDD.read_text(encoding="utf-8"))
        group = next(c["id"] for c in data["categories"] if c["name"] == ON_OFF)
        names = [e["name"] for e in data["stored"] if e["categoryId"] == group and e["visible"]]
        self.assertEqual(sorted(n for n in names if "GENTLE" in n),
                         ["C5_MISC_GENTLE_TOOLCHANGE_OFF", "C5_MISC_GENTLE_TOOLCHANGE_ON"])


if __name__ == "__main__":
    unittest.main()
