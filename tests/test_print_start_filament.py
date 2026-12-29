import pathlib
import textwrap
import unittest

import jinja2


CONFIG = (pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" /
          "data" / "config" / "printer.creator5.cfg")
FILAMENT_CONFIG = CONFIG.with_name("printer.filament.cfg")


def macro_template(config, name):
    text = config.read_text(encoding="utf-8")
    section = text.split("[gcode_macro %s]\n" % name, 1)[1]
    section = section.split("\n[", 1)[0]
    gcode = section.split("gcode:\n", 1)[1]
    return jinja2.Environment(
        "{%", "%}", "{", "}", undefined=jinja2.StrictUndefined
    ).from_string(textwrap.dedent(gcode))


def strip_comments(output):
    """Rendered lines without the G-code comments Klipper discards."""
    return [line.strip() for line in output.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def add_ace(printer, lanes, unit="ACE_1", connected=True, afc_error=False,
            lane_loaded=None, saved=None, kind="AFC_ACE2"):
    """Model an ACE unit with the lanes {name: {extruder, prep, ...}}.

    saved=None models a printer without [save_variables] (AFC_AUTOLOAD on by
    default), "absent" one whose file has no c5_afc_autoload key yet.
    """
    printer["AFC"] = {"lanes": list(lanes), "error_state": afc_error}
    printer[kind + " " + unit] = {"ace_connected": connected}
    for name, spec in lanes.items():
        lane = {"unit": unit, "prep": False, "tool_loaded": False,
                "loaded_to_hub": False}
        lane.update(spec)
        printer["AFC_lane " + name] = lane
    for index in range(4):
        printer["AFC_extruder extruder%d" % index] = {
            "lane_loaded": (lane_loaded or {}).get(index)}
    if saved is not None:
        variables = {} if saved == "absent" else {"c5_afc_autoload": saved}
        printer["save_variables"] = {"variables": variables}
    return printer


def render_start(tool, tools, present=(), absent_sensors=(), sensors=None,
                 chamber_wait=None, extra=None, ace=None):
    printer = {
        "output_pin flow_calibration": {"value": 0.},
        "output_pin purge": {"value": 0.},
        "output_pin bed_leveling": {"value": 1.},
    }
    if ace is not None:
        add_ace(printer, **ace)
    if chamber_wait is not None:
        printer["output_pin chamber_wait"] = {"value": float(chamber_wait)}
        printer["heater_generic chamber_heater"] = {}
        printer["configfile"] = {"settings": {
            "heater_generic chamber_heater": {"max_temp": 65.}}}
    for index in range(4):
        if index not in absent_sensors:
            printer["filament_switch_sensor extruder%d_tool_start" % index] = {
                "filament_detected": index in present}
    if sensors is not None:
        for name in tuple(printer):
            if name.startswith("filament_switch_sensor "):
                del printer[name]
        printer.update(sensors)
    messages = []
    def raise_error(message):
        raise ValueError(message)
    params = {"TOOL": str(tool), "TOOLS": tools, "HOTEND": "220",
              "FLOW_CALIBRATION": "0", "PURGE": "0"}
    params.update(extra or {})
    output = macro_template(CONFIG, "_C5_PRINT_START_AFTER_BOOT").render({
        "printer": printer,
        "params": params,
        "rawparams": "",
        "action_raise_error": raise_error,
        "action_respond_info": lambda message: messages.append(message) or "",
    })
    return output, messages


ALIAS_SENSOR = "filament_switch_sensor extruder0_tool_start"
LEGACY_SENSOR = "filament_switch_sensor extruder_tool_start"
T0_SENSOR_CASES = (
    ("alias detected", {ALIAS_SENSOR: {"filament_detected": True}}, True),
    ("alias empty", {ALIAS_SENSOR: {"filament_detected": False}}, False),
    ("legacy detected", {LEGACY_SENSOR: {"filament_detected": True}}, True),
    ("legacy empty", {LEGACY_SENSOR: {"filament_detected": False}}, False),
    ("missing", {}, False),
    ("alias empty overrides legacy detected", {
        ALIAS_SENSOR: {"filament_detected": False},
        LEGACY_SENSOR: {"filament_detected": True},
    }, False),
    ("alias detected overrides legacy empty", {
        ALIAS_SENSOR: {"filament_detected": True},
        LEGACY_SENSOR: {"filament_detected": False},
    }, True),
)


class PrintStartFilamentTests(unittest.TestCase):
    def test_t0_sensor_selection_fails_closed_and_prefers_alias(self):
        for name, sensors, allowed in T0_SENSOR_CASES:
            with self.subTest(name=name):
                output, messages = render_start(0, "0", sensors=sensors)
                if allowed:
                    self.assertIn("C5_HOME_FOR_PRINT", output)
                    self.assertNotIn("CANCEL_PRINT", output)
                    self.assertEqual(messages, [])
                else:
                    self.assertIn("CANCEL_PRINT", output)
                    self.assertNotIn("C5_HOME_FOR_PRINT", output)
                    self.assertNotIn("SET_HEATER_TEMPERATURE", output)
                    self.assertIn("T0", messages[0])

    def test_missing_selected_tool_cancels_before_motion_and_heat(self):
        output, messages = render_start(3, "3", set())
        self.assertIn("CANCEL_PRINT", output)
        self.assertNotIn("C5_HOME_FOR_PRINT", output)
        self.assertNotIn("SET_HEATER_TEMPERATURE", output)
        self.assertIn("T3", messages[0])

    def test_unused_empty_tools_do_not_block_print(self):
        output, messages = render_start(3, "3", {3})
        self.assertIn("C5_HOME_FOR_PRINT", output)
        self.assertNotIn("CANCEL_PRINT", output)
        self.assertEqual(messages, [])
        # The mapping reset lives in C5_PRINT_STOP so a SET_MAP survives.
        self.assertNotIn("RESET_AFC_MAPPING", output)

    def test_cancel_does_not_change_afc_mapping(self):
        output, _ = render_start(3, "3", set())
        self.assertNotIn("RESET_AFC_MAPPING", output)

    def test_all_selected_tools_must_have_filament(self):
        output, messages = render_start(3, "0,3", {3})
        self.assertIn("CANCEL_PRINT", output)
        self.assertIn("T0", messages[0])
        self.assertNotIn("T3", messages[0])

    def test_missing_sensor_fails_closed(self):
        output, messages = render_start(3, "3", {3}, absent_sensors={3})
        self.assertIn("CANCEL_PRINT", output)
        self.assertNotIn("C5_HOME_FOR_PRINT", output)
        self.assertIn("T3", messages[0])


class PrintStartChamberWaitTests(unittest.TestCase):
    WAIT = 'TEMPERATURE_WAIT SENSOR="heater_generic chamber_heater"'

    def test_chamber_wait_heats_and_waits_before_homing(self):
        output, _ = render_start(0, "0", {0}, chamber_wait=True,
                                 extra={"CHAMBER": "60"})
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        order = [lines.index(step) for step in (
            "M140 S0.0",
            "SET_HEATER_TEMPERATURE HEATER=chamber_heater TARGET=60.0",
            self.WAIT + " MINIMUM=60.0",
            "C5_HOME_FOR_PRINT")]
        self.assertEqual(order, sorted(order))

    def test_chamber_target_is_capped_at_the_heater_max(self):
        output, _ = render_start(0, "0", {0}, chamber_wait=True,
                                 extra={"CHAMBER": "80"})
        self.assertIn(self.WAIT + " MINIMUM=65.0", output)

    def test_no_wait_before_homing_when_off_or_no_target(self):
        for wait, extra in ((False, {"CHAMBER": "60"}), (True, {}),
                            (None, {"CHAMBER": "60"})):
            with self.subTest(wait=wait, extra=extra):
                output, _ = render_start(0, "0", {0}, chamber_wait=wait,
                                         extra=extra)
                self.assertIn("C5_HOME_FOR_PRINT", output)
                self.assertNotIn("chamber_heater", output)


STAGED = {"lanes": {"lane2": {"extruder": "extruder1", "prep": True}}}


class PrintStartAceLoadDecisionTests(unittest.TestCase):
    """_C5_PRINT_START_AFTER_BOOT decides per used head: loaded, load, cancel."""

    def assert_cancel(self, output, messages, fragment):
        self.assertIn("CANCEL_PRINT", output)
        self.assertNotIn("C5_HOME_FOR_PRINT", output)
        self.assertNotIn("SET_HEATER_TEMPERATURE", output)
        self.assertNotIn("M140", output)
        self.assertNotIn("AUTOLOAD=", output)
        self.assertTrue(any(fragment in message for message in messages),
                        messages)

    def test_staged_spool_at_the_head_switch_is_loaded_not_printed_on(self):
        # The switch reads filament, but AFC has not loaded the lane: the head
        # is empty and printing on it would extrude nothing.
        output, messages = render_start(1, "1", {1}, ace=STAGED)
        self.assertNotIn("CANCEL_PRINT", output)
        self.assertEqual(messages, [])
        self.assertIn('_OC_PRINT_START_REST  AUTOLOAD="1:lane2"',
                      " ".join(strip_comments(output)))

    def test_spool_waiting_in_the_ace_is_loaded_too(self):
        output, messages = render_start(1, "1", ace=STAGED)
        self.assertNotIn("CANCEL_PRINT", output)
        self.assertEqual(messages, [])
        self.assertIn('AUTOLOAD="1:lane2"', output)

    def test_every_kind_of_ace_unit_is_found(self):
        for kind in ("AFC_ACE", "AFC_ACE2", "AFC_ACE2K"):
            with self.subTest(kind=kind):
                output, _ = render_start(1, "1", ace=dict(STAGED, kind=kind))
                self.assertIn('AUTOLOAD="1:lane2"', output)

    def test_every_autoloaded_head_is_passed_on_in_order(self):
        ace = {"lanes": {"lane4": {"extruder": "extruder3", "prep": True},
                         "lane2": {"extruder": "extruder1", "prep": True}}}
        output, _ = render_start(1, "1,3", ace=ace)
        self.assertIn('AUTOLOAD="1:lane2,3:lane4"', output)

    def test_empty_ace_lane_keeps_todays_no_filament_cancel(self):
        ace = {"lanes": {"lane2": {"extruder": "extruder1", "prep": False}}}
        output, messages = render_start(1, "1", ace=ace)
        self.assert_cancel(output, messages, "no filament detected in selected T1")

    def test_hand_fed_head_with_no_spool_in_its_slot_prints(self):
        one = {"lane2": {"extruder": "extruder1", "prep": False}}
        two = dict(one, lane5={"extruder": "extruder1", "prep": False})
        for lanes in (one, two):
            with self.subTest(lanes=lanes):
                output, messages = render_start(1, "1", {1}, ace={"lanes": lanes})
                self.assertNotIn("CANCEL_PRINT", output)
                self.assertNotIn("AUTOLOAD=", output)
                self.assertEqual(messages, [])

    def test_switch_on_is_not_enough_while_the_ace_may_hold_the_filament(self):
        # A busy ACE reads a staged spool's slot as empty, and a disconnected
        # one says nothing about its slots
        staged = {"lanes": {"lane2": {"extruder": "extruder1", "prep": False,
                                      "loaded_to_hub": True}}}
        output, messages = render_start(1, "1", {1}, ace=staged)
        self.assert_cancel(output, messages, "no filament detected in selected T1")
        offline = {"lanes": {"lane2": {"extruder": "extruder1", "prep": False}},
                   "connected": False}
        output, messages = render_start(1, "1", {1}, ace=offline)
        self.assert_cancel(output, messages, "the ACE isn't ready")

    def test_ghost_tag_slot_cancels_like_an_empty_one(self):
        # A ghost RFID tag fills in sku/material while the slot stays empty, so
        # presence is read from prep only.
        ace = {"lanes": {"lane2": {"extruder": "extruder1", "prep": False,
                                   "sku": "AHPLDB-107", "material": "PLA"}}}
        output, messages = render_start(1, "1", ace=ace)
        self.assert_cancel(output, messages, "no filament detected in selected T1")

    def test_two_ace_lanes_on_one_head_never_guess(self):
        ace = {"lanes": {"lane2": {"extruder": "extruder1", "prep": True},
                         "lane5": {"extruder": "extruder1", "prep": True}}}
        output, messages = render_start(1, "1", ace=ace)
        self.assert_cancel(output, messages,
                           "T1 is fed by more than one ACE lane (lane2, lane5)")

    def test_switch_off_cancels_and_names_the_switch(self):
        ace = dict(STAGED, saved=0)
        output, messages = render_start(1, "1", {1}, ace=ace)
        self.assert_cancel(output, messages,
                           "T1 has no filament loaded (lane2 is ready in the ACE)")
        self.assertIn("turn on AFC_AUTOLOAD", messages[0])

    def test_switch_on_or_unset_loads(self):
        for saved in (1, "absent", None):
            with self.subTest(saved=saved):
                output, _ = render_start(1, "1", ace=dict(STAGED, saved=saved))
                self.assertIn('AUTOLOAD="1:lane2"', output)

    def test_ace_not_ready_cancels(self):
        for ace in (dict(STAGED, connected=False), dict(STAGED, afc_error=True)):
            with self.subTest(ace=ace):
                output, messages = render_start(1, "1", ace=ace)
                self.assert_cancel(output, messages,
                                   "the ACE isn't ready, so T1 can't be loaded")

    def test_loaded_lane_with_an_empty_switch_is_unclear_and_cancels(self):
        ace = dict(STAGED, lane_loaded={1: "lane2"})
        ace["lanes"] = {"lane2": {"extruder": "extruder1", "prep": True,
                                  "tool_loaded": True}}
        output, messages = render_start(1, "1", ace=ace)
        self.assert_cancel(
            output, messages,
            "AFC says lane2 is loaded in T1, but T1's filament switch is empty")

    def test_a_loaded_head_prints_exactly_as_before(self):
        ace = {"lanes": {"lane2": {"extruder": "extruder1", "prep": True,
                                   "tool_loaded": True}},
               "lane_loaded": {1: "lane2"}}
        output, messages = render_start(1, "1", {1}, ace=ace)
        self.assertEqual(messages, [])
        self.assertNotIn("AUTOLOAD=", output)
        self.assertEqual(strip_comments(output),
                         strip_comments(render_start(1, "1", {1})[0]))

    def test_a_standalone_head_keeps_the_switch_only_check(self):
        # lane extruder1 is fed straight into its toolhead: no ACE unit object
        # is named by its unit, so the ACE rules do not apply to T1.
        lanes = {"lane3": {"extruder": "extruder2", "prep": True},
                 "extruder1": {"extruder": "extruder1", "unit": "Turtle_1",
                               "prep": True}}
        output, messages = render_start(1, "1", ace={"lanes": lanes})
        self.assert_cancel(output, messages, "no filament detected in selected T1")
        output, messages = render_start(1, "1", {1}, ace={"lanes": lanes})
        self.assertNotIn("CANCEL_PRINT", output)
        self.assertNotIn("AUTOLOAD=", output)
        self.assertEqual(messages, [])

    def test_one_cancel_for_several_bad_heads(self):
        ace = {"lanes": {"lane2": {"extruder": "extruder1", "prep": False},
                         "lane3": {"extruder": "extruder2", "prep": True},
                         "lane4": {"extruder": "extruder2", "prep": True}}}
        output, messages = render_start(1, "1,2", ace=ace)
        self.assertEqual(strip_comments(output).count("CANCEL_PRINT"), 1)
        self.assertEqual(len(messages), 2)
        self.assertIn("no filament detected in selected T1", messages[0])
        self.assertIn("more than one ACE lane", messages[1])


def render_rest(tools, autoload="", purge=0, need_purge=(False,) * 4,
                lane_loaded=None, commands=("C5_CLEAR_NEED_PURGE",),
                extra=None):
    printer = {
        "output_pin purge": {"value": float(purge)},
        "output_pin bed_leveling": {"value": 1.},
        "output_pin purge_line": {"value": 0.},
        "output_pin purge_line_all_tools": {"value": 0.},
        "creator5_toolchanger": {"build_plate_detected": True,
                                 "need_purge": list(need_purge)},
        "gcode": {"commands": {name: {} for name in commands}},
        "gcode_macro C5_LOAD_FILAMENT": {"auto_load_filament": 80.},
        "bed_mesh": {"profiles": {}},
        "toolhead": {"axis_minimum": {"x": 0., "y": 0.},
                     "axis_maximum": {"x": 280., "y": 280.}},
        "exclude_object": {"objects": []},
        "configfile": {"settings": {}},
    }
    for index in range(4):
        printer["AFC_extruder extruder%d" % index] = {
            "lane_loaded": (lane_loaded or {}).get(index)}
    params = {"TOOL": tools.split(",")[0], "TOOLS": tools, "HOTEND": "220",
              "BED": "60", "PURGE": str(purge), "BUILDPLATE_CHECK": "0"}
    if autoload:
        params["AUTOLOAD"] = autoload
    params.update(extra or {})
    messages = []
    output = macro_template(CONFIG, "_OC_PRINT_START_REST").render({
        "printer": printer,
        "params": params,
        "rawparams": "",
        "action_raise_error": lambda message: (_ for _ in ()).throw(
            ValueError(message)),
        "action_respond_info": lambda message: messages.append(message) or "",
    })
    return strip_comments(output)


class PrintStartAceLoadLoopTests(unittest.TestCase):
    """_OC_PRINT_START_REST loads the AUTOLOAD heads inside the prime loop."""

    LOAD_STEPS = ("AFC_SELECT_TOOL TOOL=extruder1", "C5_MOVE_TO_PURGE_BUCKET",
                  "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=218.0",
                  "_AFC_TOOL_LOAD LANE=lane2",
                  "_OC_AUTOLOAD_CHECK T=1 LANE=lane2", "C5_TOOL_PURGE",
                  "C5_CLEAR_NEED_PURGE T=1", "C5_LEAVE_PURGE_BUCKET",
                  "AFC_UNSELECT_TOOL")

    def test_load_runs_hot_at_the_bucket_then_purges_once_and_clears(self):
        lines = render_rest("1", autoload="1:lane2")
        order = [lines.index(step) for step in self.LOAD_STEPS]
        self.assertEqual(order, sorted(order), lines)
        self.assertEqual(lines.count("C5_TOOL_PURGE"), 1)
        self.assertNotIn("C5_TOOL_PURGE LENGTH=80.0", lines)
        self.assertIn('RESPOND MSG="T1: new ACE filament (lane2), purging"',
                      lines)
        # a cancel asked for during the heat-up still stops before the load
        wait = lines.index("TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=218.0")
        load = lines.index("_AFC_TOOL_LOAD LANE=lane2")
        self.assertIn("_OC_START_CHECK", lines[wait:load])

    def test_two_heads_are_loaded_one_at_a_time_with_one_purge_each(self):
        for purge in (0, 1):
            with self.subTest(purge=purge):
                lines = render_rest("1,3", autoload="1:lane2,3:lane4",
                                    purge=purge)
                self.assertEqual(lines.count("C5_TOOL_PURGE"), 2)
                self.assertEqual(lines.count("_AFC_TOOL_LOAD LANE=lane2"), 1)
                self.assertEqual(lines.count("_AFC_TOOL_LOAD LANE=lane4"), 1)
                order = [lines.index(step) for step in (
                    "_AFC_TOOL_LOAD LANE=lane2", "AFC_UNSELECT_TOOL",
                    "AFC_SELECT_TOOL TOOL=extruder3", "_AFC_TOOL_LOAD LANE=lane4")]
                self.assertEqual(order, sorted(order), lines)

    def test_a_marked_ace_head_purges_the_common_length_without_a_load(self):
        lines = render_rest("1", need_purge=(False, True, False, False),
                            lane_loaded={1: "lane2"})
        self.assertNotIn("_AFC_TOOL_LOAD LANE=lane2", lines)
        self.assertEqual(lines.count("C5_TOOL_PURGE"), 1)
        self.assertIn("C5_CLEAR_NEED_PURGE T=1", lines)

    def test_a_marked_standalone_head_keeps_its_hand_load_length(self):
        lines = render_rest("1", need_purge=(False, True, False, False),
                            lane_loaded={1: "extruder1"})
        self.assertIn("C5_TOOL_PURGE LENGTH=80.0", lines)
        self.assertIn('RESPOND MSG="T1: new filament, purging 80 mm"', lines)

    def test_no_autoload_leaves_the_loop_as_it_was(self):
        self.assertEqual(render_rest("1"), render_rest("1", autoload="bad"))
        self.assertNotIn("TOOL_LOAD", " ".join(render_rest("1", purge=1)))

    def test_an_older_kalico_without_the_clear_command_still_loads(self):
        lines = render_rest("1", autoload="1:lane2", commands=())
        self.assertIn("_AFC_TOOL_LOAD LANE=lane2", lines)
        self.assertEqual(lines.count("C5_TOOL_PURGE"), 1)
        self.assertFalse(any("C5_CLEAR_NEED_PURGE" in line for line in lines))


def render_autoload_check(lane="lane2", tool_loaded=True, paused=False,
                          error_state=False):
    printer = {
        "pause_resume": {"is_paused": paused},
        "AFC": {"error_state": error_state},
        "AFC_lane lane2": {"tool_loaded": tool_loaded},
    }
    def raise_error(message):
        raise ValueError(message)
    return macro_template(CONFIG, "_OC_AUTOLOAD_CHECK").render(
        printer=printer, params={"T": "1", "LANE": lane},
        action_raise_error=raise_error)


class AutoloadCheckTests(unittest.TestCase):
    def test_a_good_load_does_nothing(self):
        self.assertEqual(strip_comments(render_autoload_check()), [])

    def test_a_failed_load_raises_so_the_print_cancels(self):
        for name, kwargs in (("paused", {"paused": True}),
                            ("afc error", {"error_state": True}),
                            ("not loaded", {"tool_loaded": False}),
                            ("unknown lane", {"lane": "lane9"})):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "failed"):
                    render_autoload_check(**kwargs)


