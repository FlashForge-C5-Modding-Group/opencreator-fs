import asyncio
import importlib.util
import json
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data" / "opencreator"
STOCK = """{
   "printTotalFilament" : %d,
   "printTotalMinutes_xy_axis" : 4707,
   "printTotalTime" : %d
}
/* Printer total (time and filament) Config */

"""


def component():
    history = types.ModuleType("mk.components.history")
    history.HIST_TABLE, history.TOTALS_TABLE = "job_history", "job_totals"
    history._create_totals_list = lambda totals, aux: sorted(totals.items())
    with mock.patch.dict(sys.modules, {"mk": types.ModuleType("mk"), "mk.components": types.ModuleType("mk.components"),
                                       "mk.components.history": history}):
        spec = importlib.util.spec_from_file_location(
            "mk.components.opencreator_history", ROOT / "moonraker" / "opencreator_history.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class Table:
    """The history's tables: how many jobs were added by hand, and what was saved."""
    def __init__(self, by_hand=0):
        self.by_hand, self.saved = by_hand, None

    async def execute(self, sql, params=()):
        async def fetchone():
            return (self.by_hand,)
        return types.SimpleNamespace(fetchone=fetchone)

    async def executemany(self, sql, rows):
        self.saved = dict(rows)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = pathlib.Path(tmp.name) / "total.json"
        self.module = component()
        self.module.TOTAL_FILE = str(self.file)
        self.stored, self.later = {}, []
        self.totals = {"total_jobs": 3, "total_time": 100., "total_print_time": 50., "total_filament_used": 7., "longest_print": 40.}
        self.table = Table()

        async def in_thread(f):
            return f()

        async def get_item(namespace, key, default):
            return self.stored.get(key, default)

        async def insert_item(namespace, key, value):
            self.stored[key] = json.loads(json.dumps(value))
        loop = types.SimpleNamespace(run_in_thread=in_thread, delay_callback=lambda t, f: self.later.append(t))
        parts = {"database": types.SimpleNamespace(get_item=get_item, insert_item=insert_item),
                 "history": types.SimpleNamespace(job_totals=self.totals, aux_totals=[], history_table=self.table, totals_table=self.table)}
        self.server = types.SimpleNamespace(get_event_loop=lambda: loop, is_running=lambda: True,
                                            lookup_component=lambda name, default=None: parts.get(name, default))

    def start(self, minutes=None, filament=0):
        """Moonraker starts, with this in FlashForge's file."""
        if minutes is not None:
            self.file.write_text(STOCK % (filament, minutes))
        config = types.SimpleNamespace(get_server=lambda: self.server)
        asyncio.run(self.module.load_component(config).take_over())
        return self.totals["total_time"], self.totals["total_print_time"], self.totals["total_filament_used"]

    def test_added_once(self):
        after = (100. + 4707 * 60, 50. + 4707 * 60, 7. + 741640)
        self.assertEqual(self.start(4707, 741640), after)
        self.assertEqual(self.table.saved["total_print_time"], after[1])
        self.assertEqual((self.totals["total_jobs"], self.totals["longest_print"]), (3, 40.))
        self.assertEqual(self.start(), after)

    def test_only_what_stock_printed_since(self):
        self.start(600, 1000)
        self.assertEqual(self.start(660, 1500), (100. + 660 * 60, 50. + 660 * 60, 7. + 1500))
        self.assertEqual(self.start(10, 20)[0], 100. + 670 * 60)        # counted from 0 again

    def test_reset_totals_stay_reset(self):
        self.start(600, 1000)
        self.totals.update(total_time=0., total_print_time=0., total_filament_used=0.)
        self.assertEqual(self.start(), (0., 0., 0.))

    def test_hours_added_by_hand_are_not_added_again(self):
        self.table.by_hand = 1
        self.assertEqual(self.start(4707, 741640), (100., 50., 7.))
        self.assertEqual(self.start(4767, 741640)[0], 100. + 3600)

    def test_asks_the_printer_and_tries_again(self):
        with mock.patch.object(self.module.urllib.request, "urlopen", side_effect=OSError("refused")):
            self.assertEqual(self.start(), (100., 50., 7.))
        self.assertEqual((self.later, self.stored), ([self.module.AGAIN], {}))
        for answer, time in (({"host": "printer"}, 100.), ({"stock_totals": None}, 100.), ({"stock_totals": [60, 5]}, 3700.)):
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = json.dumps(answer)
            with mock.patch.object(self.module.urllib.request, "urlopen", return_value=reply):
                self.assertEqual(self.start()[0], time)

    def test_a_broken_file_changes_nothing(self):
        self.file.write_text("{")
        self.assertEqual(self.start(), (100., 50., 7.))
        self.assertEqual(self.stored, {})


if __name__ == "__main__":
    unittest.main()
