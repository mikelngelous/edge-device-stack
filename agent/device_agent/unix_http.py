"""JSON over HTTP on a Unix socket: the plumbing both local APIs share."""

import grp
import json
import logging
import os
import socketserver
import stat
from http.server import BaseHTTPRequestHandler
from pathlib import Path

log = logging.getLogger(__name__)

MAX_BODY = 4096


class JsonHandler(BaseHTTPRequestHandler):
    """Subclasses map (method, path) to the name of a handler method in `routes`."""

    timeout = 5
    routes: dict[tuple[str, str], str] = {}

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def _dispatch(self, method: str) -> None:
        name = self.routes.get((method, self.path))
        if name:
            return getattr(self, name)()
        known = any(path == self.path for _, path in self.routes)
        # Closing with the body unread resets the client while it is still sending.
        self.body()
        self.reply(405 if known else 404, {"error": "method_not_allowed" if known else "not_found"})

    def body(self) -> object:
        """Return the decoded JSON body, or None, which no endpoint accepts."""
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 <= length <= MAX_BODY:
                return None
            return json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            return None

    def reply(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def address_string(self) -> str:
        # Unix sockets have no peer address and the base class assumes one.
        return "local"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)


class UnixHttpServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True

    def __init__(self, path: Path, handler: type[JsonHandler], group: str | None = None):
        path = Path(path)
        # A socket left by a crash would make bind fail; never remove anything else.
        if path.exists() and stat.S_ISSOCK(path.stat().st_mode):
            path.unlink()
        super().__init__(str(path), handler)
        if group:
            os.chown(path, -1, int(group) if group.isdigit() else grp.getgrnam(group).gr_gid)
        os.chmod(path, 0o660)
