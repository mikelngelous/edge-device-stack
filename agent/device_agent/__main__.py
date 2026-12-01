"""Agent entry point: wires the data plane and the control plane and runs until SIGTERM."""

import logging
import signal
import threading
from datetime import datetime, timezone

from .catalog import load_catalog
from .config import Config
from .control.api import ControlServer
from .control.report import Reporter
from .control.state import DeviceState
from .data.api import IngestServer
from .data.ingest import Ingestor
from .data.outbox import Outbox
from .data.status import summary
from .data.sync import Backend, SyncWorker
from .metrics import Metrics

METRICS_INTERVAL_S = 5.0
# Uptime and the queue change without an event, so the reported state is also refreshed on a timer.
REPORT_INTERVAL_S = 60.0


def age_s(timestamp: str | None, now: datetime) -> int | None:
    if not timestamp:
        return None
    whole, _, fraction = timestamp.rstrip("Z").partition(".")
    moment = datetime.fromisoformat(whole).replace(tzinfo=timezone.utc)
    return max(0, int((now - moment).total_seconds() - float(f"0.{fraction or 0}")))


def gauges(state: DeviceState, outbox: Outbox, sync: SyncWorker, link=None) -> dict[str, int]:
    counters = outbox.counters()
    now = datetime.now(timezone.utc)
    values = {
        "up": 1,
        "queue.pending": outbox.pending_count(),
        "backend.connected": int(sync.state == "connected"),
        "mode.maintenance": int(state.mode == "maintenance"),
    }
    if link:
        values["control.connected"] = int(link.state == "connected")
    values["queue.oldest_age_s"] = age_s(outbox.oldest_pending_timestamp(), now) or 0
    since_sync = age_s(outbox.last_sync(), now)
    if since_sync is not None:
        values["sync.age_s"] = since_sync
    for name in ("invalid", "duplicate", "discarded", "queue_full", "rejected", "synced"):
        values[f"events.{name}"] = counters.get(name, 0)
    return values


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    config = Config.from_env()

    state = DeviceState(config.device_id, config.state_path)

    outbox = Outbox(config.db_path, max_pending=config.max_pending)
    ingestor = Ingestor(load_catalog(config.catalog_path), outbox, state.accepting)
    backend = Backend(config.backend_url, config.token)
    sync = SyncWorker(config.device_id, outbox, ingestor.new_data, backend)

    link = None
    reporter = Reporter(
        state,
        lambda: summary(outbox, sync),
        lambda: link.state if link else "disabled",
        config.state_path.parent,
    )
    if config.mqtt_host:
        # Imported here so that an agent without a control channel needs no MQTT library.
        from .control.link import ControlLink

        link = ControlLink(
            state,
            reporter.reported,
            config.mqtt_host,
            config.mqtt_port,
            config.mqtt_password,
            config.mqtt_tls,
        )

    ingest_server = IngestServer(
        config.ingest_socket, ingestor, lambda: state.sampling_interval_s, config.ingest_group
    )
    control_server = ControlServer(
        config.control_socket, state, reporter.status, config.control_group
    )
    metrics = Metrics(config.metrics_host, config.metrics_port, config.device_id)

    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())

    def report_metrics():
        while not stop.is_set():
            metrics.gauges(gauges(state, outbox, sync, link))
            stop.wait(METRICS_INTERVAL_S)

    def report_state():
        while not stop.wait(REPORT_INTERVAL_S):
            link.publish_reported()

    # Daemon threads: every write is transactional, so exiting mid-request loses nothing committed.
    workers = [
        ingest_server.serve_forever,
        control_server.serve_forever,
        lambda: sync.run(stop),
        report_metrics,
    ]
    if link:
        workers.append(report_state)
        sync.on_state_change = link.publish_reported
        link.start()
    for target in workers:
        threading.Thread(target=target, daemon=True).start()

    logging.info(
        "agent %s: readings on %s, control on %s",
        config.device_id,
        config.ingest_socket,
        config.control_socket,
    )
    stop.wait()
    if link:
        link.stop()
    ingest_server.shutdown()
    control_server.shutdown()


if __name__ == "__main__":
    main()
