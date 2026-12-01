"""Ingestion API on its own socket: sensors can submit readings and read the sampling interval."""

import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path

from ..unix_http import JsonHandler, UnixHttpServer
from .ingest import Ingestor
from .validation import InvalidReading

log = logging.getLogger(__name__)

_SUBMIT_STATUS = {"queued": 202, "discarded": 200, "duplicate": 409, "queue_full": 503}


class _Handler(JsonHandler):
    routes = {("POST", "/v1/readings"): "readings", ("GET", "/v1/sampling"): "sampling"}

    def readings(self):
        try:
            result = self.server.ingestor.submit(self.body())
        except InvalidReading as error:
            return self.reply(422, {"error": error.code})
        except sqlite3.Error:
            log.exception("could not store a reading")
            return self.reply(503, {"error": "storage_error"})
        body = {"status": result.status, "measurement_id": result.measurement_id}
        if result.status == "duplicate":
            body["error"] = "duplicate_reading"
        self.reply(_SUBMIT_STATUS[result.status], body)

    def sampling(self):
        self.reply(200, {"sampling_interval_s": self.server.sampling_interval_s()})


class IngestServer(UnixHttpServer):
    def __init__(
        self,
        path: Path,
        ingestor: Ingestor,
        sampling_interval_s: Callable[[], int],
        group: str | None = None,
    ):
        self.ingestor = ingestor
        self.sampling_interval_s = sampling_interval_s
        super().__init__(path, _Handler, group)
