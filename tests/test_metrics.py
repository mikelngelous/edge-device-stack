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
