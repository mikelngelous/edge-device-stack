"""Shared fixtures."""

from pathlib import Path

import pytest

from device_agent.catalog import load_catalog

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def catalog():
    return load_catalog(ROOT / "config" / "sensors.json")


@pytest.fixture
def payload():
    return {"sensor_id": "PH-001", "timestamp": "2026-11-18T10:00:00Z", "value": 6.2, "unit": "pH"}
