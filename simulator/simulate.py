"""Sends random readings to the agent's ingestion socket."""

import argparse
import http.client
import json
import random
import socket
import time
from datetime import datetime, timezone


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str):
        super().__init__("localhost", timeout=5)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def reading(sensor_id: str, spec: dict, invalid: bool) -> dict:
    margin = (spec["max"] - spec["min"]) * 0.3
    value = random.uniform(spec["min"] + margin, spec["max"] - margin)
    return {
        "sensor_id": sensor_id,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "value": spec["max"] * 10 if invalid else round(value, 2),
        "unit": spec["unit"],
    }


def send(path: str, payload: dict) -> tuple[int, str]:
    connection = UnixConnection(path)
    try:
        connection.request("POST", "/v1/readings", json.dumps(payload))
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def agent_interval(path: str, fallback: float = 2.0) -> float:
    connection = UnixConnection(path)
    try:
        connection.request("GET", "/v1/sampling")
        return float(json.loads(connection.getresponse().read())["sampling_interval_s"])
    except (OSError, http.client.HTTPException, ValueError, KeyError):
        return fallback
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", default="/run/device-agent/ingest.sock")
    parser.add_argument("--catalog", default="config/sensors.json")
    parser.add_argument("--interval", type=float, help="default: ask the agent")
    parser.add_argument("--invalid-ratio", type=float, default=0.0)
    parser.add_argument("--count", type=int, default=0, help="0 runs forever")
    args = parser.parse_args()
    with open(args.catalog, encoding="utf-8") as file:
        sensors = list(json.load(file).items())

    sent = 0
    while not args.count or sent < args.count:
        sensor_id, spec = sensors[sent % len(sensors)]
        payload = reading(sensor_id, spec, random.random() < args.invalid_ratio)
        try:
            status, body = send(args.socket, payload)
            print(f"{sensor_id} {payload['value']} -> {status} {body}", flush=True)
        except OSError as error:
            print(f"agent unavailable: {error}", flush=True)
        sent += 1
        time.sleep(args.interval or agent_interval(args.socket))


if __name__ == "__main__":
    main()
