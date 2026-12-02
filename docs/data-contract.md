# Data contract

## Sensor catalogue

`config/sensors.json`, demo ranges.

| `sensor_id` | `type` | `unit` | Range (inclusive) |
|---|---|---|---|
| `PH-001` | `ph` | `pH` | 0 to 14 |
| `TEMP-001` | `temperature` | `degC` | 0 to 100 |
| `VOL-001` | `volume` | `ml` | 0 to 2000 |

## Sensor to agent: `ingest.sock`, group `device-data`

`POST /v1/readings`:

```json
{"sensor_id": "PH-001", "timestamp": "2026-11-18T10:00:00Z", "value": 6.2, "unit": "pH"}
```

| Response | When |
|---|---|
| `202` `queued` + `measurement_id` | Committed to disk |
| `200` `discarded` | Maintenance mode |
| `409` `duplicate_reading` | `(sensor_id, timestamp)` already seen |
| `422` + error code | Invalid reading |
| `503` `queue_full` | Queue full |
| `503` `storage_error` | Write failed |

Invalid means a missing or extra field, an unknown sensor, a wrong unit, a non-finite or
out-of-range value, or a timestamp other than UTC with `Z`.

`GET /v1/sampling` returns `{"sampling_interval_s": n}`. The socket serves nothing else.

## UI to agent: `control.sock`, group `device`

| Request | Response |
|---|---|
| `GET /v1/status` | `device_id`, `mode`, `sampling_interval_s`, `desired_version_applied`, `blocked`, `control.state`, `data`, `info` |
| `PUT /v1/mode` `{"mode": "maintenance"}` | `200`, `422` `unknown_mode` or `503` |

`data` holds `pending`, `queue_capacity`, `oldest_pending_timestamp`, `last_sync`, `latest` per
type, `counters` and `backend` (`state`, `last_error`), or `null` if the queue takes over 0.5 s.
`info` holds `software_version`, `uptime_s` and `storage_free_mb`.

`backend.state` is `unknown`, `connected`, `unreachable` or `config_error`. After 10 s with an empty
queue the agent probes `/health`. Bodies are limited to 4 KiB on both sockets.

## Control channel (MQTT)

| Topic `devices/v1/{device_id}/...` | Published by | Payload |
|---|---|---|
| `state/desired` | control service | `version`, `operating_mode`, `sampling_interval_s` |
| `state/reported` | device | `operating_mode`, `sampling_interval_s`, `desired_version_applied`, `blocked`, `info`, `data` |
| `availability` | device, broker (last will) | `online`, `offline` |

All QoS 1 and retained. The device applies `desired` only if `version` is greater than the last
applied. Local changes apply at once, also offline. Local maintenance is not cleared remotely, and
`blocked` then lists `operating_mode`. `sampling_interval_s` ranges from 1 to 3600.

`reported` is sent on each state or backend change and every 60 s. Its `data` omits `latest` and
`counters`.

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
| `201` or `200` (already stored), with `status: accepted` and the same `measurement_id` | Mark as synced |
| `400`, `422`, `409` (same id, different content) | Mark as rejected, continue |
| `401`, `403`, `404` | Hold the queue |
| `408`, `429`, `5xx`, network error | Retry with backoff |

## Device information: `GET /api/v1/devices/{device_id}`

Same header. Another device's token gets `403`.

```json
{"device_id": "DEVICE-001", "measurement_count": 42,
 "last_measurement_at": "2026-11-18T10:00:00Z", "last_received_at": "2026-11-18T10:00:01Z"}
```

## Metrics

StatsD gauges over UDP every 5 s, tagged with `device_id`: `device.up`, `device.queue.pending`,
`device.queue.oldest_age_s`, `device.sync.age_s`, `device.backend.connected`,
`device.control.connected`, `device.mode.maintenance` and the cumulative `device.events.{invalid,
duplicate, discarded, queue_full, rejected, synced}`.

The backend serves `backend_duplicate_measurements_total` per device on `GET /metrics`, inside the
compose network.
