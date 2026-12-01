"""Control plane: desired state rules, control service and a real broker with its ACL."""

import json
import shutil
import socket
import subprocess
import time

import paho.mqtt.client as mqtt
import pytest
from fastapi.testclient import TestClient

from conftest import ROOT
from device_agent.control.link import ControlLink, topics
from device_agent.control.state import DeviceState, InvalidDesired
from device_control.app import Shadow, create_app


def desired(version, mode="normal", sampling=5):
    return {"version": version, "operating_mode": mode, "sampling_interval_s": sampling}


@pytest.fixture
def device(tmp_path):
    return DeviceState("DEVICE-001", tmp_path / "state.db")


def test_newer_desired_is_applied_and_reported(device):
    assert device.apply_desired(desired(1, "maintenance", 10))
    assert device.reported() == {
        "operating_mode": "maintenance",
        "sampling_interval_s": 10,
        "desired_version_applied": 1,
        "blocked": [],
    }
    assert device.apply_desired(desired(2))
    assert device.mode == "normal"


def test_stale_retained_desired_cannot_undo_a_local_change(tmp_path):
    path = tmp_path / "state.db"
    first = DeviceState("DEVICE-001", path)
    first.apply_desired(desired(3, "normal"))
    first.set_mode("maintenance")
    first.close()

    restarted = DeviceState("DEVICE-001", path)
    assert not restarted.apply_desired(desired(3, "normal"))
    assert restarted.mode == "maintenance"


def test_local_maintenance_cannot_be_cleared_remotely(device):
    device.set_mode("maintenance")
    assert device.apply_desired(desired(1, "normal", 30))
    state = device.reported()
    assert (state["operating_mode"], state["blocked"]) == ("maintenance", ["operating_mode"])
    assert (state["sampling_interval_s"], state["desired_version_applied"]) == (30, 1)

    device.set_mode("normal")
    assert device.reported()["blocked"] == []


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {"version": 1},
        desired(0),
        desired(True),
        desired("2"),
        desired(1, "off"),
        desired(1, sampling=0),
        desired(1, sampling=2.5),
        desired(1) | {"extra": 1},
    ],
)
def test_bad_desired_changes_nothing(device, bad):
    with pytest.raises(InvalidDesired):
        device.apply_desired(bad)
    assert device.reported()["desired_version_applied"] == 0


@pytest.fixture
def service(tmp_path):
    published = []
    shadow = Shadow(tmp_path / "control.db", lambda *message: published.append(message))
    client = TestClient(create_app(shadow, "operator"))
    client.headers["Authorization"] = "Bearer operator"
    client.shadow, client.published = shadow, published
    return client


URL = "/control/v1/devices/DEVICE-001"
BODY = {"operating_mode": "maintenance", "sampling_interval_s": 5}


def test_service_versions_and_publishes_desired(service):
    first = service.put(f"{URL}/desired", json=BODY).json()
    second = service.put(f"{URL}/desired", json=BODY).json()
    assert (first["version"], second["version"]) == (1, 2)
    topic, payload = service.published[-1]
    assert topic == "devices/v1/DEVICE-001/state/desired"
    assert json.loads(payload) == second
    assert service.get(URL).json()["in_sync"] is False


def test_service_catches_up_with_a_device_after_losing_its_database(service):
    reported = {"desired_version_applied": 41, "operating_mode": "normal"}
    service.shadow.receive("devices/v1/DEVICE-001/state/reported", json.dumps(reported).encode())
    assert service.put(f"{URL}/desired", json=BODY).json()["version"] == 42


@pytest.mark.parametrize(
    ("path", "body", "code"),
    [
        (f"{URL}/desired", BODY | {"operating_mode": "off"}, 422),
        (f"{URL}/desired", BODY | {"sampling_interval_s": 0}, 422),
        ("/control/v1/devices/a+b/desired", BODY, 422),
    ],
)
def test_service_rejects_bad_requests(service, path, body, code):
    assert service.put(path, json=body).status_code == code
    assert service.published == []


def test_service_requires_its_token(service):
    service.headers["Authorization"] = "Bearer wrong"
    assert service.get(URL).status_code == 401


def wait_for(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met"
        time.sleep(0.02)


@pytest.fixture
def broker(tmp_path):
    """A real mosquitto using the repository's ACL."""
    binary = shutil.which("mosquitto") or shutil.which("mosquitto", path="/usr/sbin")
    if not binary:
        pytest.skip("mosquitto is not installed")
    passwd = tmp_path / "passwd"
    tool = shutil.which("mosquitto_passwd")
    subprocess.run([tool, "-b", "-c", passwd, "DEVICE-001", "dev"], check=True)
    subprocess.run([tool, "-b", passwd, "control", "ctl"], check=True)
    acl = tmp_path / "acl"
    acl.write_text((ROOT / "broker" / "acl").read_text())
    for path in (passwd, acl):
        path.chmod(0o600)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = tmp_path / "mosquitto.conf"
    config.write_text(
        f"listener {port} 127.0.0.1\nallow_anonymous false\n"
        f"password_file {passwd}\nacl_file {acl}\n"
    )
    process = subprocess.Popen([binary, "-c", config], stderr=subprocess.DEVNULL)

    def listening():
        with socket.socket() as probe:
            return probe.connect_ex(("127.0.0.1", port)) == 0

    wait_for(listening)
    yield port
    process.terminate()
    process.wait(5)


def operator(port):
    seen = {}
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set("control", "ctl")
    client.on_connect = lambda c, *_: c.subscribe("devices/v1/+/#", qos=1)
    client.on_message = lambda _c, _u, m: seen.__setitem__(m.topic.split("/")[-1], m.payload)
    client.connect("127.0.0.1", port)
    client.loop_start()
    client.seen = seen
    return client


def test_retained_desired_reported_state_and_last_will(broker, device):
    names = topics("DEVICE-001")
    control = operator(broker)
    control.publish(names["desired"], json.dumps(desired(1, "maintenance")), qos=1, retain=True)
    link = ControlLink(device, device.reported, "127.0.0.1", broker, "dev")
    link.start()
    wait_for(lambda: device.mode == "maintenance")
    wait_for(lambda: control.seen.get("availability") == b"online")
    wait_for(lambda: b'"desired_version_applied": 1' in control.seen.get("reported", b""))

    device.set_mode("normal")
    wait_for(lambda: b'"operating_mode": "normal"' in control.seen["reported"])

    # Drop the connection without a goodbye, as a power cut would.
    link.client.loop_stop()
    link.client.socket().close()
    wait_for(lambda: control.seen["availability"] == b"offline")
    control.loop_stop()


def test_management_report_reaches_the_server(broker, device):
    control = operator(broker)

    def reported():
        return device.reported() | {"info": {"software_version": "test"}, "data": None}

    link = ControlLink(device, reported, "127.0.0.1", broker, "dev")
    link.start()
    wait_for(lambda: b'"software_version": "test"' in control.seen.get("reported", b""))
    link.stop()
    control.loop_stop()


def test_acl_stops_a_device_from_writing_its_own_desired_state(broker, device):
    names = topics("DEVICE-001")
    control = operator(broker)
    link = ControlLink(device, device.reported, "127.0.0.1", broker, "dev")
    link.start()
    wait_for(lambda: link.state == "connected")
    link.client.publish(names["desired"], json.dumps(desired(9)), qos=1).wait_for_publish(5)
    time.sleep(0.5)
    assert "desired" not in control.seen
    link.stop()
    control.loop_stop()
