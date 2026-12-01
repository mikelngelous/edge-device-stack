"""Turns an agent status into the texts on screen. No Qt here."""

from dataclasses import dataclass

UNKNOWN = "—"
_BACKEND = {
    "connected": ("CONNECTED", "good"),
    "unreachable": ("DISCONNECTED", "bad"),
    "config_error": ("CONFIGURATION ERROR", "bad"),
    "unknown": ("CHECKING", "neutral"),
}
_LABELS = {"ph": "pH", "temperature": "Temperature", "volume": "Volume"}
_UNITS = {"degC": "°C", "pH": ""}
_CONTROL = {
    "connected": ("CONNECTED", "good"),
    "disconnected": ("DISCONNECTED", "bad"),
    "disabled": ("NOT CONFIGURED", "neutral"),
}
_COUNTERS = ("invalid", "discarded", "queue_full", "rejected")


@dataclass(frozen=True)
class View:
    device: tuple[str, str]
    backend: tuple[str, str]
    mode: str | None
    control: tuple[str, str]
    sampling: str
    blocked: bool
    latest: tuple[tuple[str, str], ...]
    pending: str
    last_sync: str
    not_delivered: str


OFFLINE = View(
    device=("OFFLINE", "bad"),
    backend=(UNKNOWN, "neutral"),
    mode=None,
    control=(UNKNOWN, "neutral"),
    sampling=UNKNOWN,
    blocked=False,
    latest=(),
    pending=UNKNOWN,
    last_sync=UNKNOWN,
    not_delivered=UNKNOWN,
)


def clock(timestamp: str | None) -> str:
    return f"{timestamp[11:19]} UTC" if timestamp else "never"


def from_status(status: dict) -> View:
    """`data` is None when the agent answers but its data plane does not."""
    data = status["data"]
    common = {
        "device": ("ONLINE", "good"),
        "mode": status["mode"],
        "control": _CONTROL.get(status["control"]["state"], (UNKNOWN, "neutral")),
        "sampling": f"{status['sampling_interval_s']} s",
        "blocked": "operating_mode" in status["blocked"],
    }
    if data is None:
        return View(
            **common,
            backend=(UNKNOWN, "neutral"),
            latest=(),
            pending=UNKNOWN,
            last_sync=UNKNOWN,
            not_delivered=UNKNOWN,
        )
    latest = []
    for kind, item in data["latest"].items():
        unit = _UNITS.get(item["unit"], item["unit"])
        text = f"{item['value']:g} {unit}".strip()
        latest.append((_LABELS.get(kind, kind), f"{text}  ({clock(item['timestamp'])})"))
    counters = data["counters"]
    lost = [
        f"{name.replace('_', ' ')} {counters[name]}" for name in _COUNTERS if counters.get(name)
    ]
    return View(
        **common,
        backend=_BACKEND.get(data["backend"]["state"], (UNKNOWN, "neutral")),
        latest=tuple(latest),
        pending=str(data["pending"]),
        last_sync=clock(data["last_sync"]),
        not_delivered=", ".join(lost) or "none",
    )