def render_entry(params, maps):
    printer = {"AFC": {"lanes": ["extruder%d" % i for i in range(4)]}}
    for head, tool in enumerate(maps):
        # AFC reports map as a list
        printer["AFC_lane extruder%d" % head] = {
            "map": ["T%d" % tool], "extruder": "extruder%d" % head}
    return macro_template(CONFIG, "C5_PRINT_START").render(
        printer=printer, params=params, rawparams="")


class PrintStartMappingTests(unittest.TestCase):
    def test_unmapped_parameters_pass_through(self):
        output = render_entry({"TOOL": "1", "TOOLS": "1,2", "HOTEND1": "230"},
                              [0, 1, 2, 3])
        self.assertIn('TOOL="1" TOOLS="1,2" HOTEND1="230"', output)

    def test_colour_moved_to_another_head_heats_that_head(self):
        # T1's colour picked on head 2, and T2's on head 1
        output = render_entry({"TOOL": "1", "TOOLS": "0,1", "HOTEND1": "230",
                               "IDLE1": "150", "MATERIAL1": "PLA Silk",
                               "USED_TOOLS": "1,3", "HOTEND": "220"},
                              [0, 2, 1, 3])
        self.assertIn('TOOL="2" TOOLS="0,2" HOTEND2="230" IDLE2="150" '
                      'MATERIAL2="PLA Silk" USED_TOOLS="2,3" HOTEND="220"',
                      output)

    def test_without_afc_nothing_moves(self):
        output = macro_template(CONFIG, "C5_PRINT_START").render(
            printer={}, params={"TOOL": "3", "HOTEND3": "240"}, rawparams="")
        self.assertIn('TOOL="3" HOTEND3="240"', output)


