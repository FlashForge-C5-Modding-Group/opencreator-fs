# USB drives: mounts one that is plugged in and shows it as the "usb" folder
# next to the printer's own G-code files. A print from it is copied to the
# printer first, so the drive can be pulled out while it prints.
# See config-docs/CREATOR5_USB_DRIVE.md.
#
# This file is free software; you can redistribute it and/or modify it under
# the terms of the GNU GPLv3 license.
from __future__ import annotations
import asyncio
import logging
import os
import pathlib
import posixpath
import shutil

from typing import (
    TYPE_CHECKING,
    Any,
    List,
    Optional,
    Tuple,
)
if TYPE_CHECKING:
    from ..confighelper import ConfigHelper
    from .file_manager.file_manager import FileManager

SYS_BLOCK = "/sys/block"
DEV = "/dev"
PROC_MOUNTS = "/proc/mounts"
MOUNT_POINT = "/tmp/opencreator-usb"
# in the G-code folder: the drive, and the copies of what was printed from it
LINK_NAME = "usb"
COPIES_NAME = "from_usb"
COPIES_KEPT = 2  # this print and the one before it
KEEP_FREE = 200 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024
POLL_SECONDS = 2.
MOUNT_TIMEOUT = 20.
MOUNT_ATTEMPTS = 3
# previews made ahead when a drive is plugged in, newest files first
SCAN_FILES = 30
GCODE_EXTS = (".gcode", ".g", ".gco", ".nc")

# What a file is written with has to be on the drive soon after: nobody ejects
# it first. vfat has "flush" for that, the others only "sync".
SAFE = "nosuid,nodev,noexec,noatime"
OPTIONS = {
    "vfat": ["rw,flush,iocharset=utf8", "rw,flush", "ro"],
    "exfat": ["rw,sync,iocharset=utf8", "rw,sync", "ro"],
    # the kernel's ntfs driver only reads
    "ntfs": ["ro,nls=utf8", "ro"],
    "ext4": ["rw,sync", "ro"],
}


def filesystem(device: str) -> Optional[str]:
    with open(device, "rb") as f:
        head = f.read(2048)
    if head[3:11] == b"EXFAT   ":
        return "exfat"
    if head[3:11] == b"NTFS    ":
        return "ntfs"
    if head[54:57] == b"FAT" or head[82:87] == b"FAT32":
        return "vfat"
    if head[1080:1082] == b"\x53\xef":
        return "ext4"  # mounts ext2 and ext3 as well
    return None


def _blocks(path: str) -> int:
    try:
        with open(os.path.join(path, "size")) as f:
            return int(f.read())
    except (OSError, ValueError):
        return 0


def find_drive() -> Optional[Tuple[str, List[str]]]:
    """The first USB drive, and its partitions from large to small."""
    try:
        disks = sorted(d for d in os.listdir(SYS_BLOCK) if d.startswith("sd"))
    except OSError:
        return None
    for disk in disks:
        base = os.path.join(SYS_BLOCK, disk)
        if not _blocks(base):
            continue  # a card reader without a card
        try:
            parts = [p for p in os.listdir(base) if p.startswith(disk)]
        except OSError:
            continue
        parts.sort(key=lambda p: (-_blocks(os.path.join(base, p)), p))
        return disk, [os.path.join(DEV, p) for p in parts or [disk]]
    return None


def is_mounted() -> bool:
    with open(PROC_MOUNTS) as f:
        return any(line.split(" ")[1] == MOUNT_POINT for line in f)


