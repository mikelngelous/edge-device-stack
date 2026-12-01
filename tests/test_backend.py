"""Mock backend contract."""

import pytest
from fastapi.testclient import TestClient

from device_backend.app import create_app, parse_tokens

AUTH = {"Authorization": "Bearer secret-1"}
BODY = {
    "device_id": "DEVICE-001",
    "measurement_id": "m-1",
    "sensor_id": "PH-001",
    "timestamp": "2026-11-18T10:00:00Z",
    "type": "ph",
    "value": 6.2,
    "unit": "pH",
}


@pytest.fixture
def client(tmp_path):
    tokens = parse_tokens("DEVICE-001:secret-1,DEVICE-002:secret-2")
    with TestClient(create_app(tmp_path / "backend.db", tokens)) as client:
        yield client


def post(client, body=BODY, headers=AUTH):
    return client.post("/api/v1/measurements", json=body, headers=headers)


def count(client):
    return client.get("/api/v1/devices/DEVICE-001", headers=AUTH).json()["measurement_count"]


def test_duplicate_submission_is_accepted_but_stored_once(client):
    first, again = post(client), post(client)
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json() == again.json() == {"measurement_id": "m-1", "status": "accepted"}
    assert count(client) == 1


def test_reused_id_with_other_content_is_a_conflict(client):
    post(client)
    assert post(client, BODY | {"value": 7.0}).status_code == 409
    assert count(client) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"value": "6.2"},
        {"value": True},
        {"extra": 1},
        {"timestamp": "2026-02-30T10:00:00Z"},
        {"timestamp": "2026-11-18T10:00:00"},
        {"sensor_id": ""},
    ],
)
def test_malformed_measurement_is_rejected(client, changes):
    assert post(client, BODY | changes).status_code == 422
    assert count(client) == 0


@pytest.mark.parametrize("value", ["NaN", "Infinity"])
def test_non_finite_value_is_a_422_not_a_crash(client, value):
    body = (
        '{"device_id":"DEVICE-001","measurement_id":"m-1","sensor_id":"PH-001",'
        f'"timestamp":"2026-11-18T10:00:00Z","type":"ph","value":{value},"unit":"pH"}}'
    )
    headers = AUTH | {"Content-Type": "application/json"}
    response = client.post("/api/v1/measurements", content=body, headers=headers)
    assert response.status_code == 422


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_unknown_token(client, headers):
    assert post(client, headers=headers).status_code == 401


def test_token_of_another_device(client):
    other = {"Authorization": "Bearer secret-2"}
    assert post(client, headers=other).status_code == 403
    assert client.get("/api/v1/devices/DEVICE-001", headers=other).status_code == 403


def test_resends_are_counted_as_absorbed_duplicates(client):
    post(client)
    post(client)
    post(client)
    lines = client.get("/metrics").text.splitlines()
    assert lines == ['backend_duplicate_measurements_total{device_id="DEVICE-001"} 2']
