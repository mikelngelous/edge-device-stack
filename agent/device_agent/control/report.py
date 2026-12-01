"""Management view of the device: its state, a summary of the data plane and basic health."""

import shutil
import time
from collections.abc import Callable
from pathlib import Path

from .. import __version__
from .state import DeviceState

_REPORTED_DATA = ("pending", "queue_capacity", "oldest_pending_timestamp", "last_sync")


class Reporter:
    def __init__(
        self,
        state: DeviceState,
        data_summary: Callable[[], dict | None],
        control_state: Callable[[], str],
        storage_dir: Path,
    ):
        self.state = state
        self.data_summary = data_summary
        self.control_state = control_state
        self.storage_dir = storage_dir
        self._started = time.monotonic()

    def info(self) -> dict:
        try:
            free_mb = shutil.disk_usage(self.storage_dir).free // 2**20
        except OSError:
            free_mb = None
        return {
            "software_version": __version__,
            "uptime_s": int(time.monotonic() - self._started),
            "storage_free_mb": free_mb,
        }

    def status(self) -> dict:
        """`data` is None when the data plane does not answer."""
        reported = self.state.reported()
        return {
            "device_id": self.state.device_id,
            "mode": reported["operating_mode"],
            "sampling_interval_s": reported["sampling_interval_s"],
            "desired_version_applied": reported["desired_version_applied"],
            "blocked": reported["blocked"],
            "control": {"state": self.control_state()},
            "data": self.data_summary(),
            "info": self.info(),
        }

    def reported(self) -> dict:
        data = self.data_summary()
        reported_data = None
        if data is not None:
            reported_data = {name: data[name] for name in _REPORTED_DATA}
            reported_data["backend"] = data["backend"]["state"]
        return self.state.reported() | {"info": self.info(), "data": reported_data}
