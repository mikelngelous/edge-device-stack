"""Control channel over MQTT: retained desired state in, reported state and availability out."""

import json
import logging
from collections.abc import Callable

import paho.mqtt.client as mqtt

from .state import DeviceState, InvalidDesired, StateError

log = logging.getLogger(__name__)


def topics(device_id: str) -> dict[str, str]:
    base = f"devices/v1/{device_id}"
    return {
        "desired": f"{base}/state/desired",
        "reported": f"{base}/state/reported",
        "availability": f"{base}/availability",
    }


class ControlLink:
    def __init__(
        self,
        state: DeviceState,
        reported: Callable[[], dict],
        host: str,
        port: int,
        password: str | None,
        tls: bool = False,
        keepalive_s: int = 30,
    ):
        self.device_state = state
        self.reported = reported
        self.topics = topics(state.device_id)
        self.state = "disconnected"
        self.bad_desired = 0
        self._address = (host, port, keepalive_s)
        # Clean session: the retained desired state is all that has to survive a disconnection.
        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=state.device_id, clean_session=True
        )
        if password:
            self.client.username_pw_set(state.device_id, password)
        if tls:
            self.client.tls_set()
        self.client.will_set(self.topics["availability"], "offline", qos=1, retain=True)
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def start(self) -> None:
        self.device_state.on_change = self.publish_reported
        self.client.connect_async(*self._address)
        self.client.loop_start()

    def stop(self) -> None:
        # A clean disconnect does not trigger the last will.
        if self.client.is_connected():
            info = self.client.publish(self.topics["availability"], "offline", qos=1, retain=True)
            info.wait_for_publish(2)
        self.client.disconnect()
        self.client.loop_stop()

    def publish_reported(self) -> None:
        # While offline nothing is queued: the current state is published on reconnection.
        if self.client.is_connected():
            payload = json.dumps(self.reported())
            self.client.publish(self.topics["reported"], payload, qos=1, retain=True)

    def _on_connect(self, client, _userdata, _flags, reason, _properties):
        if reason.is_failure:
            log.warning("control channel refused: %s", reason)
            return
        log.info("control channel connected")
        self.state = "connected"
        client.subscribe(self.topics["desired"], qos=1)
        client.publish(self.topics["availability"], "online", qos=1, retain=True)
        self.publish_reported()

    def _on_disconnect(self, _client, _userdata, _flags, reason, _properties):
        if self.state == "connected":
            log.info("control channel disconnected: %s", reason)
        self.state = "disconnected"

    def _on_message(self, _client, _userdata, message):
        # An exception here would end the network thread.
        try:
            if not self.device_state.apply_desired(json.loads(message.payload)):
                log.info("ignored a desired state that is not newer")
                self.publish_reported()
        except (InvalidDesired, ValueError, RecursionError) as error:
            log.warning("bad desired state: %s", error)
            self.bad_desired += 1
        except StateError:
            log.exception("could not store the desired state")
