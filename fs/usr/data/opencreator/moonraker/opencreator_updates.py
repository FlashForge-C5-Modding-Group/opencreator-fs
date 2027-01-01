# Keep Moonraker's update check off while a print is paused, and its downloads small.
#
# Moonraker's update_manager only skips its automatic refresh while Klipper
# reports "printing". A paused print still counts as idle, so a check can start
# mid-print: on this SoC the git fetch of the Kalico repo took free memory from
# 76 MB to 10 MB and froze the board for minutes, and the MCU shut down because
# it missed its heater updates. This wraps the auto-refresh callback and
# postpones it while paused, exactly as Moonraker already does while printing;
# manually started updates stay available.
#
# Kalico's checkout starts with only its newest commit. A plain fetch then brings
# the whole history as soon as one merged branch is older than that: 6400 commits,
# 27 MB, 93 s and 21 MB of memory where 2 MB, 7 s and 3 MB do. So only the last
# DEPTH commits are fetched, and only of the branch in use.
#
# OpenCreator's own checkout starts like that too, and without the commit that has
# the last release's tag its version is shown as 0.0.0. All of its history is only
# 3 MB, so the first check gets that.
#
# This file is free software; you can redistribute it and/or modify it under
# the terms of the GNU GPLv3 license.
from __future__ import annotations
import logging

from .update_manager import git_deploy

from typing import TYPE_CHECKING, Optional
if TYPE_CHECKING:
    from ..confighelper import ConfigHelper

UPDATE_REFRESH_INTERVAL = 3600.0
DEPTH = 100
# For every download, as in opencreator_updater.py: one thread, small caches, and
# no repacking afterwards
GIT_SMALL = {
    "pack.threads": "1", "core.deltaBaseCacheLimit": "4m",
    "core.packedGitWindowSize": "4m", "core.packedGitLimit": "32m",
    "core.bigFileThreshold": "4m", "gc.auto": "0", "maintenance.auto": "false",
}


def small_downloads() -> None:
    repo = git_deploy.GitRepo
    if hasattr(repo, "_oc_fetch"):      # Moonraker restarts in the same process
        return
    env = git_deploy.GIT_ENV_VARS
    env["GIT_CONFIG_COUNT"] = str(len(GIT_SMALL))
    for i, (key, value) in enumerate(GIT_SMALL.items()):
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    repo._oc_fetch, repo._oc_pull = repo.fetch, repo.pull

    def recent_only(self) -> bool:
        # A complete checkout stays one; the other channels need its tags
        return (self.alias == "klipper" and not self.head_detached
                and self.channel == git_deploy.Channel.DEV
                and self.pinned_commit is None
                and "?" not in (self.git_remote, self.git_branch)
                and self.src_path.joinpath(".git", "shallow").is_file())

    async def fetch(self) -> None:
        if (self.alias == "opencreator"
                and self.src_path.joinpath(".git", "shallow").is_file()):
            self._verify_repo(check_remote=True)
            async with self.git_operation_lock:
                await self._run_git_cmd_async(
                    f"fetch {self.git_remote} --prune --progress --unshallow")
            return
        if not recent_only(self):
            return await self._oc_fetch()
        self._verify_repo(check_remote=True)
        remote, branch = self.git_remote, self.git_branch
        args = f"+refs/heads/{branch}:refs/remotes/{remote}/{branch}"
        async with self.git_operation_lock:
            await self._run_git_cmd_async(
                f"fetch {remote} --prune --progress --depth {DEPTH} {args}")
        if await self.is_ancestor("HEAD", f"{remote}/{branch}"):
            return
        logging.info(f"opencreator_updates: {self.alias} is older than the last"
                     f" {DEPTH} commits, fetching all of them")
        async with self.git_operation_lock:
            await self._run_git_cmd_async(
                f"fetch {remote} --prune --progress --unshallow {args}")

    async def pull(self) -> None:
        if not recent_only(self):
            return await self._oc_pull()
        self._verify_repo()
        async with self.git_operation_lock:
            await self._run_git_cmd_async(
                f"pull --progress --ff-only --depth {DEPTH}"
                f" {self.git_remote} {self.git_branch}")

    repo.fetch, repo.pull = fetch, pull


class OpenCreatorUpdates:
    def __init__(self, config: ConfigHelper) -> None:
        self.server = config.get_server()
        self.watchdog: Optional[object] = None
        small_downloads()
        # Hooked now, not on a timer: update_manager starts its first refresh
        # as soon as the server starts, which can be during a paused print.
        if not self._hook():
            self.watchdog = self.server.get_event_loop().register_timer(
                self._watchdog)
            self.watchdog.start(.5)

    def _hook(self) -> bool:
        try:
            update_manager = self.server.lookup_component("update_manager")
        except Exception:
            # Components load in config order; ours can come first.
            return False
        if getattr(update_manager, "_oc_paused_hook", False):
            return True
        timer = getattr(update_manager, "refresh_timer", None)
        if timer is None:  # enable_auto_refresh is off
            return True
        original = timer.callback

        async def guarded(eventtime: float) -> float:
            if self._paused():
                logging.info("opencreator_updates: print is paused,"
                             " auto refresh postponed")
                return eventtime + UPDATE_REFRESH_INTERVAL
            return await original(eventtime)

        update_manager._oc_paused_hook = True
        timer.callback = guarded
        logging.info("opencreator_updates: update checks are skipped"
                     " while a print is paused")
        return True

    async def _watchdog(self, eventtime: float) -> float:
        if self._hook():
            assert self.watchdog is not None
            self.watchdog.stop()
            return 0.
        return eventtime + .5

    def _paused(self) -> bool:
        try:
            stats = self.server.lookup_component("job_state").get_last_stats()
        except Exception:
            return False
        return stats.get("state") == "paused"


def load_component(config: ConfigHelper) -> OpenCreatorUpdates:
    return OpenCreatorUpdates(config)
