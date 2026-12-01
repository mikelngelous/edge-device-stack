"""Control API on its own socket, for the local UI: device status and mode."""

import logging
from collections.abc import Callable
from pathlib import Path

from ..unix_http import JsonHandler, UnixHttpServer
from .state import DeviceState, StateError

log = logging.getLogger(__name__)


class _Handler(JsonHandler):
    routes = {("GET", "/v1/status"): "status", ("PUT", "/v1/mode"): "mode"}

    def status(self):
        self.reply(200, self.server.status())

    def mode(self):
        body = self.body()
        try:
            self.server.state.set_mode(body.get("mode") if isinstance(body, dict) else None)
        except ValueError:
            return self.reply(422, {"error": "unknown_mode"})
        except StateError:
            log.exception("could not store the mode")
            return self.reply(503, {"error": "storage_error"})
        self.reply(200, {"mode": self.server.state.mode})


class ControlServer(UnixHttpServer):
    def __init__(
        self,
        path: Path,
        state: DeviceState,
        status: Callable[[], dict],
        group: str | None = None,
    ):
        self.state = state
        self.status = status
        super().__init__(path, _Handler, group)
