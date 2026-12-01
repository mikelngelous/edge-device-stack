"""Fire-and-forget metrics."""

import socket

from device_agent.metrics import Metrics


def test_gauges_arrive_in_one_tagged_datagram():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
        server.bind(("127.0.0.1", 0))
        server.settimeout(2)
        metrics = Metrics("127.0.0.1", server.getsockname()[1], "DEVICE-001")
        metrics.gauges({"queue.pending": 3, "rejected": 1})
        datagram = server.recv(2048).decode()
        metrics.close()

    assert datagram.splitlines() == [
        "device.queue.pending:3|g|#device_id:DEVICE-001",
        "device.rejected:1|g|#device_id:DEVICE-001",
    ]


def test_missing_collector_never_raises():
    nobody = Metrics("127.0.0.1", 9, "DEVICE-001")
    unresolvable = Metrics("collector.invalid", 9125, "DEVICE-001")
    for _ in range(3):
        nobody.gauges({"queue.pending": 1})
        unresolvable.gauges({"queue.pending": 1})


def test_disabled_without_host():
    Metrics(None, 9125, "DEVICE-001").gauges({"queue.pending": 1})


def test_ages_and_delivered_count(tmp_path, catalog, payload):
    from datetime import datetime, timezone

    from device_agent.__main__ import age_s, gauges
    from device_agent.control.state import DeviceState
    from device_agent.data.ingest import Ingestor
    from device_agent.data.outbox import Outbox
    from device_agent.data.sync import Backend, SyncWorker

    now = datetime(2026, 11, 18, 10, 0, 30, tzinfo=timezone.utc)
    assert age_s("2026-11-18T10:00:00Z", now) == 30
    assert age_s("2026-11-18T10:00:00.5Z", now) == 29
    assert age_s(None, now) is None

    outbox = Outbox(tmp_path / "outbox.db")
    ingestor = Ingestor(catalog, outbox, lambda: True)
    first = ingestor.submit(payload).measurement_id
    ingestor.submit(payload | {"timestamp": "2026-11-18T10:00:01Z"})
    outbox.mark_synced(first)
    sync = SyncWorker("DEVICE-001", outbox, ingestor.new_data, Backend("http://127.0.0.1:9", "x"))
    values = gauges(DeviceState("DEVICE-001", tmp_path / "state.db"), outbox, sync)

    assert values["events.synced"] == 1
    assert values["queue.oldest_age_s"] > 0
    assert 0 <= values["sync.age_s"] < 5
