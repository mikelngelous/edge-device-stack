"""Durable queue behaviour."""

import subprocess
import sys

import pytest

from conftest import ROOT
from device_agent.data.outbox import Outbox
from device_agent.data.validation import validate


@pytest.fixture
def make_reading(catalog, payload):
    def make(second: int = 0, **changes):
        stamp = f"2026-11-18T10:00:{second:02d}Z"
        return validate(payload | {"timestamp": stamp} | changes, catalog)

    return make


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "outbox.db"


def drain(outbox):
    ids = []
    while measurement := outbox.next_pending():
        ids.append(measurement.measurement_id)
        outbox.mark_synced(measurement.measurement_id)
    return ids


def test_pending_measurements_leave_in_arrival_order(db_path, make_reading):
    outbox = Outbox(db_path)
    ids = [outbox.enqueue(make_reading(s)).measurement_id for s in (30, 10, 20)]
    assert drain(outbox) == ids
    assert outbox.pending_count() == 0
    assert outbox.last_sync() is not None


def test_next_pending_does_not_consume(db_path, make_reading):
    outbox = Outbox(db_path)
    outbox.enqueue(make_reading())
    assert outbox.next_pending() == outbox.next_pending()
    assert outbox.pending_count() == 1


def test_repeated_reading_is_not_queued_twice(db_path, make_reading):
    outbox = Outbox(db_path)
    first = outbox.enqueue(make_reading())
    again = outbox.enqueue(make_reading())
    assert (again.status, again.measurement_id) == ("duplicate", first.measurement_id)
    assert outbox.pending_count() == 1
    assert outbox.counters() == {"duplicate": 1}


def test_repeated_reading_is_detected_after_sync(db_path, make_reading):
    outbox = Outbox(db_path)
    outbox.enqueue(make_reading())
    drain(outbox)
    assert outbox.enqueue(make_reading()).status == "duplicate"


def test_pending_data_and_ids_survive_restart(db_path, make_reading):
    outbox = Outbox(db_path)
    ids = [outbox.enqueue(make_reading(s)).measurement_id for s in range(3)]
    outbox.close()

    reopened = Outbox(db_path)
    assert reopened.pending_count() == 3
    assert reopened.latest_by_type()["ph"]["timestamp"] == "2026-11-18T10:00:02Z"
    assert drain(reopened) == ids


def test_committed_data_survives_a_killed_process(db_path):
    # Covers a process crash only; power loss cannot be reproduced here.
    script = (
        "import os, sys\n"
        "from device_agent.data.outbox import Outbox\n"
        "from device_agent.data.validation import Reading\n"
        "Outbox(sys.argv[1]).enqueue("
        "Reading('PH-001', '2026-11-18T10:00:00Z', 'ph', 6.2, 'pH'))\n"
        "os._exit(1)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, str(db_path)], cwd=ROOT / "agent", check=False
    )
    assert result.returncode == 1
    assert Outbox(db_path).pending_count() == 1


def test_full_queue_rejects_new_readings_and_keeps_old_ones(db_path, make_reading):
    outbox = Outbox(db_path, max_pending=2)
    first = outbox.enqueue(make_reading(0))
    outbox.enqueue(make_reading(1))

    assert outbox.enqueue(make_reading(2)).status == "queue_full"
    assert outbox.enqueue(make_reading(0)).status == "duplicate"
    assert outbox.next_pending().measurement_id == first.measurement_id
    assert outbox.counters()["queue_full"] == 1


def test_rejected_measurement_does_not_block_the_queue(db_path, make_reading):
    outbox = Outbox(db_path)
    bad = outbox.enqueue(make_reading(0)).measurement_id
    good = outbox.enqueue(make_reading(1)).measurement_id

    outbox.mark_rejected(bad, "422")

    assert outbox.next_pending().measurement_id == good
    assert outbox.pending_count() == 1
    assert outbox.counters()["rejected"] == 1
    assert outbox.last_sync() is None


def test_finished_history_is_bounded(db_path, make_reading):
    outbox = Outbox(db_path, keep_done=2)
    for second in range(4):
        outbox.enqueue(make_reading(second))
    drain(outbox)

    assert outbox.enqueue(make_reading(3)).status == "duplicate"
    assert outbox.enqueue(make_reading(0)).status == "queued"


def test_latest_is_kept_per_type(db_path, make_reading):
    outbox = Outbox(db_path)
    outbox.enqueue(make_reading(0))
    outbox.enqueue(make_reading(1, sensor_id="VOL-001", unit="ml", value=320))
    outbox.enqueue(make_reading(2, value=7.0))

    latest = outbox.latest_by_type()
    assert latest["ph"]["value"] == 7.0
    assert latest["volume"]["value"] == 320
