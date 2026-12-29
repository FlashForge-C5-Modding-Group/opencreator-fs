import unittest

from tests.test_dock_on_cancel_switch import misc_printer, render


class ChamberFilterSwitchTest(unittest.TestCase):
    def test_on_and_off_set_the_switch(self):
        for name, value in (("ON", 1), ("OFF", 0)):
            self.assertEqual(render("C5_MISC_CHAMBER_FILTER_" + name, {})[1],
                             ["SET_PIN PIN=chamber_filter VALUE=%d" % value, "C5_MISC"])

    def test_misc_status_shows_it(self):
        # None: a Kalico without the switch
        for value, shown in ((1., "ON"), (0., "OFF"), (None, "OFF")):
            with self.subTest(value=value):
                printer = misc_printer(True)
                if value is not None:
                    printer["output_pin chamber_filter"] = {"value": value}
                said, _ = render("C5_MISC", printer)
                self.assertIn("; chamber filter: %s;" % shown, said[0])


class ChamberWaitParkSwitchTest(unittest.TestCase):
    def test_on_and_off_set_the_switch(self):
        for name, value in (("ON", 1), ("OFF", 0)):
            self.assertEqual(render("C5_MISC_CHAMBER_WAIT_PARK_" + name, {})[1],
                             ["SET_PIN PIN=chamber_wait_park VALUE=%d" % value,
                              "C5_MISC"])
