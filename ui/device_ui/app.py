"""PyQt5 window. Agent calls run on a worker thread so a stuck agent never freezes it."""

import os
import queue
import sys
import threading

from PyQt5.QtCore import QObject, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .client import AgentClient, AgentUnavailable
from .view import OFFLINE, View, from_status

_COLORS = {"good": "#1a7f37", "bad": "#cf222e", "neutral": "#57606a"}
_MODES = (("normal", "Normal Mode"), ("maintenance", "Maintenance Mode"))


class Poller(QObject):
    updated = pyqtSignal(object)
    notice = pyqtSignal(str)

    def __init__(self, client: AgentClient, interval_s: float = 1.0):
        super().__init__()
        self.client = client
        self.interval_s = interval_s
        self._commands = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._commands.put(None)
        self._thread.join(self.client.timeout * 2 + 1)

    def request_mode(self, mode: str) -> None:
        self._commands.put(mode)

    def poll(self) -> None:
        try:
            view = from_status(self.client.status())
        except AgentUnavailable:
            view = OFFLINE
        except (KeyError, TypeError, AttributeError, ValueError):
            self.notice.emit("The agent sent a status this UI does not understand")
            view = OFFLINE
        self.updated.emit(view)

    def apply_mode(self, mode: str) -> None:
        try:
            self.client.set_mode(mode)
            self.notice.emit("")
        except AgentUnavailable:
            self.notice.emit("Mode not changed: the agent did not answer")

    def _run(self) -> None:
        while not self._stop.is_set():
            self.poll()
            try:
                mode = self._commands.get(timeout=self.interval_s)
            except queue.Empty:
                continue
            if mode:
                self.apply_mode(mode)


class Window(QWidget):
    mode_requested = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Device Dashboard")
        self.setStyleSheet("QWidget { font-size: 20px; } QPushButton { padding: 14px; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 20, 28, 20)
        title = QLabel("DEVICE DASHBOARD")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 26px; font-weight: bold;")
        layout.addWidget(title)

        self.values = {}
        layout.addWidget(self._rule())
        layout.addLayout(
            self._rows(
                [
                    ("device", "Device status"),
                    ("backend", "Backend connection"),
                    ("control", "Control channel"),
                    ("mode", "Operating mode"),
                    ("sampling", "Sampling interval"),
                ]
            )
        )
        layout.addWidget(self._rule())
        layout.addWidget(QLabel("Latest measurement"))
        self.latest = QGridLayout()
        layout.addLayout(self.latest)
        layout.addWidget(self._rule())
        layout.addLayout(
            self._rows(
                [
                    ("pending", "Pending synchronization"),
                    ("last_sync", "Last successful sync"),
                    ("not_delivered", "Not delivered"),
                ]
            )
        )
        layout.addStretch()
        self.notice = QLabel()
        self.notice.setStyleSheet(f"color: {_COLORS['bad']};")
        layout.addWidget(self.notice)

        buttons = QHBoxLayout()
        self.buttons = {}
        for mode, text in _MODES:
            button = QPushButton(text)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked, mode=mode: self._clicked(mode))
            buttons.addWidget(button)
            self.buttons[mode] = button
        layout.addLayout(buttons)
        self._mode = None
        self.show_view(OFFLINE)

    def show_view(self, view: View) -> None:
        self._paint("device", *view.device)
        self._paint("backend", *view.backend)
        self._mode = view.mode
        self._paint("control", *view.control)
        mode = (view.mode or "—").upper()
        self._paint("mode", f"{mode} (held locally)" if view.blocked else mode, "neutral")
        for name in ("sampling", "pending", "last_sync", "not_delivered"):
            self._paint(name, getattr(view, name), "neutral")
        while self.latest.count():
            widget = self.latest.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for row, (label, text) in enumerate(view.latest or (("No data", "—"),)):
            self.latest.addWidget(QLabel(f"{label}:"), row, 0)
            self.latest.addWidget(QLabel(text), row, 1)
        self._check_buttons()

    def _clicked(self, mode: str) -> None:
        # The buttons show the agent's mode, not the click: the agent may refuse or be gone.
        self._check_buttons()
        self.mode_requested.emit(mode)

    def _check_buttons(self) -> None:
        for mode, button in self.buttons.items():
            button.setChecked(mode == self._mode)
            button.setEnabled(self._mode is not None)

    def _paint(self, name: str, text: str, tone: str) -> None:
        self.values[name].setText(text)
        self.values[name].setStyleSheet(f"color: {_COLORS[tone]}; font-weight: bold;")

    def _rows(self, rows) -> QGridLayout:
        grid = QGridLayout()
        for row, (name, label) in enumerate(rows):
            self.values[name] = QLabel()
            grid.addWidget(QLabel(f"{label}:"), row, 0)
            grid.addWidget(self.values[name], row, 1)
        return grid

    @staticmethod
    def _rule() -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        return line


def main() -> int:
    app = QApplication(sys.argv)
    window = Window()
    socket_path = os.environ.get("CONTROL_SOCKET", "/run/device-agent/control.sock")
    poller = Poller(AgentClient(socket_path))
    poller.updated.connect(window.show_view)
    poller.notice.connect(window.notice.setText)
    window.mode_requested.connect(poller.request_mode, Qt.DirectConnection)
    app.aboutToQuit.connect(poller.stop)
    # Kiosk screen: without a window manager, full screen alone does not resize the window.
    window.setGeometry(app.primaryScreen().geometry())
    window.showFullScreen()
    poller.start()
    return app.exec_()
