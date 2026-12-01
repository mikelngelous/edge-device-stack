"""One plane failing must not stop the other."""

import sqlite3
import time

import pytest

from device_agent.control.state import StateError


def test_control_answers_while_the_queue_is_stuck(planes):
    # As a long fsync or a locked database would.
    planes.outbox._lock.acquire()
    try:
        started = time.monotonic()
        status, body = planes.control("GET", "/v1/status")
        assert time.monotonic() - started < 1.5
        assert (status, body["data"], body["mode"]) == (200, None, "normal")
        assert planes.control("PUT", "/v1/mode", {"mode": "maintenance"})[0] == 200
        assert planes.reporter.reported()["data"] is None
    finally:
        planes.outbox._lock.release()


def test_readings_flow_with_the_control_socket_closed(planes, payload):
    planes.control_server.shutdown()
    planes.control_server.server_close()
    planes.control_path.unlink()
    assert planes.ingest("POST", "/v1/readings", payload)[0] == 202


def test_readings_flow_when_the_state_cannot_be_stored(planes, payload):
    planes.state._db.close()
    status, body = planes.control("PUT", "/v1/mode", {"mode": "maintenance"})
    assert (status, body["error"]) == (503, "storage_error")
    assert planes.state.mode == "normal"
    assert planes.ingest("POST", "/v1/readings", payload)[0] == 202


def test_failed_state_write_leaves_memory_unchanged(planes):
    planes.state._db.close()
    with pytest.raises(StateError) as error:
        planes.state.set_mode("maintenance")
    assert isinstance(error.value.__cause__, sqlite3.Error)
    assert planes.state.accepting()