class PrintStartLightTests(unittest.TestCase):
    def light(self, back, printer):
        out = macro_template(CONFIG, "_OC_LIGHT").render(back=back, printer=printer)
        return [line.strip() for line in out.splitlines() if line.strip() and not line.startswith("#")]

    def test_light_comes_back_first(self):
        output = macro_template(CONFIG, "C5_PRINT_START").render(
            printer={}, params={"TOOL": "0"}, rawparams="")
        self.assertLess(output.index("_OC_LIGHT"), output.index("_C5_PRINT_START_AFTER_BOOT"))
        self.assertEqual(self.light(0.6, {"led chamber_led": {}}), [
            "SET_LED LED=chamber_led WHITE=0.6",
            "SET_GCODE_VARIABLE MACRO=_OC_LIGHT VARIABLE=back VALUE=0"])

    def test_light_left_alone(self):
        self.assertEqual(self.light(0, {"led chamber_led": {}}), [])   # not turned off by the screen
        self.assertEqual(self.light(1, {}), [])


def render_runout(name, tool, sensors, temp=220, commands=(), docked=0):
    printer = {
        "gcode_macro C5_FILAMENT_RUNOUT": {
            "tool": tool, "temp": temp, "load_length": 120, "load_speed": 8,
            "docked": docked,
        },
        "extruder": {"target": 215.},
        "extruder1": {"target": 216.},
        "extruder2": {"target": 217.},
        "extruder3": {"target": 218.},
        "gcode": {"commands": {command: {} for command in commands}},
    }
    printer.update(sensors)
    return macro_template(FILAMENT_CONFIG, name).render(
        printer=printer, params={})


