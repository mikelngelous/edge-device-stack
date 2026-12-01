"""Control API over MQTT. Separate from telemetry: either can be down without the other."""

import hmac
import json
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal

import paho.mqtt.client as mqtt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

_SCHEMA = """
CREATE TABLE IF NOT EXISTS desired (
    device_id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    operating_mode TEXT NOT NULL,
    sampling_interval_s INTEGER NOT NULL
);
"""
_FIELDS = ("version", "operating_mode", "sampling_interval_s")

# Restricted so that an id cannot add topic levels or wildcards.
DeviceId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class DesiredRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operating_mode: Literal["normal", "maintenance"]
    sampling_interval_s: Annotated[int, Field(ge=1, le=3600)]


class Shadow:
    """Desired state is stored here; reported state and availability come from retained topics."""

    def __init__(self, db_path: Path, publish):
        self.db_path = db_path
        self.publish = publish
        self.reported: dict[str, dict] = {}
        self.availability: dict[str, str] = {}
        self._lock = threading.Lock()
        with closing(sqlite3.connect(db_path)) as db:
            db.executescript(_SCHEMA)

    def desired(self, device_id: str) -> dict | None:
        with closing(sqlite3.connect(self.db_path)) as db:
            row = db.execute(
                "SELECT version, operating_mode, sampling_interval_s FROM desired"
                " WHERE device_id = ?",
                (device_id,),
            ).fetchone()
        return dict(zip(_FIELDS, row)) if row else None

    def set_desired(self, device_id: str, request: DesiredRequest) -> dict:
        with self._lock:
            current = self.desired(device_id)
            # The device's applied version covers the case of this database being lost.
            applied = self.reported.get(device_id, {}).get("desired_version_applied", 0)
            version = max(current["version"] if current else 0, applied) + 1
            desired = {"version": version} | request.model_dump()
            with closing(sqlite3.connect(self.db_path)) as db, db:
                db.execute(
                    "INSERT OR REPLACE INTO desired VALUES (?, ?, ?, ?)",
                    (device_id, *(desired[name] for name in _FIELDS)),
                )
        self._send(device_id, desired)
        return desired

    def republish(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as db:
            ids = [row[0] for row in db.execute("SELECT device_id FROM desired")]
        for device_id in ids:
            self._send(device_id, self.desired(device_id))

    def receive(self, topic: str, payload: bytes) -> None:
        parts = topic.split("/")
        if parts[-1] == "availability":
            self.availability[parts[2]] = payload.decode(errors="replace")
            return
        try:
            reported = json.loads(payload)
        except ValueError:
            return
        if isinstance(reported, dict) and type(reported.get("desired_version_applied")) is int:
            self.reported[parts[2]] = reported

    def view(self, device_id: str) -> dict:
        desired = self.desired(device_id)
        reported = self.reported.get(device_id)
        in_sync = bool(
            desired
            and reported
            and all(reported.get(name) == desired[name] for name in _FIELDS[1:])
            and reported["desired_version_applied"] == desired["version"]
        )
        return {
            "device_id": device_id,
            "availability": self.availability.get(device_id, "unknown"),
            "desired": desired,
            "reported": reported,
            "in_sync": in_sync,
        }

    def _send(self, device_id: str, desired: dict) -> None:
        self.publish(f"devices/v1/{device_id}/state/desired", json.dumps(desired))


def create_app(shadow: Shadow, token: str) -> FastAPI:
    app = FastAPI(title="Device control")

    def operator(authorization: Annotated[str, Header()] = ""):
        scheme, _, given = authorization.partition(" ")
        if scheme != "Bearer" or not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "unknown token")

    guard = [Depends(operator)]

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/control/v1/devices/{device_id}", dependencies=guard)
    def get_device(device_id: DeviceId):
        return shadow.view(device_id)

    @app.put("/control/v1/devices/{device_id}/desired", status_code=202, dependencies=guard)
    def put_desired(device_id: DeviceId, request: DesiredRequest):
        return shadow.set_desired(device_id, request)

    return app


def from_env() -> FastAPI:
    env = os.environ
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="control-service")
    client.username_pw_set("control", env["MQTT_PASSWORD"])
    shadow = Shadow(
        Path(env.get("DB_PATH", "control.db")),
        lambda topic, payload: client.publish(topic, payload, qos=1, retain=True),
    )

    def on_connect(client, _userdata, _flags, reason, _properties):
        if not reason.is_failure:
            client.subscribe([("devices/v1/+/state/reported", 1), ("devices/v1/+/availability", 1)])
            shadow.republish()

    client.on_connect = on_connect
    client.on_message = lambda _c, _u, message: shadow.receive(message.topic, message.payload)
    client.connect_async(env.get("MQTT_HOST", "broker"), int(env.get("MQTT_PORT", "1883")))
    client.loop_start()
    return create_app(shadow, env["CONTROL_TOKEN"])
