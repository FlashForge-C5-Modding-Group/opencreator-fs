import ast
import pathlib
import re
import textwrap
import unittest

import jinja2


CONFIG_DIR = (pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" /
              "data" / "config")
MPC_CONFIG = CONFIG_DIR / "printer.mpc.cfg"
START_CONFIG = CONFIG_DIR / "printer.creator5.cfg"


class RaisedError(Exception):
    pass


def section(path, name):
    text = path.read_text(encoding="utf-8")
    body = text.split("[%s]\n" % name, 1)[1]
    return body.split("\n[", 1)[0]


def variables(body):
    found = {}
    for match in re.finditer(r"^variable_(\w+):(.*?)(?=^\S)", body + "\nx",
                             re.M | re.S):
        lines = [re.sub(r"\s+#.*$", "", line)
                 for line in match.group(2).splitlines()]
        lines = [line for line in lines if not line.strip().startswith("#")]
        found[match.group(1)] = ast.literal_eval("\n".join(lines).strip())
    return found


def render(path, name, printer, params, rawparams=""):
    body = section(path, name)
    gcode = textwrap.dedent(body.split("gcode:\n", 1)[1])
    template = jinja2.Environment("{%", "%}", "{", "}").from_string(gcode)

    def fail(message):
        raise RaisedError(message)

    out = template.render(printer=printer, params=params, rawparams=rawparams,
                          action_raise_error=fail,
                          action_respond_info=lambda m: "",
                          **variables(body))
    return [line.strip() for line in out.splitlines()
            if line.strip() and not line.strip().startswith("#")]


def render_print_start(printer, params):
    printer = dict({"gcode": {"commands": {}}, "gcode_macro LINE_PURGE": {}}, **printer)
    output = []
    for line in render(START_CONFIG, "gcode_macro _C5_PRINT_START_AFTER_BOOT",
                       printer, params):
        if line.split()[0] == "_OC_PRINT_START_REST":
            output.extend(render(START_CONFIG, "gcode_macro _OC_PRINT_START_REST",
                                 printer, params))
        else:
            output.append(line)
    return output


def steps(out):
    """The print start commands without the cancel check points."""
    return [line for line in out if line != "_OC_START_CHECK"]


def printer_state(kalico=True, control="mpc", bed_control="pid",
                  active="extruder"):
    heaters = ["extruder", "extruder1", "extruder2", "extruder3"]
    printer = {
        "toolhead": {"extruder": active, "homed_axes": "xyz"},
        "configfile": {"settings": {h: {"control": control} for h in heaters}},
    }
    printer["configfile"]["settings"]["heater_bed"] = {"control": bed_control}
    for heater in heaters + ["heater_bed"]:
        printer[heater] = {"pid_profile": "default"} if kalico else {}
    return printer


class M109Tests(unittest.TestCase):

    def m109(self, printer, params, raw):
        return render(MPC_CONFIG, "gcode_macro M109", printer, params, raw)

    def test_stock_klipper_passes_through(self):
        self.assertEqual(self.m109(printer_state(kalico=False), {"S": "220"},
                                   "S220"), ["M109.1 S220"])

    def test_kalico_pid_passes_through(self):
        self.assertEqual(self.m109(printer_state(control="pid"), {"S": "220"},
                                   "S220"), ["M109.1 S220"])

    def test_mpc_waits_for_band_on_active_tool(self):
        self.assertEqual(
            self.m109(printer_state(active="extruder1"), {"S": "220"}, "S220"),
            ["M104 S220",
             "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=218.0 MAXIMUM=225.0"])

    def test_mpc_with_tool_uses_afc_deadband(self):
        self.assertEqual(
            self.m109(printer_state(), {"S": "220", "T": "2"}, "S220 T2"),
            ["M109.1 S220 T2 D4"])

    def test_zero_target_passes_through(self):
        self.assertEqual(self.m109(printer_state(), {"S": "0"}, "S0"),
                         ["M109.1 S0"])


class M190Tests(unittest.TestCase):

    def test_pid_bed_passes_through(self):
        self.assertEqual(render(MPC_CONFIG, "gcode_macro M190", printer_state(),
                                {"S": "60"}, "S60"), ["M190.1 S60"])

    def test_mpc_bed_waits_for_band(self):
        self.assertEqual(
            render(MPC_CONFIG, "gcode_macro M190",
                   printer_state(bed_control="mpc"), {"S": "60"}, "S60"),
            ["M140 S60",
             "TEMPERATURE_WAIT SENSOR=heater_bed MINIMUM=58.0 MAXIMUM=65.0"])