class RunoutWaitTests(unittest.TestCase):
    def render_runout_macro(self, params, z=10., delay=False):
        printer = {"extruder1": {"target": 220., "can_extrude": True},
                   "toolhead": {"position": {"z": z}, "axis_maximum": {"z": 300.}}}
        if delay:
            printer["output_pin runout_delay"] = {"value": 1.}
        return macro_template(FILAMENT_CONFIG, "C5_FILAMENT_RUNOUT").render(
            printer=printer, params=params, retract_length=100, retract_speed=10,
            runout_park_x=125, runout_park_y=125)

    def test_runout_without_backup_waits_at_the_bucket(self):
        output = self.render_runout_macro({"TOOL": "1"})
        self.assertLess(output.index("G1 E-100"),
                        output.index("C5_MOVE_TO_PURGE_BUCKET"))
        self.assertLess(output.index("C5_MOVE_TO_PURGE_BUCKET"),
                        output.index("_OC_RUNOUT_PROMPT"))

    def test_runout_delay_docks_and_centres_the_carriage_before_asking(self):
        output = self.render_runout_macro({"TOOL": "1"}, delay=True)
        self.assertNotIn("C5_MOVE_TO_PURGE_BUCKET", output)
        order = [output.index(step) for step in (
            "G1 E-100", "C5_TOOL_DOCK", "VARIABLE=docked VALUE=1",
            "G1 X125 Y125", "_OC_RUNOUT_PROMPT")]
        self.assertEqual(order, sorted(order))

    def test_runout_delay_still_switches_to_a_backup_tool(self):
        output = self.render_runout_macro({"TOOL": "1", "TO": "2"}, delay=True)
        self.assertIn("_OC_RUNOUT_SWITCH TO=2", output)
        self.assertNotIn("C5_TOOL_DOCK", output)

    def test_runout_with_backup_lifts_then_switches_without_pausing(self):
        output = self.render_runout_macro({"TOOL": "1", "TO": "2"})
        self.assertLess(output.index("G1 E-100"), output.index("G1 Z5"))
        self.assertLess(output.index("G1 Z5"), output.index("_OC_RUNOUT_SWITCH TO=2"))
        self.assertNotIn("C5_MOVE_TO_PURGE_BUCKET", output)
        self.assertNotIn("PAUSE", [line.strip() for line in output.splitlines()])
        # no lift past the top of Z
        self.assertNotIn("G1 Z5", self.render_runout_macro({"TOOL": "1", "TO": "2"}, z=297.))

    def test_prompt_loads_only_from_the_button(self):
        output = render_runout("_OC_RUNOUT_PROMPT", 1, {})
        self.assertIn("Load|_OC_RUNOUT_LOAD_CONTINUE|primary", output)
        self.assertNotIn("C5_TOOL_PURGE", output)

    def test_load_resumes_with_a_purge_at_the_load_speed(self):
        output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 1, {
            "filament_switch_sensor extruder1_tool_start": {
                "filament_detected": True},
        })
        # RESUME does the purge and the prime; purging here too would purge twice
        self.assertIn("RESUME PURGE_LENGTH=120 PURGE_SPEED=8", output)
        self.assertNotIn("C5_TOOL_PURGE", output)
        self.assertNotIn("G1 E5", output)
        self.assertNotIn("AFC_SELECT_TOOL", output)

    def test_load_picks_up_a_docked_tool_before_resuming(self):
        output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 1, {
            "filament_switch_sensor extruder1_tool_start": {
                "filament_detected": True},
        }, docked=1)
        self.assertLess(output.index("TEMPERATURE_WAIT"),
                        output.index("AFC_SELECT_TOOL TOOL=extruder1"))
        self.assertLess(output.index("AFC_SELECT_TOOL TOOL=extruder1"),
                        output.index("RESUME PURGE_LENGTH=120 PURGE_SPEED=8"))

    def test_docked_prompt_says_the_tool_is_docked(self):
        self.assertIn("T1 is docked", render_runout("_OC_RUNOUT_PROMPT", 1, {}, docked=1))
        self.assertNotIn("is docked", render_runout("_OC_RUNOUT_PROMPT", 1, {}))

    def test_load_clears_the_new_filament_mark_after_its_purge(self):
        sensors = {"filament_switch_sensor extruder1_tool_start": {
            "filament_detected": True}}
        output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 1, sensors,
                               commands=("C5_CLEAR_NEED_PURGE",))
        # RESUME purges the refill (PURGE_LENGTH), then the mark is cleared
        self.assertLess(output.index("RESUME PURGE_LENGTH="),
                        output.index("C5_CLEAR_NEED_PURGE T=1"))
        # an older Kalico without the command still loads and resumes
        output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 1, sensors)
        self.assertNotIn("C5_CLEAR_NEED_PURGE", output)
        self.assertIn("RESUME", output)


