"""Delivery to the backend: outage, recovery, lost acknowledgement and error classes."""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import uvicorn

from device_agent.data.ingest import Ingestor
from device_agent.data.outbox import Outbox
from device_agent.data.sync import Backend, SyncWorker
from device_backend.app import create_app


class LiveBackend:
    """The real backend on a local port that can be stopped and started again."""

    def __init__(self, db_path):
        self.db_path = db_path
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.server = None

    def start(self):
        app = create_app(self.db_path, {"secret": "DEVICE-001"})
        config = uvicorn.Config(app, port=self.port, log_level="critical")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 5
        while not self.server.started:
            assert time.monotonic() < deadline, "backend did not start"
            time.sleep(0.01)

    def stop(self):
        if self.server:
            self.server.should_exit = True
            self.thread.join(5)
            self.server = None

    def stored(self):
        import sqlite3

        with sqlite3.connect(self.db_path) as db:
            return [
                row[0]
                for row in db.execute("SELECT measurement_id FROM measurements ORDER BY rowid")
            ]


@pytest.fixture
def live(tmp_path):
    backend = LiveBackend(tmp_path / "backend.db")
    yield backend
    backend.stop()


@pytest.fixture
def device(tmp_path, catalog):
    return Ingestor(catalog, Outbox(tmp_path / "outbox.db"), lambda: True)


def submit(device, payload, count):
    return [
        device.submit(payload | {"timestamp": f"2026-11-18T10:00:{s:02d}Z"}).measurement_id
        for s in range(count)
    ]


def worker(device, url, token="secret"):
    backend = Backend(url, token, timeout=2)
    return SyncWorker("DEVICE-001", device.outbox, device.new_data, backend, drain_interval_s=0)


def drain(sync):
    while sync.outbox.pending_count():
        sync.step()


def test_backend_outage_then_recovery(live, device, payload):
    sync = worker(device, live.url)
    ids = submit(device, payload, 3)

    delays = [sync.step() for _ in range(10)]
    assert sync.state == "unreachable"
    assert device.outbox.pending_count() == 3
    assert max(delays) <= 60
    assert delays[-1] >= 30

    live.start()
    drain(sync)
    assert sync.state == "connected"
    assert live.stored() == ids

    live.stop()
    # With nothing queued, a recent answer is trusted until the quiet period ends.
    sync._last_answer -= sync.idle_s
    sync.step()
    assert sync.state == "unreachable"


def test_lost_acknowledgement_is_resent_without_duplicating(live, device, payload):
    live.start()
    sync = worker(device, live.url)
    ids = submit(device, payload, 1)
    real_send = sync.backend.send

    def send_and_lose_the_answer(*args):
        real_send(*args)
        raise TimeoutError("answer lost")

    sync.backend.send = send_and_lose_the_answer
    sync.step()
    assert device.outbox.pending_count() == 1
    assert live.stored() == ids

    sync.backend.send = real_send
    sync.step()
    assert device.outbox.pending_count() == 0
    assert live.stored() == ids


def test_wrong_token_holds_the_queue(live, device, payload):
    live.start()
    sync = worker(device, live.url, token="wrong")
    submit(device, payload, 2)

    assert sync.step() == sync.max_backoff_s
    assert sync.state == "config_error"
    assert device.outbox.pending_count() == 2


@pytest.fixture
def stub():
    """A server that answers whatever the test says."""
    answer = {"status": 200, "body": b""}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(answer["status"])
            self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(answer["body"])))
            self.end_headers()
            self.wfile.write(answer["body"])

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    answer["url"] = f"http://127.0.0.1:{server.server_port}"
    yield answer
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, b"<html>captive portal</html>"),
        (200, b'{"status": "accepted", "measurement_id": "someone-else"}'),
        (302, b""),
        (408, b""),
        (429, b""),
        (500, b""),
    ],
)
def test_anything_short_of_acceptance_keeps_the_measurement(stub, device, payload, status, body):
    stub.update(status=status, body=body)
    submit(device, payload, 1)
    sync = worker(device, stub["url"])
    sync.step()
    assert device.outbox.pending_count() == 1
    assert sync.state == "unreachable"


@pytest.mark.parametrize("status", [400, 409, 422])
def test_rejected_measurement_is_set_aside(stub, device, payload, status):
    stub.update(status=status)
    submit(device, payload, 2)
    worker(device, stub["url"]).step()
    assert device.outbox.pending_count() == 1
    assert device.outbox.counters()["rejected"] == 1


class CountingBackend:
    def __init__(self):
        self.sent = 0
        self.probes = 0

    def send(self, device_id, measurement):
        self.sent += 1
        return 201, {"measurement_id": measurement.measurement_id, "status": "accepted"}

    def reachable(self):
        self.probes += 1
        return True


def test_no_probe_while_real_requests_keep_answering(device, payload):
    backend = CountingBackend()
    sync = SyncWorker(
        "DEVICE-001", device.outbox, device.new_data, backend, idle_s=10, drain_interval_s=0
    )
    submit(device, payload, 3)
    drain(sync)

    delay = sync.step()
    assert (backend.sent, backend.probes) == (3, 0)
    assert 0 < delay <= 10

    sync._last_answer -= 11
    sync.step()
    assert backend.probes == 1


def test_backend_state_changes_are_announced(device, payload, live):
    sync = worker(device, live.url)
    changes = []
    sync.on_state_change = lambda: changes.append(sync.state)
    submit(device, payload, 1)
    sync.step()
    live.start()
    drain(sync)
    sync.step()
    assert changes == ["unreachable", "connected"]


def test_new_measurement_wakes_an_idle_worker(device, payload):
    backend = CountingBackend()
    sync = SyncWorker(
        "DEVICE-001", device.outbox, device.new_data, backend, idle_s=30, drain_interval_s=0
    )
    stop = threading.Event()
    thread = threading.Thread(target=sync.run, args=(stop,), daemon=True)
    thread.start()

    def wait_until(condition, what, limit=2):
        deadline = time.monotonic() + limit
        while not condition():
            assert time.monotonic() < deadline, what
            time.sleep(0.01)

    # The second round is the one that failed: right after a delivery the worker skips the probe.
    try:
        for round_number in (1, 2, 3):
            wait_until(lambda: sync.state == "connected" and sync._idle, "worker never idle", 5)
            device.submit(payload | {"timestamp": f"2026-11-18T10:00:{round_number:02d}Z"})
            wait_until(lambda: backend.sent == round_number, f"round {round_number} not delivered")
    finally:
        stop.set()
        device.new_data.set()
        thread.join(5)


def test_run_loop_delivers_and_stops(live, device, payload):
    live.start()
    sync = worker(device, live.url)
    sync.idle_s = 0.05
    stop = threading.Event()
    thread = threading.Thread(target=sync.run, args=(stop,))
    thread.start()
    ids = submit(device, payload, 2)

    deadline = time.monotonic() + 5
    while device.outbox.pending_count() and time.monotonic() < deadline:
        time.sleep(0.01)
    stop.set()
    thread.join(5)

    assert not thread.is_alive()
    assert live.stored() == ids