class MaterialTests(unittest.TestCase):

    def material(self, printer, params):
        return render(MPC_CONFIG, "gcode_macro _SET_MPC_MATERIAL", printer,
                      params)

    def test_known_material_for_tool(self):
        out = self.material(printer_state(), {"TOOL": "2", "MATERIAL": "petg"})
        self.assertEqual(out[-1], "MPC_SET HEATER=extruder2 "
                                  "FILAMENT_DENSITY=1.27 FILAMENT_HEAT_CAPACITY=2.2")

    def test_unknown_material_uses_defaults(self):
        out = self.material(printer_state(), {"MATERIAL": "PVB"})
        self.assertIn("Unknown material 'PVB'", out[0])
        self.assertEqual(out[-1], "MPC_SET HEATER=extruder "
                                  "FILAMENT_DENSITY=1.2 FILAMENT_HEAT_CAPACITY=1.8")

    def test_stock_klipper_does_nothing(self):
        self.assertEqual(self.material(printer_state(kalico=False),
                                       {"MATERIAL": "PLA"}), [])


class CalibrateTests(unittest.TestCase):

    def test_refuses_stock_klipper(self):
        with self.assertRaisesRegex(RaisedError, "Kalico"):
            render(MPC_CONFIG, "gcode_macro C5_MPC_CALIBRATE",
                   printer_state(kalico=False), {})

    def test_refuses_pid_heater(self):
        with self.assertRaisesRegex(RaisedError, "control: mpc"):
            render(MPC_CONFIG, "gcode_macro C5_MPC_CALIBRATE",
                   printer_state(control="pid"), {"TOOL": "1"})

    def test_calibrates_requested_tool(self):
        out = render(MPC_CONFIG, "gcode_macro C5_MPC_CALIBRATE",
                     printer_state(), {"TOOL": "1", "TARGET": "230"})
        self.assertIn("MPC_CALIBRATE HEATER=extruder1 TARGET=230.0 "
                      "FAN_BREAKPOINTS=10", out)

    def test_calibrates_over_purge_bucket(self):
        for path, name in ((MPC_CONFIG, "gcode_macro C5_MPC_CALIBRATE"),
                           (CONFIG_DIR / "printer.macro.cfg",
                            "gcode_macro C5_PID_CALIBRATE")):
            out = render(path, name, printer_state(), {})
            calibrate = [i for i, line in enumerate(out)
                         if line.startswith(("MPC_CALIBRATE", "PID_CALIBRATE"))]
            self.assertEqual(len(calibrate), 4)
            for i in calibrate:
                self.assertEqual(out[i - 1], "C5_MOVE_TO_PURGE_BUCKET")
                self.assertEqual(out[i + 1:i + 4], ["C5_LEAVE_PURGE_BUCKET", "G90",
                                                    "G1 X250.0 Y250.0 F6000"])


class PrintStartMaterialTests(unittest.TestCase):

    def commands(self, params):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
        }
        for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
            printer["filament_switch_sensor %s_tool_start" % heater] = {
                "filament_detected": True}
        return render_print_start(printer, params)

    def start(self, params):
        return [line for line in self.commands(params)
                if line.startswith("_SET_MPC_MATERIAL")]

    def test_per_tool_materials(self):
        self.assertEqual(
            self.start({"TOOL": "1", "TOOLS": "1,3", "HOTEND": "220",
                        "MATERIAL": "PLA", "MATERIAL3": "PETG"}),
            ['_SET_MPC_MATERIAL TOOL=1 MATERIAL="PLA"',
             '_SET_MPC_MATERIAL TOOL=3 MATERIAL="PETG"'])

    def test_all_tool_materials_do_not_expand_physical_preparation(self):
        out = self.commands({
            "TOOL": "0", "HOTEND": "220", "FLOW_CALIBRATION": "1", "PURGE": "1",
            "MATERIAL0": "PLA", "MATERIAL1": "PETG",
            "MATERIAL2": "ABS", "MATERIAL3": "UNKNOWN",
        })
        self.assertEqual(
            [line for line in out if line.startswith("_SET_MPC_MATERIAL")],
            ['_SET_MPC_MATERIAL TOOL=0 MATERIAL="PLA"',
             '_SET_MPC_MATERIAL TOOL=1 MATERIAL="PETG"',
             '_SET_MPC_MATERIAL TOOL=2 MATERIAL="ABS"',
             '_SET_MPC_MATERIAL TOOL=3 MATERIAL="UNKNOWN"'])
        self.assertEqual(
            [line for line in out if line.startswith("SET_HEATER_TEMPERATURE")],
            ["SET_HEATER_TEMPERATURE HEATER=extruder TARGET=100.0",
             "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=220.0",
             # Docked hot after the purge, cooling to the preheat
             "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=100.0",
             "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=100.0",
             "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=220.0"])
        self.assertEqual(
            [line for line in out if line.startswith("AFC_SELECT_TOOL")],
            ["AFC_SELECT_TOOL TOOL=extruder", "AFC_SELECT_TOOL TOOL=extruder"])
        self.assertEqual(
            [line for line in out if line.startswith("C5_AUTO_NOZZLE_Z")],
            ["C5_AUTO_NOZZLE_Z T=0 HOTEND=220.0 BED=0.0 FIRST_LAYER_HEIGHT=0.2",
             "C5_AUTO_NOZZLE_Z T=0 HOTEND=220.0 BED=0.0 FIRST_LAYER_HEIGHT=0.2"])
        # Flow calibration is disabled; only the purge runs
        self.assertEqual(out.count("C5_FLOW_CALIBRATION"), 0)
        self.assertEqual(out.count("C5_TOOL_PURGE"), 1)

    def test_shared_material_only_updates_selected_tools(self):
        self.assertEqual(
            self.start({"TOOL": "1", "TOOLS": "1,3", "HOTEND": "220",
                        "MATERIAL": "PLA"}),
            ['_SET_MPC_MATERIAL TOOL=1 MATERIAL="PLA"',
             '_SET_MPC_MATERIAL TOOL=3 MATERIAL="PLA"'])

    def test_unselected_per_tool_material_overrides_shared_without_heating(self):
        out = self.commands({"TOOL": "0", "HOTEND": "220",
                             "MATERIAL": "PLA", "MATERIAL2": "PETG"})
        self.assertEqual(
            [line for line in out if line.startswith("_SET_MPC_MATERIAL")],
            ['_SET_MPC_MATERIAL TOOL=0 MATERIAL="PLA"',
             '_SET_MPC_MATERIAL TOOL=2 MATERIAL="PETG"'])
        self.assertEqual(
            [line for line in out if line.startswith("SET_HEATER_TEMPERATURE")],
            ["SET_HEATER_TEMPERATURE HEATER=extruder TARGET=100.0",
             "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=100.0",
             "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=220.0"])

    def test_empty_per_tool_material_suppresses_shared_fallback(self):
        self.assertEqual(
            self.start({"TOOL": "0", "HOTEND": "220",
                        "MATERIAL": "PLA", "MATERIAL0": " ", "MATERIAL2": ""}),
            [])

    def test_no_material_no_call(self):
        self.assertEqual(self.start({"TOOL": "0", "HOTEND": "220"}), [])