class RunoutFilamentTests(unittest.TestCase):
    def test_prompt_offers_t0_only_when_selected_sensor_detects_filament(self):
        for name, sensors, detected in T0_SENSOR_CASES:
            with self.subTest(name=name):
                output = render_runout("_OC_RUNOUT_PROMPT", 3, sensors)
                self.assertEqual(
                    "_OC_RUNOUT_SWITCH TO=0" in output, detected)
                self.assertNotIn("_OC_RUNOUT_SWITCH TO=3", output)
                self.assertNotIn("_OC_RUNOUT_SWITCH TO=1", output)
                self.assertNotIn("_OC_RUNOUT_SWITCH TO=2", output)

    def test_prompt_keeps_nonzero_detection_and_excludes_loaded_current_tool(self):
        for detected in (False, True):
            with self.subTest(detected=detected):
                sensors = {
                    "filament_switch_sensor extruder1_tool_start": {
                        "filament_detected": detected},
                }
                output = render_runout("_OC_RUNOUT_PROMPT", 0, sensors)
                self.assertEqual("_OC_RUNOUT_SWITCH TO=1" in output, detected)
        output = render_runout("_OC_RUNOUT_PROMPT", 1, {
            "filament_switch_sensor extruder1_tool_start": {
                "filament_detected": True},
        })
        self.assertNotIn("_OC_RUNOUT_SWITCH TO=1", output)

    def test_t0_load_continuation_uses_sensor_guard_and_physical_heater(self):
        for name, sensors, allowed in T0_SENSOR_CASES:
            with self.subTest(name=name):
                output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 0, sensors)
                if allowed:
                    self.assertIn(
                        "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=220",
                        output)
                    self.assertIn(
                        "TEMPERATURE_WAIT SENSOR=extruder MINIMUM=218", output)
                    self.assertIn("RESUME PURGE_LENGTH=120 PURGE_SPEED=8",
                                  output)
                    self.assertNotIn("HEATER=extruder0", output)
                    self.assertNotIn("SENSOR=extruder0", output)
                else:
                    self.assertIn("No filament detected in T0", output)
                    self.assertNotIn("SET_HEATER_TEMPERATURE", output)
                    self.assertNotIn("C5_TOOL_PURGE", output)
                    self.assertNotIn("G1 ", output)
                    self.assertNotIn("RESUME", output)

    def test_load_continuation_uses_physical_heater_target_when_temp_unset(self):
        output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 0, {
            ALIAS_SENSOR: {"filament_detected": True},
        }, temp=0)
        self.assertIn(
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=215.0", output)
        self.assertIn(
            "TEMPERATURE_WAIT SENSOR=extruder MINIMUM=213.0", output)

    def test_load_continuation_keeps_cold_tool_rejection(self):
        output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 0, {
            ALIAS_SENSOR: {"filament_detected": True},
        }, temp=140)
        self.assertIn("T0 has no print temperature to load at", output)
        self.assertNotIn("SET_HEATER_TEMPERATURE", output)
        self.assertNotIn("C5_TOOL_PURGE", output)
        self.assertNotIn("RESUME", output)

    def test_nonzero_load_continuation_keeps_detection_and_physical_heater(self):
        for detected in (False, True):
            with self.subTest(detected=detected):
                output = render_runout("_OC_RUNOUT_LOAD_CONTINUE", 1, {
                    "filament_switch_sensor extruder1_tool_start": {
                        "filament_detected": detected},
                })
                if detected:
                    self.assertIn(
                        "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=220",
                        output)
                    self.assertIn("RESUME", output)
                else:
                    self.assertIn("No filament detected in T1", output)
                    self.assertNotIn("SET_HEATER_TEMPERATURE", output)
                    self.assertNotIn("RESUME", output)