class OpenCreatorUsb:
    def __init__(self, config: ConfigHelper) -> None:
        self.server = config.get_server()
        self.event_loop = self.server.get_event_loop()
        self.fm: FileManager = self.server.lookup_component("file_manager")
        self.drive: Optional[str] = None
        self.attempts = 0
        self.mounted = False
        self.scan_task: Optional[asyncio.Task] = None
        self.copy_lock = asyncio.Lock()
        apis = self.server.load_component(config, "klippy_apis")
        self.start_print = apis.start_print
        self.timer = self.event_loop.register_timer(self._poll)
        self.enabled = config.getboolean("enabled", True)
        if self.enabled:
            setattr(apis, "start_print", self._start_print)

    async def component_init(self) -> None:
        # left by a Moonraker that was killed
        await self._unmount()
        if self.enabled:
            self.timer.start()

    def _gcodes(self) -> str:
        return self.fm.get_directory("gcodes")

    def _link(self) -> str:
        return os.path.join(self._gcodes(), LINK_NAME)

    def _tell(self, message: str) -> None:
        logging.info(f"USB drive: {message}")
        self.server.send_event("server:gcode_response", f"// USB drive: {message}")

    # Plugging in and pulling out

    async def _poll(self, eventtime: float) -> float:
        try:
            await self._check_drive()
        except Exception:
            logging.exception("USB drive: check failed")
        return self.event_loop.get_loop_time() + POLL_SECONDS

    async def _check_drive(self) -> None:
        found = find_drive()
        name = found[0] if found is not None else None
        if name != self.drive:
            if self.mounted:
                await self._remove()
            self.drive = name
            self.attempts = 0
        if found is None or self.mounted or self.attempts >= MOUNT_ATTEMPTS:
            return
        self.attempts += 1
        for device in found[1]:
            if await self._mount(device):
                self._add()
                return
        if self.attempts == MOUNT_ATTEMPTS:
            self._tell("can't be read. It has to be FAT32, exFAT, NTFS or ext4.")

    async def _run(self, *command: str) -> Tuple[bool, str]:
        proc = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), MOUNT_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            return False, "timed out"
        return proc.returncode == 0, out.decode(errors="replace").strip()

    async def _mount(self, device: str) -> bool:
        try:
            kind = await self.event_loop.run_in_thread(filesystem, device)
        except OSError as e:
            logging.info(f"USB drive: {device}: {e}")
            return False
        if kind is None:
            return False
        os.makedirs(MOUNT_POINT, exist_ok=True)
        for options in OPTIONS[kind]:
            ok, out = await self._run(
                "mount", "-t", kind, "-o", f"{options},{SAFE}", device, MOUNT_POINT)
            if ok:
                logging.info(f"USB drive: {device} mounted, {kind} {options}")
                return True
            logging.info(f"USB drive: {device}, {kind} {options}: {out}")
        return False

    async def _unmount(self) -> None:
        link = self._link()
        if os.path.islink(link) and os.readlink(link) == MOUNT_POINT:
            os.remove(link)
        if is_mounted():
            # -l: also with a file on it still open
            ok, out = await self._run("umount", "-l", MOUNT_POINT)
            if not ok:
                logging.info(f"USB drive: umount: {out}")

    def _add(self) -> None:
        self.mounted = True
        link = self._link()
        if os.path.lexists(link):
            self._tell(f"not shown, there already is something called '{LINK_NAME}' "
                       "with the G-code files. Rename it and plug the drive in again.")
            return
        os.symlink(MOUNT_POINT, link)
        self.fm._sched_changed_event("create_dir", "gcodes", link, immediate=True)
        self._tell(f"its files are in the '{LINK_NAME}' folder")
        self.scan_task = self.event_loop.create_task(self._scan())

    async def _remove(self) -> None:
        if self.scan_task is not None:
            self.scan_task.cancel()
            self.scan_task = None
        shown = os.path.islink(self._link())
        self.mounted = False
        await self._unmount()
        if shown:
            self.fm.gcode_metadata.remove_directory_metadata(LINK_NAME)
            self.fm._sched_changed_event(
                "delete_dir", "gcodes", self._link(), immediate=True)
            self._tell("removed")

    async def close(self) -> None:
        self.timer.stop()
        if self.scan_task is not None:
            self.scan_task.cancel()
        if self.mounted:
            await self._unmount()

    # Previews and times, which Moonraker only makes for uploads

    def _printing(self) -> bool:
        stats = self.server.lookup_component("job_state").get_last_stats()
        return stats.get("state") in ("printing", "paused")

    def _newest_files(self) -> List[str]:
        found: List[Tuple[float, str]] = []
        for parent, dirs, files in os.walk(MOUNT_POINT):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in files:
                if name.startswith(".") or not name.lower().endswith(GCODE_EXTS):
                    continue
                path = os.path.join(parent, name)
                try:
                    found.append((os.stat(path).st_mtime,
                                  os.path.relpath(path, MOUNT_POINT)))
                except OSError:
                    continue
        return [name for _, name in sorted(found, reverse=True)[:SCAN_FILES]]

    async def _scan(self) -> None:
        for name in await self.event_loop.run_in_thread(self._newest_files):
            if self._printing():
                return
            try:
                await self._read_metadata(posixpath.join(LINK_NAME, name))
            except OSError:
                return  # pulled out

    async def _read_metadata(self, name: str) -> None:
        path = os.path.join(self._gcodes(), name)
        info = self.fm.get_path_info(path, "gcodes")
        await self.fm.gcode_metadata.parse_metadata(name, info).wait()

    # Printing

    async def _start_print(self, filename: str, *args: Any, **kwargs: Any) -> str:
        name = posixpath.normpath(filename.lstrip("/"))
        if (
            self.mounted and name.startswith(LINK_NAME + "/")
            and os.path.islink(self._link())
        ):
            async with self.copy_lock:
                if not self._printing():  # or Klipper is the one to refuse it
                    filename = await self._copy(name)
        return await self.start_print(filename, *args, **kwargs)

    async def _copy(self, name: str) -> str:
        source = os.path.join(self._gcodes(), name)
        copy_name = posixpath.join(COPIES_NAME, posixpath.basename(name))
        copies = os.path.join(self._gcodes(), COPIES_NAME)
        target = os.path.join(self._gcodes(), copy_name)
        try:
            info = os.stat(source)
        except OSError:
            raise self.server.error(f"{name} is not on the USB drive any more", 404)
        os.makedirs(copies, exist_ok=True)
        fits, removed = await self.event_loop.run_in_thread(
            self._make_room, copies, target, info.st_size)
        for old in removed:
            await self._forget(posixpath.join(COPIES_NAME, old))
            self.fm._sched_changed_event(
                "delete_file", "gcodes", os.path.join(copies, old), immediate=True)
        if not fits:
            raise self.server.error(
                "Not enough free storage on the printer to print "
                f"{posixpath.basename(name)} from the USB drive")
        self._tell(f"copying {posixpath.basename(name)} to the printer")
        try:
            await self.event_loop.run_in_thread(self._copy_file, source, target)
        except OSError as e:
            raise self.server.error(f"Could not copy {name} from the USB drive: {e}")
        # the old preview belongs to the file it replaced
        await self._forget(copy_name)
        await self._read_metadata(copy_name)
        self.fm._sched_changed_event("create_file", "gcodes", target, immediate=True)
        self._tell("copied, it can be pulled out")
        return copy_name

    async def _forget(self, name: str) -> None:
        # with its preview files
        done = self.fm.gcode_metadata.remove_file_metadata(name)
        if done is not None:
            await done

    @staticmethod
    def _make_room(copies: str, target: str, size: int) -> Tuple[bool, List[str]]:
        """Removes the oldest copies until there are few enough and it fits."""
        removed: List[str] = []
        # not the one it replaces: that stays until the new one is complete
        older = [p for p in pathlib.Path(copies).iterdir()
                 if p.is_file() and p.name != os.path.basename(target)]
        older.sort(key=lambda p: p.stat().st_ctime)
        while older and (
            len(older) >= COPIES_KEPT
            or shutil.disk_usage(copies).free < size + KEEP_FREE
        ):
            older[0].unlink()
            removed.append(older.pop(0).name)
        return shutil.disk_usage(copies).free >= size + KEEP_FREE, removed

    @staticmethod
    def _copy_file(source: str, target: str) -> None:
        # a dot: neither Moonraker nor Klipper lists it
        part = os.path.join(os.path.dirname(target), ".copying")
        try:
            with open(source, "rb") as fin, open(part, "wb") as fout:
                shutil.copyfileobj(fin, fout, CHUNK_SIZE)
            os.replace(part, target)
        except OSError:
            try:
                os.remove(part)
            except OSError:
                pass
            raise


def load_component(config: ConfigHelper) -> OpenCreatorUsb:
    return OpenCreatorUsb(config)
