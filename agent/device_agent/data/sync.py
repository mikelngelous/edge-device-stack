"""Delivers queued measurements to the backend, one at a time and in order."""

import http.client
import json
import logging
import random
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict

from .outbox import Measurement, Outbox

log = logging.getLogger(__name__)

REJECTED = {400, 409, 422}
CONFIG_FAULT = {401, 403, 404}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # urllib would turn a redirected POST into a GET; a captive portal must look like a failure.
    def redirect_request(self, *args):
        return None


class Backend:
    def __init__(self, url: str, token: str, timeout: float = 5.0):
        self.url = url
        self.token = token
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_NoRedirect)

    def send(self, device_id: str, measurement: Measurement) -> tuple[int, object]:
        body = {"device_id": device_id} | asdict(measurement)
        request = urllib.request.Request(
            f"{self.url}/api/v1/measurements",
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"},
        )
        return self._open(request)

    def reachable(self) -> bool:
        try:
            return self._open(urllib.request.Request(f"{self.url}/health"))[0] == 200
        except (OSError, http.client.HTTPException):
            return False

    def _open(self, request) -> tuple[int, object]:
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read(4096)
        except urllib.error.HTTPError as error:
            error.close()
            return error.code, None
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, None


class SyncWorker:
    """Connectivity is one of: unknown, connected, unreachable, config_error."""

    def __init__(
        self,
        device_id: str,
        outbox: Outbox,
        new_data: threading.Event,
        backend: Backend,
        idle_s: float = 10.0,
        drain_interval_s: float = 0.05,
        base_backoff_s: float = 1.0,
        max_backoff_s: float = 60.0,
    ):
        self.device_id = device_id
        self.outbox = outbox
        self.new_data = new_data
        self.backend = backend
        self.idle_s = idle_s
        self.drain_interval_s = drain_interval_s
        self.base_backoff_s = base_backoff_s
        self.max_backoff_s = max_backoff_s
        self.state = "unknown"
        self.last_error: str | None = None
        self.on_state_change = lambda: None
        self._failures = 0
        self._last_answer = float("-inf")
        self._idle = False

    def step(self) -> float:
        """Do one unit of work and return how long to wait before the next one."""
        measurement = self.outbox.next_pending()
        self._idle = measurement is None
        if measurement is None:
            # A recent answer already says the backend is there: probing would only add traffic.
            quiet_for = time.monotonic() - self._last_answer
            if self.state == "connected" and quiet_for < self.idle_s:
                return self.idle_s - quiet_for
            if self.backend.reachable():
                self._ok()
            else:
                self._set("unreachable", "health check failed")
            return self.idle_s

        try:
            status, body = self.backend.send(self.device_id, measurement)
        except (OSError, http.client.HTTPException) as error:
            return self._retry(f"{type(error).__name__}: {error}")

        accepted = {"measurement_id": measurement.measurement_id, "status": "accepted"}
        if status in (200, 201) and body == accepted:
            self.outbox.mark_synced(measurement.measurement_id)
            self._ok()
            return self.drain_interval_s
        if status in REJECTED:
            log.warning("backend rejected %s with %s", measurement.measurement_id, status)
            self.outbox.mark_rejected(measurement.measurement_id, str(status))
            self._ok()
            return self.drain_interval_s
        if status in CONFIG_FAULT:
            # Keep the queue and try rarely: fixing the server side needs no agent restart.
            self._set("config_error", f"HTTP {status}")
            return self.max_backoff_s
        return self._retry(f"HTTP {status}")

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self.new_data.clear()
            try:
                delay = self.step()
            except Exception:
                log.exception("sync step failed")
                delay = self._retry("internal error")
            if self._idle and self.state == "connected":
                self.new_data.wait(delay)
            else:
                stop.wait(delay)

    def _ok(self) -> None:
        self._last_answer = time.monotonic()
        self._failures = 0
        self._set("connected", None)

    def _retry(self, error: str) -> float:
        self._failures += 1
        self._set("unreachable", error)
        delay = min(self.max_backoff_s, self.base_backoff_s * 2 ** min(self._failures - 1, 16))
        return delay * random.uniform(0.5, 1.0)

    def _set(self, state: str, error: str | None) -> None:
        changed = state != self.state
        if changed:
            log.info("backend %s%s", state, f" ({error})" if error else "")
        self.state = state
        self.last_error = error
        if changed:
            self.on_state_change()