class StopMacroMachine:
    """Execute real stop/cancel templates against the Creator 5/AFC boundary.

    Provider contracts: AFC_extruder.on_shuttle reads fresh pins and reports
    false on invalid sensors; Creator 5 UI status may be cached for a second.
    AFC_UNSELECT_TOOL resolves the selected physical extruder, not current_load,
    and falls back to the unavailable legacy command when it is not mounted.
    C5_TOOL_DOCK freshly validates sensors and is a no-op on an empty shuttle.
    """

    MACROS = {"C5_PRINT_STOP", "CANCEL_PRINT", "_OC_PRINT_START_REST"}

    def __init__(self, attached=None, selected="extruder", current_load=None,
                 homed="xyz", lower_bed=True, sensor_error=None,
                 cached_tool=None, state="printing", z=245., park=None,
                 dock_on_cancel=None):
        self.attached = attached
        self.sensor_error = sensor_error
        self.cached_tool = cached_tool
        self.current_load = current_load
        self.status = {
            "toolhead": {
                "homed_axes": homed, "extruder": selected,
                "axis_maximum": {"z": 250.}, "position": {"z": z},
            },
            "print_stats": {"state": state},
            "output_pin lower_bed_on_end": {"value": float(lower_bed)},
            # C5_SAVE_BABYSTEP is optional; model a firmware without it.
            "gcode": {"commands": {}},
        }
        # park=None models a Kalico without the park_carriage_on_end switch.
        if park is not None:
            self.status["output_pin park_carriage_on_end"] = {
                "value": float(park)}
        # dock_on_cancel=None models a Kalico without the switch (default on).
        if dock_on_cancel is not None:
            self.status["output_pin dock_on_cancel"] = {
                "value": float(dock_on_cancel)}
        self.parked_empty = None
        self.heaters = [220., 215., 210., 205., 60.]
        self.fans = {0: 1., 2: 1., 3: 1.}
        self.messages = []
        self.commands = []
        self.docked = []
        self.z_moves = []
        self.mapping_reset = False
        self.motors_enabled = True
        self.end_tune_restored = False
        self.afc_unselect_count = 0
        self.afc_state = "printing"
        self.active_spool = "print-spool"
        self.relative = False
        self.saved_relative = False
        self.variables = {}

    def on_shuttle(self, tool):
        # _sensor_state invalidates the UI cache even when validation fails.
        self.cached_tool = None
        return self.sensor_error is None and self.attached == tool

    def __getitem__(self, name):
        if name == "creator5_toolchanger":
            return {
                "active_tool": self.cached_tool,
                "sensor_error": self.sensor_error,
                "build_plate_detected": False,
            }
        if name == "AFC":
            return {"current_load": self.current_load}
        if name.startswith("AFC_extruder "):
            alias = name.split()[1]
            tool = int(alias.removeprefix("extruder") or "0")
            return {
                "on_shuttle": self.on_shuttle(tool),
                "mount_sensor_error": self.sensor_error,
            }
        return self.status[name]

    def __contains__(self, name):
        return (name in self.status or name in ("AFC", "creator5_toolchanger")
                or name in ("AFC_extruder extruder0", "AFC_extruder extruder1",
                            "AFC_extruder extruder2", "AFC_extruder extruder3"))

    def dock(self):
        if self.sensor_error:
            raise ValueError(self.sensor_error)
        if self.attached is not None:
            self.docked.append(self.attached)
            self.attached = None

    def execute(self, name):
        def raise_error(message):
            raise ValueError(message)

        words = name.split()
        command = words[0]
        if command in self.MACROS:
            params = {}
            for word in words[1:]:
                if "=" in word:
                    key, value = word.split("=", 1)
                    params[key] = value.strip('"')
            # Klipper renders each nested macro when its command executes,
            # but completes that render before executing any of its G-code.
            rendered = macro_template(CONFIG, command).render(
                printer=self, params=params, rawparams="",
                action_raise_error=raise_error,
                action_respond_info=lambda text: self.messages.append(text) or "")
            for line in rendered.splitlines():
                line = line.split("#", 1)[0].strip()
                if line:
                    self.execute(line)
            return
        self.commands.append(name)
        if command == "CANCEL_PRINT_BASE":
            self.status["print_stats"]["state"] = "cancelled"
        elif command == "TURN_OFF_HEATERS":
            self.heaters = [0.] * len(self.heaters)
        elif command == "M107":
            self.fans[int(words[1][1:]) if len(words) > 1 else 0] = 0.
        elif command == "AFC_UNSELECT_TOOL":
            self.afc_unselect_count += 1
            selected = self.status["toolhead"]["extruder"]
            tool = int(selected.removeprefix("extruder") or "0")
            if not self.on_shuttle(tool):
                raise ValueError('Unknown command: "UNSELECT_TOOL"')
            self.afc_state = "tool_dock"
            self.dock()
            self.active_spool = None
            self.afc_state = "idle"
        elif command == "C5_TOOL_DOCK":
            self.dock()
        elif command == "SAVE_GCODE_STATE":
            self.saved_relative = self.relative
        elif command == "G91":
            self.relative = True
        elif command == "G90":
            self.relative = False
        elif command == "RESTORE_GCODE_STATE":
            self.relative = self.saved_relative
        elif command == "G1":
            z = float(next(word[1:] for word in words if word.startswith("Z")))
            position = self.status["toolhead"]["position"]
            position["z"] = position["z"] + z if self.relative else z
            self.z_moves.append(position["z"])
        elif command == "C5_PARK_CARRIAGE":
            self.parked_empty = self.attached is None and self.motors_enabled
        elif command == "C5_LOWER_BED":
            self.status["toolhead"]["position"]["z"] = 250.
            self.z_moves.append(250.)
        elif command == "RESET_AFC_MAPPING":
            self.mapping_reset = True
        elif command == "M84":
            self.motors_enabled = False
        elif command == "C5_PRINT_END_TUNE":
            self.end_tune_restored = True
        elif command == "SET_GCODE_VARIABLE":
            fields = dict(word.split("=", 1) for word in words[1:])
            self.variables[(fields["MACRO"], fields["VARIABLE"])] = fields["VALUE"]
        elif command not in ("M400", "STEPPER_RESONANCE_DAMP_DISABLE",
                             "SET_PAUSE_NEXT_LAYER", "SET_PAUSE_AT_LAYER",
                             "SET_SKEW", "_OC_PRINT_SWITCHES_RESTORE"):
            raise AssertionError("Unmodelled command: %s" % name)


