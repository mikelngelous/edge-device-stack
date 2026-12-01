"""Ingestion: validate a reading and commit it to the queue."""

import threading
from collections.abc import Callable

from ..catalog import Sensor
from .outbox import EnqueueResult, Outbox
from .validation import InvalidReading, validate


class Ingestor:
    def __init__(self, catalog: dict[str, Sensor], outbox: Outbox, accepting: Callable[[], bool]):
        self.catalog = catalog
        self.outbox = outbox
        # Asked of the control plane on every reading; it must answer from memory.
        self.accepting = accepting
        self.new_data = threading.Event()

    def submit(self, payload: object) -> EnqueueResult:
        try:
            reading = validate(payload, self.catalog)
        except InvalidReading:
            self.outbox.count_event("invalid")
            raise
        if not self.accepting():
            self.outbox.count_event("discarded")
            return EnqueueResult("discarded")
        result = self.outbox.enqueue(reading)
        if result.status == "queued":
            self.new_data.set()
        return result
