"""Sensor reading validation."""

import json

import pytest

from device_agent.catalog import load_catalog
from device_agent.data.validation import InvalidReading, validate


def test_valid_reading_takes_type_from_catalogue(catalog, payload):
    reading = validate(payload, catalog)
    assert (reading.type, reading.value, reading.timestamp) == ("ph", 6.2, "2026-11-18T10:00:00Z")


@pytest.mark.parametrize("value", [0, 14])
def test_range_limits_are_inclusive(catalog, payload, value):
    assert validate(payload | {"value": value}, catalog).value == value


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"extra": 1}, "unknown_field"),
        ({"sensor_id": "XX-999"}, "unknown_sensor"),
        ({"sensor_id": ["PH-001"]}, "bad_field_type"),
        ({"unit": "ml"}, "unit_mismatch"),
        ({"value": "6.2"}, "bad_field_type"),
        ({"value": True}, "bad_field_type"),
        ({"value": None}, "bad_field_type"),
        ({"value": float("nan")}, "value_not_finite"),
        ({"value": float("-inf")}, "value_not_finite"),
        ({"value": 10**400}, "value_not_finite"),
        ({"value": 14.01}, "value_out_of_range"),
        ({"timestamp": "2026-11-18T10:00:00"}, "bad_timestamp"),
        ({"timestamp": "2026-11-18T11:00:00+01:00"}, "bad_timestamp"),
        ({"timestamp": "2026-02-30T10:00:00Z"}, "bad_timestamp"),
        ({"timestamp": "yesterday"}, "bad_timestamp"),
    ],
)
def test_invalid_reading_is_rejected_with_a_code(catalog, payload, changes, code):
    with pytest.raises(InvalidReading) as error:
        validate(payload | changes, catalog)
    assert error.value.code == code


def test_missing_field(catalog, payload):
    del payload["unit"]
    with pytest.raises(InvalidReading, match="missing_field"):
        validate(payload, catalog)


@pytest.mark.parametrize("body", [None, [], "text", 3])
def test_non_object_is_rejected(catalog, body):
    with pytest.raises(InvalidReading, match="not_an_object"):
        validate(body, catalog)


@pytest.mark.parametrize(
    "spelling", ["2026-11-18T10:00:00Z", "2026-11-18T10:00:00.0Z", "2026-11-18T10:00:00.000000Z"]
)
def test_one_instant_has_one_spelling(catalog, payload, spelling):
    reading = validate(payload | {"timestamp": spelling}, catalog)
    assert reading.timestamp == "2026-11-18T10:00:00Z"


def test_catalogue_with_inverted_range_is_refused(tmp_path):
    path = tmp_path / "sensors.json"
    path.write_text(json.dumps({"S": {"type": "t", "unit": "u", "min": 2, "max": 1}}))
    with pytest.raises(ValueError, match="invalid range"):
        load_catalog(path)