class PrintSwitchOverrideTests(unittest.TestCase):
    def render(self, name, printer, params):
        lines = macro_template(CONFIG, name).render(printer=printer, params=params)
        return [line.strip() for line in lines.splitlines() if line.strip()]

    def test_override_sets_the_switch_and_remembers_the_old_value(self):
        printer = {"output_pin purge_wipe": {"value": 0.},
                   "output_pin runout_delay": {"value": 1.}}
        lines = self.render("_OC_PRINT_SWITCHES", printer,
                            {"PURGE_WIPE": "1", "RUNOUT_DELAY": "1"})
        self.assertIn("SET_PIN PIN=purge_wipe VALUE=1", lines)
        # already on: left alone and not restored
        self.assertFalse(any("PIN=runout_delay" in line for line in lines))
        self.assertIn("SET_GCODE_VARIABLE MACRO=_OC_PRINT_SWITCHES "
                      "VARIABLE=restore VALUE=\"'purge_wipe=0'\"", lines)

    def test_print_stop_restores_what_print_start_changed(self):
        printer = {"gcode_macro _OC_PRINT_SWITCHES":
                   {"restore": "purge_wipe=0,runout_delay=1"}}
        lines = self.render("_OC_PRINT_SWITCHES_RESTORE", printer, {})
        self.assertEqual(lines[:2], ["SET_PIN PIN=purge_wipe VALUE=0",
                                     "SET_PIN PIN=runout_delay VALUE=1"])