class PrintStartChamberTests(unittest.TestCase):

    def commands(self, params, pro=True):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
            "configfile": {"settings": {}},
        }
        if pro:
            printer["heater_generic chamber_heater"] = {}
            printer["configfile"]["settings"]["heater_generic chamber_heater"] = {
                "max_temp": 65.}
        for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
            printer["filament_switch_sensor %s_tool_start" % heater] = {
                "filament_detected": True}
        return render_print_start(printer, params)

    def test_print_z_plan_runs_before_any_tool_is_selected(self):
        out = self.commands({"TOOL": "1", "BED": "100", "HOTEND": "240",
                             "FIRST_LAYER_HEIGHT": "0.1"})
        plan = [i for i, line in enumerate(out) if "C5_PRINT_Z_PLAN" in line]
        select = [i for i, line in enumerate(out) if "AFC_SELECT_TOOL" in line]
        self.assertEqual(len(plan), 1)
        self.assertLess(plan[0], select[0])
        self.assertIn("HOTEND1=240.0", out[plan[0]])
        self.assertIn("BED=100.0", out[plan[0]])
        self.assertIn("FIRST_LAYER_HEIGHT=0.1", out[plan[0]])

    def chamber(self, out):
        return [line for line in out if "chamber_heater" in line]

    def test_pro_heats_chamber_with_the_bed_without_waiting(self):
        out = self.commands({"TOOL": "0", "HOTEND": "260", "BED": "100",
                             "CHAMBER": "60"})
        self.assertEqual(self.chamber(out),
                         ["SET_HEATER_TEMPERATURE HEATER=chamber_heater TARGET=60.0"])
        bed = out.index("M140 S100.0")
        chamber = out.index("SET_HEATER_TEMPERATURE HEATER=chamber_heater TARGET=60.0")
        self.assertLess(bed, chamber)
        self.assertLess(chamber, out.index("TEMPERATURE_WAIT SENSOR=heater_bed MINIMUM=100.0"))

    def test_chamber_target_is_capped_at_max_temp(self):
        out = self.commands({"TOOL": "0", "HOTEND": "260", "CHAMBER": "80"})
        self.assertEqual(self.chamber(out),
                         ["SET_HEATER_TEMPERATURE HEATER=chamber_heater TARGET=65.0"])

    def test_no_chamber_heater_or_no_target_leaves_it_alone(self):
        self.assertEqual(self.chamber(self.commands(
            {"TOOL": "0", "HOTEND": "260", "CHAMBER": "60"}, pro=False)), [])
        self.assertEqual(self.chamber(self.commands(
            {"TOOL": "0", "HOTEND": "220"})), [])


