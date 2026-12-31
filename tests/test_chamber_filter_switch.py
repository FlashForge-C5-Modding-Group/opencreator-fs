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

    def test_a_print_without_it_ends_the_last_run_on(self):
        for run_on in (0, 1):
            with self.subTest(run_on=run_on):
                _, lines = render("_OC_CHAMBER_FILTER_START", {
                    "output_pin chamber_filter": {"value": 1.}, "fan_generic chamber_loop_fan": {},
                    "gcode_macro _OC_CHAMBER_FILTER_START": {"run_on": run_on}})
                self.assertEqual(lines[2:], [
                    "UPDATE_DELAYED_GCODE ID=_OC_CHAMBER_FILTER_OFF DURATION=0",
                    "SET_FAN_SPEED FAN=chamber_loop_fan SPEED=0"] if run_on else [])


if __name__ == "__main__":
    unittest.main()
