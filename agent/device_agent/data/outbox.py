"""Durable queue of measurements waiting for the backend (SQLite)."""

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from .validation import Reading

_SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    measurement_id TEXT NOT NULL UNIQUE,
    sensor_id      TEXT NOT NULL,
    timestamp      TEXT NOT NULL,
    type           TEXT NOT NULL,
    value          REAL NOT NULL,
    unit           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'synced', 'rejected')),
    reject_reason  TEXT,
    UNIQUE (sensor_id, timestamp)
);
CREATE INDEX IF NOT EXISTS measurements_by_status ON measurements (status, seq);
CREATE TABLE IF NOT EXISTS latest (
    type      TEXT PRIMARY KEY,
    sensor_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    value     REAL NOT NULL,
    unit      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass(frozen=True)
class EnqueueResult:
    status: str  # queued | duplicate | queue_full
    measurement_id: str | None = None


@dataclass(frozen=True)
class Measurement:
    measurement_id: str
    sensor_id: str
    timestamp: str
    type: str
    value: float
    unit: str


class Outbox:
    def __init__(self, path: Path, max_pending: int = 100_000, keep_done: int = 1000):
        self.max_pending = max_pending
        self.keep_done = keep_done
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        # NORMAL, the usual WAL setting, can lose the last commits on power loss.
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _transaction(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
                self._db.execute("COMMIT")
            except BaseException:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def enqueue(self, reading: Reading) -> EnqueueResult:
        with self._transaction() as db:
            # Checked before the size limit: a retry of a stored reading is not a rejection.
            row = db.execute(
                "SELECT measurement_id FROM measurements WHERE sensor_id = ? AND timestamp = ?",
                (reading.sensor_id, reading.timestamp),
            ).fetchone()
            if row:
                self._add(db, "duplicate")
                return EnqueueResult("duplicate", row["measurement_id"])
            if self._count(db, "pending") >= self.max_pending:
                self._add(db, "queue_full")
                return EnqueueResult("queue_full")

            measurement_id = str(uuid.uuid4())
            fields = asdict(reading) | {"measurement_id": measurement_id}
            db.execute(
                "INSERT INTO measurements"
                " (measurement_id, sensor_id, timestamp, type, value, unit)"
                " VALUES (:measurement_id, :sensor_id, :timestamp, :type, :value, :unit)",
                fields,
            )
            db.execute(
                "INSERT OR REPLACE INTO latest (type, sensor_id, timestamp, value, unit)"
                " VALUES (:type, :sensor_id, :timestamp, :value, :unit)",
                fields,
            )
            return EnqueueResult("queued", measurement_id)

    def next_pending(self) -> Measurement | None:
        with self._lock:
            row = self._db.execute(
                "SELECT measurement_id, sensor_id, timestamp, type, value, unit"
                " FROM measurements WHERE status = 'pending' ORDER BY seq LIMIT 1"
            ).fetchone()
        return Measurement(**row) if row else None

    def mark_synced(self, measurement_id: str) -> None:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._transaction() as db:
            self._finish(db, measurement_id, "synced", None)
            db.execute("INSERT OR REPLACE INTO meta VALUES ('last_sync', ?)", (now,))
            self._add(db, "synced")

    def mark_rejected(self, measurement_id: str, reason: str) -> None:
        with self._transaction() as db:
            self._finish(db, measurement_id, "rejected", reason)
            self._add(db, "rejected")

    def count_event(self, name: str) -> None:
        with self._transaction() as db:
            self._add(db, name)

    def get_meta(self, key: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def snapshot(self, timeout: float = 0.5) -> dict | None:
        """Queue summary for the control plane, or None if the queue stays busy."""
        if not self._lock.acquire(timeout=timeout):
            return None
        try:
            db = self._db
            oldest = db.execute(
                "SELECT timestamp FROM measurements WHERE status = 'pending' ORDER BY seq LIMIT 1"
            ).fetchone()
            last_sync = db.execute("SELECT value FROM meta WHERE key = 'last_sync'").fetchone()
            return {
                "pending": self._count(db, "pending"),
                "queue_capacity": self.max_pending,
                "oldest_pending_timestamp": oldest["timestamp"] if oldest else None,
                "last_sync": last_sync["value"] if last_sync else None,
                "latest": {
                    row["type"]: dict(row)
                    for row in db.execute("SELECT * FROM latest ORDER BY type").fetchall()
                },
                "counters": dict(db.execute("SELECT name, value FROM counters").fetchall()),
            }
        finally:
            self._lock.release()

    def pending_count(self) -> int:
        with self._lock:
            return self._count(self._db, "pending")

    def counters(self) -> dict[str, int]:
        with self._lock:
            return dict(self._db.execute("SELECT name, value FROM counters").fetchall())

    def latest_by_type(self) -> dict[str, dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM latest ORDER BY type").fetchall()
        return {row["type"]: dict(row) for row in rows}

    def oldest_pending_timestamp(self) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT timestamp FROM measurements WHERE status = 'pending' ORDER BY seq LIMIT 1"
            ).fetchone()
        return row["timestamp"] if row else None

    def last_sync(self) -> str | None:
        return self.get_meta("last_sync")

    def _finish(self, db, measurement_id: str, status: str, reason: str | None) -> None:
        changed = db.execute(
            "UPDATE measurements SET status = ?, reject_reason = ?"
            " WHERE measurement_id = ? AND status = 'pending'",
            (status, reason, measurement_id),
        ).rowcount
        if not changed:
            return
        # Finished rows are kept to detect repeated readings, but must not grow without bound.
        db.execute(
            "DELETE FROM measurements WHERE status = ? AND seq <= ("
            " SELECT seq FROM measurements WHERE status = ? ORDER BY seq DESC LIMIT 1 OFFSET ?)",
            (status, status, self.keep_done),
        )

    @staticmethod
    def _count(db, status: str) -> int:
        query = "SELECT COUNT(*) FROM measurements WHERE status = ?"
        return db.execute(query, (status,)).fetchone()[0]

    @staticmethod
    def _add(db, name: str) -> None:
        db.execute(
            "INSERT INTO counters VALUES (?, 1)"
            " ON CONFLICT (name) DO UPDATE SET value = value + 1",
            (name,),
        )
