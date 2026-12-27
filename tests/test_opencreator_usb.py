import asyncio
import importlib.util
import os
import pathlib
import tempfile
import time
import types
import unittest
from unittest import mock

PATH = (pathlib.Path(__file__).resolve().parents[1] / "fs" / "usr" / "data"
        / "opencreator" / "moonraker" / "opencreator_usb.py")
spec = importlib.util.spec_from_file_location("opencreator_usb", PATH)
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)

GCODE = b"G1 X1\n" * 50


class ServerError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


class DriveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)

    def disk(self, name, size, **parts):
        for path, blocks in [(name, size)] + [(f"{name}/{p}", b) for p, b in parts.items()]:
            (self.root / path).mkdir()
            (self.root / path / "size").write_text(f"{blocks}\n")

    def find(self):
        with mock.patch.object(usb, "SYS_BLOCK", str(self.root)), \
                mock.patch.object(usb, "DEV", "/dev"):
            found = usb.find_drive()
        return found and (found[0], [os.path.basename(p) for p in found[1]])

    def test_the_large_partition_comes_first(self):
        self.disk("mmcblk0", 15000000, mmcblk0p1=8000)
        self.disk("sda", 60000000, sda1=400000, sda2=59000000)
        self.assertEqual(self.find(), ("sda", ["sda2", "sda1"]))

    def test_a_drive_without_partitions(self):
        self.disk("sda", 60000000)
        self.assertEqual(self.find(), ("sda", ["sda"]))

    def test_an_empty_card_reader_is_no_drive(self):
        self.disk("sda", 0)
        self.assertIsNone(self.find())
        self.disk("sdb", 1000, sdb1=900)
        self.assertEqual(self.find(), ("sdb", ["sdb1"]))

    def test_filesystems(self):
        for kind, at, magic in (
                ("exfat", 3, b"EXFAT   "), ("ntfs", 3, b"NTFS    "),
                ("vfat", 54, b"FAT16   "), ("vfat", 82, b"FAT32   "),
                ("ext4", 1080, b"\x53\xef"), (None, 0, b"")):
            head = bytearray(4096)
            head[at:at + len(magic)] = magic
            path = self.root / "device"
            path.write_bytes(head)
            self.assertEqual(usb.filesystem(str(path)), kind)


class PrintTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.gcodes = pathlib.Path(tmp.name)
        (self.gcodes / "usb" / "parts").mkdir(parents=True)
        self.file = self.gcodes / "usb" / "parts" / "a.gcode"
        self.file.write_bytes(GCODE)
        self.state = "standby"
        self.free = 10 ** 9
        self.printed = mock.AsyncMock(return_value="ok")

        async def in_thread(func, *args):
            return func(*args)

        done = mock.Mock()
        done.wait = mock.AsyncMock()
        self.metadata = mock.Mock()
        self.metadata.parse_metadata.return_value = done
        self.metadata.remove_file_metadata.return_value = None
        fm = mock.Mock(gcode_metadata=self.metadata)
        fm.get_directory.return_value = str(self.gcodes)
        job_state = mock.Mock()
        job_state.get_last_stats.side_effect = lambda: {"state": self.state}
        self.apis = types.SimpleNamespace(start_print=self.printed)
        server = mock.Mock(error=ServerError)
        server.get_event_loop.return_value = mock.Mock(run_in_thread=in_thread)
        server.lookup_component.side_effect = {
            "file_manager": fm, "job_state": job_state}.__getitem__
        server.load_component.return_value = self.apis
        config = mock.Mock()
        config.get_server.return_value = server
        config.getboolean.return_value = True
        self.component = usb.load_component(config)
        self.component.mounted = True
        # making links takes special rights on Windows
        patches = [
            mock.patch.object(usb.os.path, "islink", lambda p: p == self.component._link()),
            mock.patch.object(usb.shutil, "disk_usage",
                              lambda p: types.SimpleNamespace(free=self.free))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, name, **kwargs):
        return asyncio.run(self.apis.start_print(name, **kwargs))

    def copies(self):
        return sorted(p.name for p in (self.gcodes / "from_usb").iterdir())

    def test_a_file_on_the_drive_is_copied_and_the_copy_printed(self):
        for name in ("usb/parts/a.gcode", "/usb/parts/a.gcode"):
            self.start(name, user="me")
            self.printed.assert_awaited_with("from_usb/a.gcode", user="me")
        self.assertEqual((self.gcodes / "from_usb" / "a.gcode").read_bytes(), GCODE)
        self.assertEqual(self.copies(), ["a.gcode"])

    def test_the_printers_own_files_are_left_alone(self):
        for name in ("a.gcode", "usbstuff/a.gcode", "from_usb/a.gcode"):
            self.start(name)
            self.printed.assert_awaited_with(name)
        self.assertFalse((self.gcodes / "from_usb").exists())

    def test_nothing_is_copied_over_a_running_print(self):
        self.start("usb/parts/a.gcode")
        self.file.write_bytes(b"other")
        for self.state in ("printing", "paused"):
            self.start("usb/parts/a.gcode")
            self.printed.assert_awaited_with("usb/parts/a.gcode")
        self.assertEqual((self.gcodes / "from_usb" / "a.gcode").read_bytes(), GCODE)

    def test_a_drive_pulled_out_while_copying(self):
        self.start("usb/parts/a.gcode")
        self.printed.reset_mock()
        with mock.patch.object(usb.shutil, "copyfileobj", side_effect=OSError(5, "I/O error")):
            with self.assertRaises(ServerError):
                self.start("usb/parts/a.gcode")
        self.printed.assert_not_awaited()
        # the copy of before is still whole, and nothing half-done is left
        self.assertEqual(self.copies(), ["a.gcode"])
        self.assertEqual((self.gcodes / "from_usb" / "a.gcode").read_bytes(), GCODE)

    def test_a_file_that_is_gone(self):
        with self.assertRaises(ServerError):
            self.start("usb/parts/b.gcode")
        self.printed.assert_not_awaited()

    def test_only_this_print_and_the_one_before_are_kept(self):
        for name in ("a", "b", "c", "c"):
            (self.gcodes / "usb" / f"{name}.gcode").write_bytes(GCODE)
            self.start(f"usb/{name}.gcode")
            time.sleep(.05)  # apart in the files' times
        self.assertEqual(self.copies(), ["b.gcode", "c.gcode"])
        self.metadata.remove_file_metadata.assert_any_call("from_usb/a.gcode")

    def test_no_room(self):
        self.start("usb/parts/a.gcode")
        self.printed.reset_mock()
        (self.gcodes / "usb" / "b.gcode").write_bytes(GCODE)
        self.free = usb.KEEP_FREE
        with self.assertRaises(ServerError):
            self.start("usb/b.gcode")
        self.printed.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
