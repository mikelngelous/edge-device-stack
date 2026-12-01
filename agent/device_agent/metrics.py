"""Operational metrics as StatsD datagrams over UDP, fire and forget."""

import socket


class Metrics:
    def __init__(self, host: str | None, port: int, device_id: str):
        self._target = (host, port) if host else None
        self._tags = f"|#device_id:{device_id}"
        self._socket = None

    def gauges(self, values: dict[str, float]) -> None:
        """Send current values. Cumulative totals go as gauges too, so a lost datagram heals.

        Resolving the host name can block: do not call this from the measurement path.
        """
        if not self._target or not values:
            return
        lines = [f"device.{name}:{value}|g{self._tags}" for name, value in values.items()]
        try:
            if self._socket is None:
                self._socket = self._connect()
            self._socket.send("\n".join(lines).encode())
        except OSError:
            # Resolve again next time: the address may change after a network outage.
            self.close()

    def close(self) -> None:
        if self._socket:
            self._socket.close()
            self._socket = None

    def _connect(self) -> socket.socket:
        family, kind, proto, _, address = socket.getaddrinfo(*self._target, type=socket.SOCK_DGRAM)[
            0
        ]
        sock = socket.socket(family, kind, proto)
        sock.setblocking(False)
        sock.connect(address)
        return sock
