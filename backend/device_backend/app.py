"""Mock telemetry API: idempotent ingestion and basic device information."""

import hmac
import os
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

_SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    device_id      TEXT NOT NULL,
    measurement_id TEXT NOT NULL,
    sensor_id      TEXT NOT NULL,
    timestamp      TEXT NOT NULL,
    type           TEXT NOT NULL,
    value          REAL NOT NULL,
    unit           TEXT NOT NULL,
    received_at    TEXT NOT NULL,
    PRIMARY KEY (device_id, measurement_id)
);
"""
_CONTENT = ("sensor_id", "timestamp", "type", "value", "unit")

Text = Annotated[str, Field(min_length=1, max_length=64)]


class Measurement(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    device_id: Text
    measurement_id: Text
    sensor_id: Text
    timestamp: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$")]
    type: Text
    value: Annotated[float, Field(allow_inf_nan=False)]
    unit: Text


def parse_tokens(spec: str) -> dict[str, str]:
    """Parse "DEVICE-001:token,DEVICE-002:token" into {token: device_id}."""
    tokens = {}
    for entry in filter(None, spec.split(",")):
        device_id, _, token = entry.partition(":")
        if not device_id or not token:
            raise ValueError("DEVICE_TOKENS entries must look like DEVICE_ID:token")
        tokens[token] = device_id
    return tokens


def create_app(db_path: Path, tokens: dict[str, str]) -> FastAPI:
    app = FastAPI(title="Mock backend")
    # Resends of an already stored measurement: each one is an acknowledgement the device lost.
    duplicates: Counter[str] = Counter()
    duplicates_lock = threading.Lock()

    def connect() -> sqlite3.Connection:
        db = sqlite3.connect(db_path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    with closing(connect()) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(_SCHEMA)

    def authenticated_device(authorization: Annotated[str, Header()] = "") -> str:
        scheme, _, token = authorization.partition(" ")
        if scheme == "Bearer":
            for known, device_id in tokens.items():
                if hmac.compare_digest(token.encode(), known.encode()):
                    return device_id
        raise HTTPException(401, "unknown token")

    Device = Annotated[str, Depends(authenticated_device)]

    @app.exception_handler(RequestValidationError)
    def invalid_request(_request, error: RequestValidationError):
        # The default body echoes the input, and a NaN there turns the 422 into a 500.
        details = [{"loc": item["loc"], "type": item["type"]} for item in error.errors()]
        return JSONResponse({"detail": details}, status_code=422)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/api/v1/measurements", status_code=201)
    def ingest(measurement: Measurement, device: Device):
        if measurement.device_id != device:
            raise HTTPException(403, "token does not belong to this device")
        try:
            datetime.fromisoformat(measurement.timestamp[:19])
        except ValueError:
            raise HTTPException(422, "bad timestamp") from None

        row = measurement.model_dump()
        row["received_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        accepted = {"measurement_id": measurement.measurement_id, "status": "accepted"}
        with closing(connect()) as db, db:
            inserted = db.execute(
                "INSERT INTO measurements VALUES (:device_id, :measurement_id, :sensor_id,"
                " :timestamp, :type, :value, :unit, :received_at) ON CONFLICT DO NOTHING",
                row,
            ).rowcount
            if inserted:
                return accepted
            stored = db.execute(
                "SELECT * FROM measurements WHERE device_id = ? AND measurement_id = ?",
                (device, measurement.measurement_id),
            ).fetchone()
        if any(stored[name] != row[name] for name in _CONTENT):
            raise HTTPException(409, "measurement_id already used with different content")
        with duplicates_lock:
            duplicates[device] += 1
        return JSONResponse(accepted, status_code=200)

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        with duplicates_lock:
            lines = [
                f'backend_duplicate_measurements_total{{device_id="{device}"}} {count}'
                for device, count in sorted(duplicates.items())
            ]
        return PlainTextResponse("\n".join(lines) + "\n")

    @app.get("/api/v1/devices/{device_id}")
    def device_info(device_id: str, device: Device):
        if device_id != device:
            raise HTTPException(403, "token does not belong to this device")
        with closing(connect()) as db:
            row = db.execute(
                "SELECT COUNT(*), MAX(timestamp), MAX(received_at)"
                " FROM measurements WHERE device_id = ?",
                (device_id,),
            ).fetchone()
        return {
            "device_id": device_id,
            "measurement_count": row[0],
            "last_measurement_at": row[1],
            "last_received_at": row[2],
        }

    return app


def from_env() -> FastAPI:
    tokens = parse_tokens(os.environ.get("DEVICE_TOKENS", ""))
    if not tokens:
        raise RuntimeError("DEVICE_TOKENS is not set")
    return create_app(Path(os.environ.get("DB_PATH", "backend.db")), tokens)
