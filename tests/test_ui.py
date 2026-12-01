"""The UI against a real agent API, and against an agent that is gone or misbehaving."""

import os
import socket
import threading
import time

import pytest

from device_ui.client import AgentClient, AgentUnavailable
from device_ui.view import OFFLINE, from_status


@pytest.fixture
def agent(planes):
    planes.client = AgentClient(str(planes.control_path), timeout=1)
    return planes


@pytest.fixture
def raw_server(tmp_path):
    """A Unix socket that answers with whatever bytes the test gives, or never."""
    path = str(tmp_path / "raw.sock")
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(path)
    listener.listen()
    connections = []

    def serve(answer: bytes | None):
        def run():
            connection, _ = listener.accept()
            connections.append(connection)
            connection.recv(4096)
            if answer is not None:
                connection.sendall(answer)
                connection.close()

        threading.Thread(target=run, daemon=True).start()
        return AgentClient(path, timeout=0.3)

    yield serve
    for connection in connections:
        connection.close()
    listener.close()


def test_status_and_mode_change_through_the_agent(agent, payload):
    agent.ingestor.submit(payload)
    agent.client.set_mode("maintenance")
    view = from_status(agent.client.status())
    assert view.device == ("ONLINE", "good")
    assert view.backend == ("CHECKING", "neutral")
    assert (view.mode, view.pending, view.last_sync) == ("maintenance", "1", "never")
    assert view.latest == (("pH", "6.2  (10:00:00 UTC)"),)


def test_agent_not_running(tmp_path):
    with pytest.raises(AgentUnavailable):
        AgentClient(str(tmp_path / "nothing.sock")).status()


def test_socket_left_behind_by_a_dead_agent(tmp_path):
    path = str(tmp_path / "stale.sock")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as dead:
        dead.bind(path)
    with pytest.raises(AgentUnavailable):
        AgentClient(path).status()


def test_hung_agent_times_out(raw_server):
    client = raw_server(None)
    started = time.monotonic()
    with pytest.raises(AgentUnavailable):
        client.status()
    assert time.monotonic() - started < 2


@pytest.mark.parametrize(
    "answer",
    [
        b"garbage\r\n\r\n",
        b"HTTP/1.0 500 Oops\r\nContent-Length: 2\r\n\r\n{}",
        b"HTTP/1.0 200 OK\r\nContent-Length: 50\r\n\r\n{",
    ],
)
def test_broken_answers(raw_server, answer):
    with pytest.raises(AgentUnavailable):
        raw_server(answer).status()


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt():
    widgets = pytest.importorskip("PyQt5.QtWidgets")
    return widgets.QApplication.instance() or widgets.QApplication([])


def test_window_goes_offline_and_recovers(qt, agent, tmp_path):
    from device_ui.app import Poller, Window

    window = Window()
    poller = Poller(agent.client)
    poller.updated.connect(window.show_view)
    poller.notice.connect(window.notice.setText)
    window.mode_requested.connect(poller.apply_mode)

    poller.poll()
    assert window.values["device"].text() == "ONLINE"
    window.buttons["maintenance"].click()
    assert agent.state.mode == "maintenance"
    poller.poll()
    assert window.buttons["maintenance"].isChecked()

    poller.client = AgentClient(str(tmp_path / "gone.sock"))
    window.buttons["normal"].click()
    assert "not changed" in window.notice.text()
    poller.poll()
    assert window.values["device"].text() == "OFFLINE"
    assert window.values["pending"].text() == OFFLINE.pending
    assert not window.buttons["normal"].isEnabled()

    poller.client = agent.client
    poller.poll()
    assert window.values["device"].text() == "ONLINE"
    assert window.buttons["normal"].isEnabled()


def test_window_shows_control_state_and_a_held_maintenance(qt, agent):
    from device_ui.app import Poller, Window

    window = Window()
    poller = Poller(agent.client)
    poller.updated.connect(window.show_view)
    agent.state.set_mode("maintenance")
    agent.state.apply_desired({"version": 1, "operating_mode": "normal", "sampling_interval_s": 7})
    poller.poll()
    assert window.values["mode"].text() == "MAINTENANCE (held locally)"
    assert window.values["sampling"].text() == "7 s"
    assert window.values["control"].text() == "NOT CONFIGURED"


def test_simulator_follows_the_agent_sampling_interval(agent, tmp_path):
    from simulate import agent_interval

    agent.state.apply_desired({"version": 1, "operating_mode": "normal", "sampling_interval_s": 9})
    assert agent_interval(str(agent.ingest_path)) == 9
    assert agent_interval(str(tmp_path / "gone.sock")) == 2


def test_polling_thread_delivers_and_stops(qt, agent):
    from device_ui.app import Poller

    views = []
    poller = Poller(agent.client, interval_s=0.05)
    poller.updated.connect(views.append)
    poller.start()
    poller.request_mode("maintenance")
    deadline = time.monotonic() + 5
    while not any(view.mode == "maintenance" for view in views) and time.monotonic() < deadline:
        qt.processEvents()
        time.sleep(0.01)
    poller.stop()
    assert any(view.mode == "maintenance" for view in views)
    assert not poller._thread.is_alive()
