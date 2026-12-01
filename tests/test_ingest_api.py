"""Ingestion socket: what a sensor may do."""

import pytest


def test_reading_is_queued(planes, payload):
    status, body = planes.ingest("POST", "/v1/readings", payload)
    assert (status, body["status"]) == (202, "queued")
    assert planes.outbox.pending_count() == 1


@pytest.mark.parametrize("body", ["{not json", "[" * 4000, "x" * 5000, ""])
def test_unreadable_body_is_counted_as_invalid(planes, body):
    status, _ = planes.ingest("POST", "/v1/readings", body)
    assert status == 422
    assert planes.outbox.counters()["invalid"] == 1


def test_invalid_value_never_reaches_the_queue(planes, payload):
    status, body = planes.ingest("POST", "/v1/readings", payload | {"value": 99})
    assert (status, body["error"]) == (422, "value_out_of_range")
    assert planes.outbox.pending_count() == 0


def test_duplicate_reading(planes, payload):
    _, first = planes.ingest("POST", "/v1/readings", payload)
    status, again = planes.ingest("POST", "/v1/readings", payload)
    assert status == 409
    assert again["measurement_id"] == first["measurement_id"]


def test_maintenance_mode_discards_and_counts(planes, payload):
    planes.state.set_mode("maintenance")
    status, body = planes.ingest("POST", "/v1/readings", payload)
    assert (status, body["status"]) == (200, "discarded")
    assert planes.outbox.pending_count() == 0
    assert planes.outbox.counters()["discarded"] == 1


def test_sensor_reads_the_sampling_interval(planes):
    planes.state.apply_desired({"version": 1, "operating_mode": "normal", "sampling_interval_s": 7})
    assert planes.ingest("GET", "/v1/sampling") == (200, {"sampling_interval_s": 7})


@pytest.mark.parametrize(
    ("method", "route", "code"),
    [("PUT", "/v1/mode", 404), ("GET", "/v1/status", 404), ("GET", "/v1/readings", 405)],
)
def test_a_sensor_cannot_reach_the_control_plane(planes, method, route, code):
    assert planes.ingest(method, route, {"mode": "maintenance"})[0] == code
    assert planes.state.mode == "normal"
