# Assumptions and limitations

- Delivery is at-least-once. The backend stores a resent measurement once, by `measurement_id`.
- A repeated `(sensor_id, timestamp)` is caught only against pending readings and the last 1000 synced.
- The queue holds 100 000 pending measurements, then refuses new ones.
- Timestamps are not checked against the device clock, so old or future ones are accepted.
- One measurement per request, each on a new HTTP connection.
- Tested with a killed process, not with power loss.
- The compose broker has per-user ACLs and no TLS, the agent supports TLS with `MQTT_TLS=1`.
- One static token per device, no rotation.
- Any member of `device` can change the mode, and any member of `device-data` can submit readings.
- The UI has display names for `ph`, `temperature` and `volume`, other types show their id.
- The Yocto image has not been flashed or run on the board.