class PrintStopTests(unittest.TestCase):
    def assert_shutdown(self, machine):
        self.assertEqual(machine.heaters, [0., 0., 0., 0., 0.])
        self.assertEqual(machine.fans, {0: 0., 2: 0., 3: 0.})

    def assert_cleanup(self, machine):
        self.assert_shutdown(machine)
        self.assertTrue(machine.mapping_reset)
        self.assertFalse(machine.motors_enabled)
        self.assertTrue(machine.end_tune_restored)

    def test_missing_plate_cancel_with_empty_shuttle_finishes_cleanup(self):
        machine = StopMacroMachine()
        machine.execute("_OC_PRINT_START_REST")
        self.assertEqual(machine.status["print_stats"]["state"], "cancelled")
        self.assertIn("build plate not detected", machine.messages[0])
        self.assert_cleanup(machine)
        self.assertEqual(machine.docked, [])
        self.assertEqual(machine.afc_unselect_count, 0)
        self.assertEqual(machine.z_moves, [250., 250.])

    def test_loaded_lane_is_not_evidence_of_an_attached_head(self):
        machine = StopMacroMachine(current_load="extruder0")
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.afc_unselect_count, 0)
        self.assertEqual(machine.docked, [])

    def test_print_stop_disarms_notower(self):
        machine = StopMacroMachine(attached=0)
        machine.execute("C5_PRINT_STOP")
        self.assertEqual(machine.variables[("_OC_NOTOWER", "armed")], "0")

    def test_matched_heads_keep_afc_bookkeeping_even_without_a_loaded_lane(self):
        for tool, selected in enumerate(
                ("extruder", "extruder1", "extruder2", "extruder3")):
            for current_load in (None, "extruder%d" % tool):
                with self.subTest(tool=tool, current_load=current_load):
                    machine = StopMacroMachine(
                        attached=tool, selected=selected,
                        current_load=current_load)
                    machine.execute("C5_PRINT_STOP")
                    self.assert_cleanup(machine)
                    self.assertEqual(machine.docked, [tool])
                    self.assertEqual(machine.afc_unselect_count, 1)
                    self.assertEqual(machine.afc_state, "idle")
                    self.assertIsNone(machine.active_spool)

    def test_mismatched_selected_extruder_docks_the_physical_head(self):
        machine = StopMacroMachine(
            attached=3, selected="extruder", current_load="extruder0")
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.docked, [3])
        self.assertEqual(machine.afc_unselect_count, 0)

    def test_stale_empty_ui_status_does_not_skip_attached_head(self):
        machine = StopMacroMachine(attached=0, cached_tool=None)
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.docked, [0])
        self.assertEqual(machine.afc_unselect_count, 1)

    def test_stale_attached_ui_status_does_not_trigger_legacy_unselect(self):
        machine = StopMacroMachine(attached=None, cached_tool=0)
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.docked, [])
        self.assertEqual(machine.afc_unselect_count, 0)

    def test_invalid_sensors_fail_closed_after_heaters_and_fans_stop(self):
        machine = StopMacroMachine(
            sensor_error="Conflicting dock/grab sensors; motion blocked")
        with self.assertRaisesRegex(ValueError, "Conflicting dock/grab"):
            machine.execute("C5_PRINT_STOP")
        self.assert_shutdown(machine)
        self.assertEqual(machine.docked, [])
        self.assertEqual(machine.afc_unselect_count, 0)
        self.assertFalse(machine.mapping_reset)
        self.assertTrue(machine.motors_enabled)

    def test_partial_homing_never_docks_and_only_lowers_a_homed_z(self):
        for homed, moves in (("", []), ("xy", []), ("z", [250.])):
            with self.subTest(homed=homed):
                machine = StopMacroMachine(attached=2, homed=homed)
                machine.execute("C5_PRINT_STOP")
                self.assert_cleanup(machine)
                self.assertEqual(machine.docked, [])
                self.assertEqual(machine.afc_unselect_count, 0)
                self.assertEqual(machine.z_moves, moves)

    def test_lower_bed_disabled_preserves_bounded_end_hop(self):
        machine = StopMacroMachine(attached=1, selected="extruder1",
                                   lower_bed=False, z=249.)
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.z_moves, [250.])
        self.assertEqual(machine.docked, [1])

    def test_park_carriage_on_end_parks_the_empty_carriage_before_motors_off(self):
        machine = StopMacroMachine(attached=1, selected="extruder1", park=True)
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.docked, [1])
        self.assertTrue(machine.parked_empty)
        commands = [c.split()[0] for c in machine.commands]
        self.assertLess(commands.index("AFC_UNSELECT_TOOL"),
                        commands.index("C5_PARK_CARRIAGE"))
        self.assertLess(commands.index("C5_PARK_CARRIAGE"), commands.index("M84"))

    def test_park_off_or_missing_switch_never_parks(self):
        for park in (False, None):
            with self.subTest(park=park):
                machine = StopMacroMachine(attached=0, park=park)
                machine.execute("C5_PRINT_STOP")
                self.assert_cleanup(machine)
                self.assertEqual(machine.docked, [0])
                self.assertIsNone(machine.parked_empty)

    def test_park_needs_xyz_homed(self):
        for homed in ("", "xy", "z"):
            with self.subTest(homed=homed):
                machine = StopMacroMachine(attached=2, homed=homed, park=True)
                machine.execute("C5_PRINT_STOP")
                self.assert_cleanup(machine)
                self.assertIsNone(machine.parked_empty)

    def test_failed_dock_never_parks(self):
        machine = StopMacroMachine(
            sensor_error="Conflicting dock/grab sensors; motion blocked",
            park=True)
        with self.assertRaisesRegex(ValueError, "Conflicting dock/grab"):
            machine.execute("C5_PRINT_STOP")
        self.assertIsNone(machine.parked_empty)

    def test_cancel_mid_print_parks_but_idle_cancel_does_not(self):
        for state, parked in (("printing", True), ("standby", None)):
            with self.subTest(state=state):
                machine = StopMacroMachine(attached=1, state=state, park=True)
                machine.execute("CANCEL_PRINT")
                self.assertEqual(machine.parked_empty, parked)

    def test_cancel_with_dock_on_cancel_off_leaves_the_tool_on_the_head(self):
        machine = StopMacroMachine(attached=1, selected="extruder1",
                                   dock_on_cancel=False)
        machine.execute("CANCEL_PRINT")
        self.assert_shutdown(machine)
        self.assertEqual(machine.docked, [])
        self.assertEqual(machine.afc_unselect_count, 0)
        self.assertTrue(machine.mapping_reset)
        self.assertFalse(machine.motors_enabled)
        self.assertTrue(machine.end_tune_restored)

    def test_cancel_with_dock_on_cancel_on_or_missing_docks(self):
        for dock_on_cancel in (True, None):
            with self.subTest(dock_on_cancel=dock_on_cancel):
                machine = StopMacroMachine(attached=1, selected="extruder1",
                                           dock_on_cancel=dock_on_cancel)
                machine.execute("CANCEL_PRINT")
                self.assert_cleanup(machine)
                self.assertEqual(machine.docked, [1])
                self.assertEqual(machine.afc_unselect_count, 1)

    def test_normal_print_stop_ignores_dock_on_cancel_off(self):
        machine = StopMacroMachine(attached=1, selected="extruder1",
                                   dock_on_cancel=False)
        machine.execute("C5_PRINT_STOP")
        self.assert_cleanup(machine)
        self.assertEqual(machine.docked, [1])

    def test_idle_cancel_does_not_run_stop_motion(self):
        machine = StopMacroMachine(attached=1, state="standby")
        machine.execute("CANCEL_PRINT")
        self.assertEqual(machine.status["print_stats"]["state"], "cancelled")
        self.assertEqual(machine.fans, {0: 0., 2: 0., 3: 0.})
        self.assertEqual(machine.z_moves, [])
        self.assertEqual(machine.docked, [])
        self.assertFalse(machine.mapping_reset)


if __name__ == "__main__":
    unittest.main()