class PrintStartPurgeLineTests(unittest.TestCase):

    def lines(self, purge, purge_line, params=None):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": purge},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
        }
        if purge_line is not None:
            printer["output_pin purge_line"] = {"value": purge_line}
        for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
            printer["filament_switch_sensor %s_tool_start" % heater] = {
                "filament_detected": True}
        start = {"TOOL": "0", "HOTEND": "220"}
        start.update(params or {})
        return render_print_start(printer, start).count("LINE_PURGE")

    def test_waits_over_the_purge_line_if_there_is_one(self):
        printer = PrintStartUsedToolsTests().printer()
        printer["output_pin purge"] = printer["output_pin flow_calibration"] = {"value": 0.}
        printer["gcode"] = {"commands": {"FIRST_LAYER_AREA": {}}}
        for parks, line, park in ((True, "1", "LINE_PURGE PARK=1"), (True, "0", "SMART_PARK"),
                                  (False, "1", "SMART_PARK")):  # an edited, older LINE_PURGE would draw
            with self.subTest(parks=parks, line=line):
                printer["gcode_macro LINE_PURGE"] = {"parks": True} if parks else {}
                out = render_print_start(printer, {"TOOL": "0", "HOTEND": "220", "PURGE_LINE": line})
                heat = out.index("TEMPERATURE_WAIT SENSOR=extruder MINIMUM=218.0")
                self.assertLess(out.index("FIRST_LAYER_AREA"), out.index(park))
                self.assertLess(out.index(park), heat)
                self.assertEqual("LINE_PURGE" in out[heat:], line == "1")

    def test_purge_line_has_its_own_switch(self):
        self.assertEqual(self.lines(purge=0., purge_line=1.), 1)
        self.assertEqual(self.lines(purge=1., purge_line=0.), 0)

    def test_param_overrides_switch(self):
        self.assertEqual(self.lines(0., 1., {"PURGE_LINE": "0"}), 0)
        self.assertEqual(self.lines(0., 0., {"PURGE_LINE": "1"}), 1)

    def test_without_the_switch_follows_purge(self):
        self.assertEqual(self.lines(purge=1., purge_line=None), 1)
        self.assertEqual(self.lines(purge=0., purge_line=None), 0)

    def tool_lines(self, purge_line, purge_line_all, params=None):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "output_pin purge_line": {"value": purge_line},
            "output_pin purge_line_all_tools": {"value": purge_line_all},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
            "gcode_macro _KAMP_Settings": {"purge_margin": 10.,
                                           "purge_tool_spacing": 8.},
            "exclude_object": {"objects": [
                {"polygon": [[100., 100.], [150., 150.]]}]},
            "toolhead": {"axis_minimum": {"x": 0., "y": 0.},
                         "axis_maximum": {"x": 300., "y": 300.}},
        }
        for index in range(4):
            printer["filament_switch_sensor extruder%d_tool_start" % index] = {
                "filament_detected": True}
        start = {"TOOL": "0", "HOTEND": "220", "PURGE": "0",
                 "USED_TOOLS": "0,3"}
        start.update(params or {})
        active, calls = None, []
        for line in steps(render_print_start(printer, start)):
            if line.startswith("AFC_SELECT_TOOL TOOL="):
                active = line.split("=", 1)[1]
            elif line.startswith("LINE_PURGE"):
                calls.append((active, line))
        return calls

    def test_every_tool_switch_works_without_purge_line(self):
        self.assertEqual(self.tool_lines(0., 1.), [
            ("extruder3", "LINE_PURGE MARGIN=18.0"),
            ("extruder", "LINE_PURGE"),
        ])

    def test_both_purge_line_switches_draw_each_tool_once(self):
        # Three used tools, including the print tool and a duplicate in TOOLS.
        calls = self.tool_lines(1., 1., {"TOOLS": "0,3", "USED_TOOLS": "0,3,1"})
        self.assertEqual(calls, [
            ("extruder3", "LINE_PURGE MARGIN=26.0"),
            ("extruder1", "LINE_PURGE MARGIN=18.0"),
            ("extruder", "LINE_PURGE"),
        ])

    def test_purge_line_alone_draws_only_the_print_tool_once(self):
        self.assertEqual(self.tool_lines(1., 0.), [("extruder", "LINE_PURGE")])

    def test_all_tools_param_overrides_switches(self):
        self.assertEqual(self.tool_lines(1., 0., {"PURGE_LINE": "0",
                                                  "PURGE_LINE_ALL_TOOLS": "1"}), [
            ("extruder3", "LINE_PURGE MARGIN=18.0"),
            ("extruder", "LINE_PURGE"),
        ])
        self.assertEqual(self.tool_lines(1., 1., {"PURGE_LINE_ALL_TOOLS": "0"}),
                         [("extruder", "LINE_PURGE")])
        self.assertEqual(self.tool_lines(0., 0., {"PURGE_LINE_ALL_TOOLS": "0"}), [])


