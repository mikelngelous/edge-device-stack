"""Agent client over its Unix socket. Every failure becomes AgentUnavailable."""

import http.client
import json
import socket


class AgentUnavailable(Exception):
    pass


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


class AgentClient:
    def __init__(self, socket_path: str, timeout: float = 2.0):
        self.socket_path = socket_path
        self.timeout = timeout

    def status(self) -> dict:
        return self._request("GET", "/v1/status")

    def set_mode(self, mode: str) -> None:
        self._request("PUT", "/v1/mode", {"mode": mode})

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        connection = _UnixConnection(self.socket_path, self.timeout)
        try:
            connection.request(method, path, None if body is None else json.dumps(body))
            response = connection.getresponse()
            data = response.read(65536)
            if response.status != 200:
                raise AgentUnavailable(f"agent answered HTTP {response.status}")
            return json.loads(data)
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise AgentUnavailable(f"{type(error).__name__}: {error}") from error
        finally:
            connection.close()
