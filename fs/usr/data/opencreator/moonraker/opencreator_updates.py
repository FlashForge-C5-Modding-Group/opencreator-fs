# Keep Moonraker's update check off while a print is paused.
#
# Moonraker's update_manager only skips its automatic refresh while Klipper
# reports "printing". A paused print still counts as idle, so a check can start
# mid-print: on this SoC the git fetch of the Kalico repo took free memory from
# 76 MB to 10 MB and froze the board for minutes, and the MCU shut down because
# it missed its heater updates. This wraps the auto-refresh callback and
# postpones it while paused, exactly as Moonraker already does while printing;
# manually started updates stay available.
#
# This file is free software; you can redistribute it and/or modify it under
# the terms of the GNU GPLv3 license.
from __future__ import annotations
import logging

from typing import TYPE_CHECKING, Optional
if TYPE_CHECKING:
    from ..confighelper import ConfigHelper

UPDATE_REFRESH_INTERVAL = 3600.0


class OpenCreatorUpdates:
    def __init__(self, config: ConfigHelper) -> None:
        self.server = config.get_server()
        self.watchdog: Optional[object] = None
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
