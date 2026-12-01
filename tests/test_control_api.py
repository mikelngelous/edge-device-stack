"""Control socket: status and mode for the local UI, and management information."""

import pytest

from device_agent import __version__
from device_agent.control.state import DeviceState


def test_status_covers_state_data_and_health(planes, payload):
    planes.ingest("POST", "/v1/readings", payload)
    status, body = planes.control("GET", "/v1/status")
    assert status == 200
    assert (body["mode"], body["sampling_interval_s"], body["control"]["state"]) == (
        "normal",
        2,
        "disabled",
    )
    assert body["data"]["pending"] == 1
    assert body["data"]["oldest_pending_timestamp"] == "2026-11-18T10:00:00Z"
    assert body["data"]["latest"]["ph"]["value"] == 6.2
    assert body["data"]["backend"]["state"] == "unknown"
    assert body["info"]["software_version"] == __version__
    assert body["info"]["storage_free_mb"] > 0


def test_mode_change(planes):
    assert planes.control("PUT", "/v1/mode", {"mode": "maintenance"}) == (
        200,
        {"mode": "maintenance"},
    )
    assert not planes.state.accepting()


@pytest.mark.parametrize("body", [{"mode": "off"}, {}, [], "nonsense"])
def test_unknown_mode_changes_nothing(planes, body):
    assert planes.control("PUT", "/v1/mode", body)[0] == 422
    assert planes.state.mode == "normal"


def test_the_ui_cannot_submit_readings(planes, payload):
    assert planes.control("POST", "/v1/readings", payload)[0] == 404
    assert planes.outbox.pending_count() == 0


def test_mode_survives_restart(tmp_path):
    state = DeviceState("DEVICE-001", tmp_path / "state.db")
    state.set_mode("maintenance")
    state.close()
    assert DeviceState("DEVICE-001", tmp_path / "state.db").mode == "maintenance"


def test_reported_state_for_the_server(planes, payload):
    planes.ingest("POST", "/v1/readings", payload)
    reported = planes.reporter.reported()
    assert reported["desired_version_applied"] == 0
    assert reported["data"] == {
        "pending": 1,
        "queue_capacity": 100_000,
        "oldest_pending_timestamp": "2026-11-18T10:00:00Z",
        "last_sync": None,
        "backend": "unknown",
    }
    assert set(reported["info"]) == {"software_version", "uptime_s", "storage_free_mb"}
    assert "latest" not in reported["data"]
