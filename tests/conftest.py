"""Shared fixtures."""

import http.client
import json
import socket
import threading
from pathlib import Path

import pytest

from device_agent.catalog import load_catalog
from device_agent.control.api import ControlServer
from device_agent.control.report import Reporter
from device_agent.control.state import DeviceState
from device_agent.data.api import IngestServer
from device_agent.data.ingest import Ingestor
from device_agent.data.outbox import Outbox
from device_agent.data.status import summary
from device_agent.data.sync import Backend, SyncWorker

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def catalog():
    return load_catalog(ROOT / "config" / "sensors.json")


@pytest.fixture
def payload():
    return {"sensor_id": "PH-001", "timestamp": "2026-11-18T10:00:00Z", "value": 6.2, "unit": "pH"}


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=5):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def call(path, method, route, body=None):
    connection = UnixConnection(path)
    try:
        data = body if isinstance(body, (str, type(None))) else json.dumps(body)
        connection.request(method, route, data)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


class Planes:
    """An agent without the network side: both planes, both sockets, nothing to deliver to."""

    def __init__(self, tmp_path, catalog):
        self.state = DeviceState("DEVICE-001", tmp_path / "state.db")
        self.outbox = Outbox(tmp_path / "outbox.db")
        self.ingestor = Ingestor(catalog, self.outbox, self.state.accepting)
        self.sync = SyncWorker(
            "DEVICE-001", self.outbox, self.ingestor.new_data, Backend("http://127.0.0.1:9", "x")
        )
        self.reporter = Reporter(
            self.state, lambda: summary(self.outbox, self.sync), lambda: "disabled", tmp_path
        )
        self.ingest_path = tmp_path / "ingest.sock"
        self.control_path = tmp_path / "control.sock"
        self.ingest_server = IngestServer(
            self.ingest_path, self.ingestor, lambda: self.state.sampling_interval_s
        )
        self.control_server = ControlServer(self.control_path, self.state, self.reporter.status)
        for server in (self.ingest_server, self.control_server):
            threading.Thread(target=server.serve_forever, daemon=True).start()

    def ingest(self, method, route, body=None):
        return call(self.ingest_path, method, route, body)

    def control(self, method, route, body=None):
        return call(self.control_path, method, route, body)

    def close(self):
        for server in (self.ingest_server, self.control_server):
            server.shutdown()
            server.server_close()


@pytest.fixture
def planes(tmp_path, catalog):
    agent = Planes(tmp_path, catalog)
    yield agent
    agent.close()