class PrintStartBedSoakTests(unittest.TestCase):

    def test_heated_bed_soaks_before_any_mesh_path(self):
        for level, profiles, mesh_command in (
            (1, {}, "BED_MESH_CALIBRATE ADAPTIVE=1"),
            (0, {"default": {}}, "BED_MESH_PROFILE LOAD=default"),
            (0, {}, None),
        ):
            with self.subTest(level=level, profiles=profiles):
                out = self.commands(bed=60, level=level, profiles=profiles)
                soak = out.index("C5_BED_SOAK")
                self.assertEqual(out.count("C5_BED_SOAK"), 1)
                self.assertLess(out.index(
                    "TEMPERATURE_WAIT SENSOR=heater_bed MINIMUM=60.0"), soak)
                self.assertLess(soak, out.index(mesh_command or "SMART_PARK"))

    def test_unheated_bed_skips_soak(self):
        out = self.commands(bed=0, level=1, profiles={})
        self.assertNotIn("C5_BED_SOAK", out)
        self.assertIn("BED_MESH_CALIBRATE ADAPTIVE=1", out)

    def commands(self, bed, level, profiles):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": level},
            "bed_mesh": {"profiles": profiles},
            "creator5_toolchanger": {"build_plate_detected": True},
            "filament_switch_sensor extruder1_tool_start": {
                "filament_detected": True},
        }
        return render_print_start(printer, {
            "TOOL": "1", "HOTEND": "220", "BED": str(bed)})


class PrintStartPreheatTests(unittest.TestCase):

    def test_preheats_before_homing_and_waits_before_meshing(self):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 1.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
        }
        for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
            printer["filament_switch_sensor %s_tool_start" % heater] = {
                "filament_detected": True}
        out = render_print_start(printer, {
            "TOOL": "1", "TOOLS": "1,3", "HOTEND": "220", "HOTEND3": "90"})
        home = out.index("C5_HOME_FOR_PRINT")
        mesh = out.index("BED_MESH_CALIBRATE ADAPTIVE=1")
        self.assertEqual(out[home - 2:home], [
            "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=100.0",
            "SET_HEATER_TEMPERATURE HEATER=extruder3 TARGET=90.0"])
        waits = [line for line in out[home:mesh]
                 if line.startswith("TEMPERATURE_WAIT SENSOR=extruder")]
        self.assertEqual(waits, [
            "TEMPERATURE_WAIT SENSOR=extruder1 MINIMUM=98.0",
            "TEMPERATURE_WAIT SENSOR=extruder3 MINIMUM=88.0"])

    def test_other_tools_wait_at_idle_temperature_or_100(self):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
        }
        for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
            printer["filament_switch_sensor %s_tool_start" % heater] = {
                "filament_detected": True}
        # T0 from TOOLS, T2 and T3 only from the slicer's used tools; the
        # first tool (T1) is not set to idle.
        out = steps(render_print_start(printer, {
            "TOOL": "1", "TOOLS": "0,1", "HOTEND": "220",
            "USED_TOOLS": "1,3,2", "IDLE0": "150", "IDLE1": "160", "IDLE3": "170"}))
        park = out.index("SMART_PARK")
        # at most two heat at a time: the next pair waits for the first
        self.assertEqual(out[park + 1:park + 7], [
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=150.0",
            "SET_HEATER_TEMPERATURE HEATER=extruder2 TARGET=100.0",
            "TEMPERATURE_WAIT SENSOR=extruder MINIMUM=148.0",
            "TEMPERATURE_WAIT SENSOR=extruder2 MINIMUM=98.0",
            "SET_HEATER_TEMPERATURE HEATER=extruder3 TARGET=170.0",
            "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=220.0"])

    def test_unused_tools_get_no_idle_or_fallback_temperature(self):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
            "filament_switch_sensor extruder_tool_start": {"filament_detected": True},
            # T1 is used, so print start needs its filament too
            "filament_switch_sensor extruder1_tool_start": {"filament_detected": True},
        }
        out = steps(render_print_start(printer, {"TOOL": "0", "HOTEND": "220",
                                           "USED_TOOLS": "0,1", "IDLE2": "150"}))
        park = out.index("SMART_PARK")
        self.assertEqual(out[park + 1:park + 3], [
            "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=100.0",
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=220.0"])
        self.assertFalse(any("extruder2" in line or "extruder3" in line for line in out))

    def test_single_tool_print_sets_no_idle_temperature(self):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
            "filament_switch_sensor extruder_tool_start": {"filament_detected": True},
        }
        out = steps(render_print_start(printer, {"TOOL": "0", "HOTEND": "220",
                                                 "USED_TOOLS": "0", "IDLE0": "150"}))
        park = out.index("SMART_PARK")
        self.assertEqual(out[park + 1], "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=220.0")


class PrintStartUsedToolsTests(unittest.TestCase):

    def printer(self, loaded=(0, 1, 2, 3)):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 1.},
            "output_pin bed_leveling": {"value": 1.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
        }
        for index in range(4):
            printer["filament_switch_sensor extruder%d_tool_start" % index] = {
                "filament_detected": index in loaded}
        return printer

    def test_every_used_tool_is_purged_in_the_bucket_before_the_mesh(self):
        # What the automatic start sends for a T1 print that also uses T3 and T0
        out = steps(render_print_start(self.printer(), {
            "TOOL": "1", "HOTEND": "220", "HOTEND3": "240", "HOTEND0": "210",
            "USED_TOOLS": "1,3,0"}))
        mesh = out.index("BED_MESH_CALIBRATE ADAPTIVE=1")
        prime = out[:mesh]
        self.assertEqual(
            [line for line in prime if line.startswith("AFC_SELECT_TOOL")],
            ["AFC_SELECT_TOOL TOOL=extruder1", "AFC_SELECT_TOOL TOOL=extruder3",
             "AFC_SELECT_TOOL TOOL=extruder"])
        self.assertEqual(prime.count("C5_TOOL_PURGE"), 3)
        self.assertEqual(prime.count("C5_MOVE_TO_PURGE_BUCKET"), 3)
        self.assertEqual(prime.count("AFC_UNSELECT_TOOL"), 3)
        # Each tool purges at its own temperature
        for heater, temp in (("extruder1", 220.0), ("extruder3", 240.0),
                             ("extruder", 210.0)):
            wait = prime.index("TEMPERATURE_WAIT SENSOR=%s MINIMUM=%s"
                               % (heater, temp - 2))
            self.assertEqual(prime[wait - 1],
                             "SET_HEATER_TEMPERATURE HEATER=%s TARGET=%s" % (heater, temp))
            self.assertEqual(prime[wait + 1], "C5_TOOL_PURGE")
        # The print tool is picked up again for the print
        self.assertEqual(
            [line for line in out[mesh:] if line.startswith("AFC_SELECT_TOOL")],
            ["AFC_SELECT_TOOL TOOL=extruder1"])

    def test_each_tool_docks_hot_straight_after_its_purge(self):
        out = steps(render_print_start(self.printer(), {
            "TOOL": "1", "HOTEND": "220", "HOTEND3": "90", "USED_TOOLS": "1,3"}))
        self.assertNotIn("C5_COOL_FOR_DOCK", out)
        purges = [i for i, line in enumerate(out) if line == "C5_TOOL_PURGE"]
        self.assertEqual(len(purges), 2)
        for i, (heater, target) in zip(purges, (("extruder1", 100.0),
                                                ("extruder3", 90.0))):
            self.assertEqual(out[i + 1:i + 4], [
                "C5_LEAVE_PURGE_BUCKET",
                "SET_HEATER_TEMPERATURE HEATER=%s TARGET=%s" % (heater, target),
                "AFC_UNSELECT_TOOL"])

    def test_extra_tool_purge_line_docks_at_its_idle_temperature(self):
        printer = self.printer()
        printer.update({
            "output_pin purge_line": {"value": 1.},
            "output_pin purge_line_all_tools": {"value": 1.},
            "gcode_macro _KAMP_Settings": {"purge_margin": 10.,
                                           "purge_tool_spacing": 8.},
            "exclude_object": {"objects": [
                {"polygon": [[100., 100.], [150., 150.]]}]},
            "toolhead": {"axis_minimum": {"x": 0., "y": 0.},
                         "axis_maximum": {"x": 300., "y": 300.}},
        })
        for idle, target in (({"IDLE2": "150"}, 150.0), ({}, 100.0)):
            with self.subTest(idle=idle):
                out = steps(render_print_start(printer, dict({
                    "TOOL": "0", "HOTEND": "220", "PURGE": "0",
                    "USED_TOOLS": "0,2"}, **idle)))
                self.assertNotIn("C5_COOL_FOR_DOCK", out)
                line = [i for i, cmd in enumerate(out)
                        if cmd.startswith("LINE_PURGE")][0]
                self.assertEqual(out[line + 1:line + 3], [
                    "SET_HEATER_TEMPERATURE HEATER=extruder2 TARGET=%s" % target,
                    "AFC_UNSELECT_TOOL"])

    def test_used_tool_without_filament_cancels_before_anything_heats(self):
        out = render_print_start(self.printer(loaded=(0,)), {
            "TOOL": "0", "HOTEND": "220", "USED_TOOLS": "0,2"})
        self.assertIn("CANCEL_PRINT", out)
        self.assertNotIn("C5_HOME_FOR_PRINT", out)
        self.assertFalse([line for line in out
                          if line.startswith("SET_HEATER_TEMPERATURE")])

    def test_single_tool_file_purges_once(self):
        out = render_print_start(self.printer(loaded=(2,)), {
            "TOOL": "2", "HOTEND": "220", "USED_TOOLS": "2"})
        self.assertEqual(out.count("C5_TOOL_PURGE"), 1)


