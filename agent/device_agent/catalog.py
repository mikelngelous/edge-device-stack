"""Sensor catalogue: which sensors exist and what they may report."""

import json
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Sensor:
    type: str
    unit: str
    min: float
    max: float


def load_catalog(path: Path) -> dict[str, Sensor]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    catalog = {sensor_id: Sensor(**spec) for sensor_id, spec in raw.items()}
    for sensor_id, sensor in catalog.items():
        if not (
            math.isfinite(sensor.min) and math.isfinite(sensor.max) and sensor.min < sensor.max
        ):
            raise ValueError(f"invalid range for sensor {sensor_id}")
    return catalog
