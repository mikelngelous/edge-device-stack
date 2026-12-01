"""Validation of the readings a sensor sends to the agent."""

import math
import re
from dataclasses import dataclass
from datetime import datetime

from ..catalog import Sensor

FIELDS = frozenset({"sensor_id", "timestamp", "value", "unit"})
_TIMESTAMP = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)(?:\.(\d{1,6}))?Z", re.ASCII)


class InvalidReading(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Reading:
    sensor_id: str
    timestamp: str
    type: str
    value: float
    unit: str


def normalize_timestamp(text: str) -> str:
    # One spelling per instant, otherwise "10:00:00Z" and "10:00:00.000Z" escape deduplication.
    match = _TIMESTAMP.fullmatch(text)
    if not match:
        raise InvalidReading("bad_timestamp")
    *parts, fraction = match.groups()
    try:
        moment = datetime(*map(int, parts))
    except ValueError:
        raise InvalidReading("bad_timestamp") from None
    fraction = (fraction or "").rstrip("0")
    return moment.isoformat() + (f".{fraction}" if fraction else "") + "Z"


def validate(payload: object, catalog: dict[str, Sensor]) -> Reading:
    if not isinstance(payload, dict):
        raise InvalidReading("not_an_object")
    if FIELDS - payload.keys():
        raise InvalidReading("missing_field")
    if payload.keys() - FIELDS:
        raise InvalidReading("unknown_field")

    sensor_id, timestamp = payload["sensor_id"], payload["timestamp"]
    value, unit = payload["value"], payload["unit"]
    if not all(isinstance(item, str) for item in (sensor_id, timestamp, unit)):
        raise InvalidReading("bad_field_type")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidReading("bad_field_type")

    sensor = catalog.get(sensor_id)
    if sensor is None:
        raise InvalidReading("unknown_sensor")
    if unit != sensor.unit:
        raise InvalidReading("unit_mismatch")
    try:
        number = float(value)
    except OverflowError:
        raise InvalidReading("value_not_finite") from None
    # json.loads accepts NaN and Infinity.
    if not math.isfinite(number):
        raise InvalidReading("value_not_finite")
    if not sensor.min <= number <= sensor.max:
        raise InvalidReading("value_out_of_range")

    return Reading(sensor_id, normalize_timestamp(timestamp), sensor.type, number, unit)