class PrintStartFreshFilamentTests(unittest.TestCase):
    """Filament pushed into a tool without a load (AFC's need_purge)."""

    def printer(self, purge=0, flow=0, marked=(), length=80,
                clear_command=True, status=True):
        printer = PrintStartUsedToolsTests().printer()
        printer["output_pin purge"] = {"value": float(purge)}
        printer["output_pin flow_calibration"] = {"value": float(flow)}
        if status:
            printer["creator5_toolchanger"]["need_purge"] = [
                index in marked for index in range(4)]
        printer["gcode_macro C5_LOAD_FILAMENT"] = {"auto_load_filament": length}
        printer["gcode"] = {"commands": (
            {"C5_CLEAR_NEED_PURGE": {}} if clear_command else {})}
        return printer

    def prime(self, printer, used="0,1"):
        out = steps(render_print_start(printer, {
            "TOOL": used[0], "HOTEND": "220", "USED_TOOLS": used}))
        return out[:out.index("BED_MESH_CALIBRATE ADAPTIVE=1")]

    def selects(self, prime):
        return [line for line in prime if line.startswith("AFC_SELECT_TOOL")]

    def test_purge_off_purges_only_the_new_filament_tool(self):
        prime = self.prime(self.printer(marked=(1,)))
        self.assertEqual(self.selects(prime), ["AFC_SELECT_TOOL TOOL=extruder1"])
        self.assertNotIn("C5_TOOL_PURGE", prime)
        purge = prime.index("C5_TOOL_PURGE LENGTH=80.0")
        self.assertEqual(prime[purge - 1],
                         'RESPOND MSG="T1: new filament, purging 80 mm"')
        self.assertEqual(prime[purge + 1:purge + 3],
                         ["C5_CLEAR_NEED_PURGE T=1", "C5_LEAVE_PURGE_BUCKET"])

    def test_purge_off_and_nothing_new_skips_the_bucket(self):
        prime = self.prime(self.printer())
        self.assertEqual(self.selects(prime), [])
        self.assertFalse([line for line in prime if "PURGE" in line])

    def test_purge_on_new_filament_purges_the_load_amount_instead(self):
        prime = self.prime(self.printer(purge=1, marked=(1,)))
        self.assertEqual(self.selects(prime), ["AFC_SELECT_TOOL TOOL=extruder",
                                               "AFC_SELECT_TOOL TOOL=extruder1"])
        purges = [line for line in prime if line.startswith("C5_TOOL_PURGE")]
        self.assertEqual(purges, ["C5_TOOL_PURGE", "C5_TOOL_PURGE LENGTH=80.0"])
        self.assertEqual([line for line in prime if "NEED_PURGE" in line],
                         ["C5_CLEAR_NEED_PURGE T=1"])

    def test_mixed_tools_clear_only_the_marked_ones(self):
        prime = self.prime(self.printer(purge=1, marked=(0, 3)), used="0,1,2,3")
        self.assertEqual(
            [line for line in prime if line.startswith("C5_TOOL_PURGE")],
            ["C5_TOOL_PURGE LENGTH=80.0", "C5_TOOL_PURGE", "C5_TOOL_PURGE",
             "C5_TOOL_PURGE LENGTH=80.0"])
        self.assertEqual([line for line in prime if "NEED_PURGE" in line],
                         ["C5_CLEAR_NEED_PURGE T=0", "C5_CLEAR_NEED_PURGE T=3"])

    def test_a_marked_tool_the_print_does_not_use_is_left_alone(self):
        prime = self.prime(self.printer(marked=(2,)))
        self.assertEqual(self.selects(prime), [])
        self.assertNotIn("C5_CLEAR_NEED_PURGE T=2", prime)

    def test_length_follows_the_load_variable(self):
        prime = self.prime(self.printer(marked=(0,), length=120))
        self.assertIn('RESPOND MSG="T0: new filament, purging 120 mm"', prime)
        self.assertIn("C5_TOOL_PURGE LENGTH=120.0", prime)

    def test_flow_pin_ignored_but_fresh_filament_still_purges(self):
        # Flow calibration is disabled: the saved switch (even on) doesn't
        # schedule C5_FLOW_CALIBRATION, but new filament still purges.
        prime = self.prime(self.printer(flow=1, marked=(1,)))
        self.assertEqual(prime.count("C5_FLOW_CALIBRATION"), 0)
        self.assertEqual(
            [line for line in prime if line.startswith("C5_TOOL_PURGE")],
            ["C5_TOOL_PURGE LENGTH=80.0"])

    def test_older_kalico_keeps_todays_behaviour(self):
        # No need_purge in the status: nothing counts as new
        for purge in (0, 1):
            with self.subTest(purge=purge):
                prime = self.prime(self.printer(purge=purge, status=False))
                self.assertEqual(prime.count("C5_TOOL_PURGE"), 2 * purge)
                self.assertFalse([line for line in prime
                                  if "NEED_PURGE" in line or "LENGTH=" in line])

    def test_without_the_clear_command_it_still_purges(self):
        prime = self.prime(self.printer(marked=(1,), clear_command=False))
        self.assertIn("C5_TOOL_PURGE LENGTH=80.0", prime)
        self.assertNotIn("C5_CLEAR_NEED_PURGE T=1", prime)


