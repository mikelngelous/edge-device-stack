"""Device state: mode and configuration, changed locally or by a remote desired state.

Kept in its own database so that a busy or full measurement queue cannot block it, and mirrored
in memory so that the data plane can read the mode without any I/O.
"""

import json
import sqlite3
import threading
from pathlib import Path

MODES = ("normal", "maintenance")
SAMPLING_RANGE_S = (1, 3600)
DEFAULT_SAMPLING_S = 2
_DESIRED_FIELDS = {"version", "operating_mode", "sampling_interval_s"}


class InvalidDesired(ValueError):
    pass


class StateError(RuntimeError):
    """The state could not be stored; nothing was changed."""


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class DeviceState:
    def __init__(self, device_id: str, path: Path):
        self.device_id = device_id
        self.on_change = lambda: None
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        self._values = dict(self._db.execute("SELECT key, value FROM state").fetchall())

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @property
    def mode(self) -> str:
        return self._values.get("mode", "normal")

    @property
    def sampling_interval_s(self) -> int:
        return int(self._values.get("sampling_interval_s", DEFAULT_SAMPLING_S))

    def accepting(self) -> bool:
        return self.mode != "maintenance"

    def reported(self) -> dict:
        values = self._values
        return {
            "operating_mode": values.get("mode", "normal"),
            "sampling_interval_s": int(values.get("sampling_interval_s", DEFAULT_SAMPLING_S)),
            "desired_version_applied": int(values.get("desired_version", 0)),
            "blocked": json.loads(values.get("blocked", "[]")),
        }

    def set_mode(self, mode: str) -> None:
        """A change made on the device. It applies at once, with or without a network."""
        if mode not in MODES:
            raise ValueError(f"unknown mode: {mode!r}")
        with self._lock:
            self._write(mode=mode, mode_source="local", blocked="[]")
        self.on_change()

    def apply_desired(self, desired: object) -> bool:
        """Apply a remote desired state. Returns False if it is not newer than the last one."""
        if not isinstance(desired, dict) or desired.keys() != _DESIRED_FIELDS:
            raise InvalidDesired("unexpected fields")
        version, mode = desired["version"], desired["operating_mode"]
        sampling = desired["sampling_interval_s"]
        low, high = SAMPLING_RANGE_S
        if not _is_int(version) or not 0 < version < 2**63:
            raise InvalidDesired("bad version")
        if mode not in MODES:
            raise InvalidDesired("unknown mode")
        if not _is_int(sampling) or not low <= sampling <= high:
            raise InvalidDesired("bad sampling interval")

        with self._lock:
            # A retained message older than what is applied must not undo a local change.
            if version <= int(self._values.get("desired_version", 0)):
                return False
            changes = {"desired_version": version, "sampling_interval_s": sampling, "blocked": "[]"}
            # Someone may be working on a device put in maintenance by hand.
            local_maintenance = (
                self.mode == "maintenance" and self._values.get("mode_source") == "local"
            )
            if local_maintenance and mode != "maintenance":
                changes["blocked"] = json.dumps(["operating_mode"])
            elif mode != self.mode:
                changes |= {"mode": mode, "mode_source": "remote"}
            self._write(**changes)
        self.on_change()
        return True

    def _write(self, **changes) -> None:
        rows = [(key, str(value)) for key, value in changes.items()]
        try:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.executemany("INSERT OR REPLACE INTO state VALUES (?, ?)", rows)
            self._db.execute("COMMIT")
        except sqlite3.Error as error:
            try:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
            except sqlite3.Error:
                # A connection that failed this way has nothing left to roll back.
                pass
            raise StateError(str(error)) from error
        # Readers see either the old or the new state, never a mix.
        self._values = self._values | dict(rows)
