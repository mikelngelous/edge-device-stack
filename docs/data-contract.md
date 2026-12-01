# Data contract

## Sensor catalogue

Defined in `config/sensors.json`. Demo ranges.

| `sensor_id` | `type` | `unit` | Range (inclusive) |
|---|---|---|---|
| `PH-001` | `ph` | `pH` | 0 to 14 |
| `TEMP-001` | `temperature` | `degC` | 0 to 100 |
| `VOL-001` | `volume` | `ml` | 0 to 2000 |

## Sensor to Agent: `POST /v1/readings` (Unix socket)

```json
{"sensor_id": "PH-001", "timestamp": "2026-11-18T10:00:00Z", "value": 6.2, "unit": "pH"}
```

| Response | When |
|---|---|
| `202` `queued` + `measurement_id` | Committed to disk |
| `200` `discarded` | Maintenance mode; counted |
| `409` `duplicate_reading` | `(sensor_id, timestamp)` already seen |
| `422` + error code | Invalid reading; counted |
| `503` `queue_full` | Queue full; counted |

Invalid: missing or extra field, unknown sensor, wrong unit, non-finite or out-of-range value,
timestamp not UTC with `Z`.

## Local API for the UI (same socket)

| Request | Response |
|---|---|
| `GET /v1/status` | `device_id`, `mode`, `backend.state`, `backend.last_error`, `pending`, `last_sync`, `latest` per type, `counters` |
| `PUT /v1/mode` `{"mode": "maintenance"}` | `200` with the mode, or `422` `unknown_mode` |

`backend.state`: `unknown`, `connected`, `unreachable`, `config_error`. With an empty queue the
Agent probes `/health` every 10 s. Request bodies up to 4 KiB.

## Control channel (MQTT)

| Topic `devices/v1/{device_id}/...` | Published by | Payload |
|---|---|---|
| `state/desired` | control service | `version`, `operating_mode`, `sampling_interval_s` |
| `state/reported` | device | `operating_mode`, `sampling_interval_s`, `desired_version_applied`, `blocked` |
| `availability` | device, broker (last will) | `online`, `offline` |

All QoS 1 and retained. `desired` is the full state. The device applies it only if `version` is
greater than the last applied. A change made on the device applies at once, also offline.
Maintenance set on the device is not cleared remotely; `blocked` then lists `operating_mode`.
`sampling_interval_s`: 1 to 3600.

Control API (`Authorization: Bearer <operator token>`):

| Request | Response |
|---|---|
| `GET /control/v1/devices/{id}` | `availability`, `desired`, `reported`, `in_sync` |
| `PUT /control/v1/devices/{id}/desired` `{operating_mode, sampling_interval_s}` | `202` with the new `version` |

## Agent to backend: `POST /api/v1/measurements`

Header `Authorization: Bearer <device token>`.

```json
{"device_id": "DEVICE-001", "measurement_id": "<uuid4>", "sensor_id": "PH-001",
 "timestamp": "2026-11-18T10:00:00Z", "type": "ph", "value": 6.2, "unit": "pH"}
```

| Response | Agent behaviour |
|---|---|
| `201` created or `200` already stored, both `accepted` | Mark as synced |
| `400`, `422`, `409` (same id, different content) | Mark as rejected, continue |
| `401`, `403`, `404` | Hold the queue (configuration error) |
| `408`, `429`, `5xx`, network error | Retry with backoff |

Accepted requires `status: accepted` and the same `measurement_id` in the body.

## Device information: `GET /api/v1/devices/{device_id}`

Same header. Another device's token gets `403`.

```json
{"device_id": "DEVICE-001", "measurement_count": 42,
 "last_measurement_at": "2026-11-18T10:00:00Z", "last_received_at": "2026-11-18T10:00:01Z"}
```