class PrintStartPlateCheckTests(unittest.TestCase):

    def start(self, params):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
            "filament_switch_sensor extruder_tool_start": {
                "filament_detected": True},
        }
        return render_print_start(
            printer, dict({"TOOL": "0", "HOTEND": "220"}, **params))

    def test_checks_plate_right_after_homing(self):
        out = self.start({})
        home = out.index("C5_HOME_FOR_PRINT")
        self.assertTrue(out[home + 1].startswith("C5_CHECK_BUILD_PLATE "))
        self.assertLess(out.index("M140 S0.0"), home)

    def test_bed_heats_before_homing(self):
        out = self.start({"BED": "60"})
        self.assertEqual(out.count("M140 S60.0"), 1)
        self.assertLess(out.index("M140 S60.0"), out.index("C5_HOME_FOR_PRINT"))

    def test_no_bed_heating_without_filament(self):
        printer = {
            "output_pin flow_calibration": {"value": 0.},
            "output_pin purge": {"value": 0.},
            "output_pin bed_leveling": {"value": 0.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
            "filament_switch_sensor extruder_tool_start": {
                "filament_detected": False},
        }
        out = render_print_start(printer, {"TOOL": "0", "HOTEND": "220", "BED": "60"})
        self.assertIn("CANCEL_PRINT", out)
        self.assertFalse(any(line.startswith("M140") for line in out))

    def test_can_be_skipped(self):
        self.assertFalse(any(
            line.startswith("C5_CHECK_BUILD_PLATE")
            for line in self.start({"BUILDPLATE_CHECK": "0"})))

    def test_rejects_bad_value(self):
        with self.assertRaisesRegex(RaisedError, "BUILDPLATE_CHECK"):
            self.start({"BUILDPLATE_CHECK": "2"})



class PrintStartCancelCheckTests(unittest.TestCase):
    def printer(self, **extra):
        p = {
            "output_pin flow_calibration": {"value": 1.},
            "output_pin purge": {"value": 1.},
            "output_pin bed_leveling": {"value": 1.},
            "bed_mesh": {"profiles": {}},
            "creator5_toolchanger": {"build_plate_detected": True},
        }
        for heater in ("extruder", "extruder1", "extruder2", "extruder3"):
            p["filament_switch_sensor %s_tool_start" % heater] = {
                "filament_detected": True}
        p.update(extra)
        return p

    def check(self, cancel):
        body = section(START_CONFIG, "gcode_macro _OC_START_CHECK")
        gcode = textwrap.dedent(body.split("gcode:\n", 1)[1])
        template = jinja2.Environment("{%", "%}", "{", "}").from_string(gcode)

        def fail(message):
            raise RaisedError(message)
        out = template.render(cancel=cancel, action_raise_error=fail)
        return [line.strip() for line in out.splitlines() if line.strip()]

    def test_stops_only_when_a_cancel_is_waiting(self):
        self.assertEqual(variables(section(
            START_CONFIG, "gcode_macro _OC_START_CHECK")), {"cancel": 0})
        self.assertEqual(self.check(0), [])
        with self.assertRaisesRegex(RaisedError, "cancelled during print start"):
            self.check(1)

    def test_interrupt_sets_the_flag_and_stops_heat_waits(self):
        # The name must contain INTERRUPT: Kalico runs such a script at once,
        # without waiting for print start to finish
        self.assertIn("INTERRUPT", "_OC_START_CANCEL_INTERRUPT")
        self.assertEqual(render(START_CONFIG, "gcode_macro _OC_START_CANCEL_INTERRUPT", {}, {}), [
            "SET_GCODE_VARIABLE MACRO=_OC_START_CHECK VARIABLE=cancel VALUE=1",
            "HEATER_INTERRUPT"])

    def test_print_start_clears_an_old_cancel_first(self):
        out = render(START_CONFIG, "gcode_macro C5_PRINT_START", {}, {"TOOL": "0", "HOTEND": "220"})
        self.assertEqual(out[0], "SET_GCODE_VARIABLE MACRO=_OC_START_CHECK VARIABLE=cancel VALUE=0")

    def test_checks_after_homing_bed_each_purge_mesh_and_final_heat(self):
        out = render_print_start(self.printer(), {
            "TOOL": "0", "TOOLS": "0,1", "HOTEND": "220", "BED": "60"})
        checks = [i for i, line in enumerate(out) if line == "_OC_START_CHECK"]
        def after(command, nth=0):
            idx = [i for i, line in enumerate(out) if line.startswith(command)][nth]
            return out[idx + 1] == "_OC_START_CHECK"
        # before the second half (after homing and the plate check)
        self.assertLess(checks[0], out.index("STEPPER_RESONANCE_DAMP_ENABLE"))
        self.assertGreater(checks[0], out.index("C5_HOME_FOR_PRINT"))
        self.assertTrue(after("TEMPERATURE_WAIT SENSOR=heater_bed"))
        # after each tool's purge, before the next tool or the mesh
        self.assertTrue(after("AFC_UNSELECT_TOOL", 0))
        self.assertTrue(after("AFC_UNSELECT_TOOL", 1))
        self.assertEqual(out[out.index("BED_MESH_CLEAR") - 1], "_OC_START_CHECK")
        self.assertTrue(after("BED_MESH_CALIBRATE"))
        # around the final heat-up
        final = [i for i, line in enumerate(out)
                 if line == "TEMPERATURE_WAIT SENSOR=extruder MINIMUM=218.0"][-1]
        self.assertEqual(out[final - 2], "_OC_START_CHECK")
        self.assertEqual(out[final + 1], "_OC_START_CHECK")


if __name__ == "__main__":
    unittest.main()
