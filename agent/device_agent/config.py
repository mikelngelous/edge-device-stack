"""Agent settings from the environment (systemd EnvironmentFile or compose)."""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    device_id: str
    token: str
    backend_url: str
    db_path: Path
    state_path: Path
    ingest_socket: Path
    control_socket: Path
    ingest_group: str | None
    control_group: str | None
    catalog_path: Path
    max_pending: int
    metrics_host: str | None
    metrics_port: int
    mqtt_host: str | None
    mqtt_port: int
    mqtt_password: str | None
    mqtt_tls: bool

    @classmethod
    def from_env(cls, env=os.environ) -> "Config":
        missing = [
            name for name in ("DEVICE_ID", "DEVICE_TOKEN", "BACKEND_URL") if not env.get(name)
        ]
        if missing:
            raise RuntimeError(f"missing settings: {', '.join(missing)}")
        return cls(
            device_id=env["DEVICE_ID"],
            token=env["DEVICE_TOKEN"],
            backend_url=env["BACKEND_URL"].rstrip("/"),
            db_path=Path(env.get("DB_PATH", "/var/lib/device-agent/outbox.db")),
            state_path=Path(env.get("STATE_PATH", "/var/lib/device-agent/state.db")),
            ingest_socket=Path(env.get("INGEST_SOCKET", "/run/device-agent/ingest.sock")),
            control_socket=Path(env.get("CONTROL_SOCKET", "/run/device-agent/control.sock")),
            ingest_group=env.get("INGEST_SOCKET_GROUP") or None,
            control_group=env.get("CONTROL_SOCKET_GROUP") or None,
            catalog_path=Path(env.get("CATALOG_PATH", "/etc/device-agent/sensors.json")),
            max_pending=int(env.get("MAX_PENDING", "100000")),
            metrics_host=env.get("METRICS_HOST") or None,
            metrics_port=int(env.get("METRICS_PORT", "9125")),
            mqtt_host=env.get("MQTT_HOST") or None,
            mqtt_port=int(env.get("MQTT_PORT", "1883")),
            mqtt_password=env.get("MQTT_PASSWORD") or None,
            mqtt_tls=env.get("MQTT_TLS") == "1",
        )
