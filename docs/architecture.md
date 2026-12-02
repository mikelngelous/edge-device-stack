# Architecture

```mermaid
flowchart LR
  sensors[Sensors] -->|ingest.sock| data
  ui[UI] <-->|control.sock| control
  subgraph agent[Agent]
    data["Data plane<br>validation, queue (outbox.db), sync"]
    control["Control plane<br>state (state.db), reports"]
    control -.->|mode, from memory| data
    data -.->|queue summary, read-only| control
  end
  data -->|REST| backend[Backend]
  control <-->|MQTT| broker[Broker]
  broker <--> service[Control service]
  agent -->|StatsD over UDP| exporter[statsd_exporter] --> prometheus[Prometheus] --> grafana[Grafana]
```

| Part | Path | Dependencies |
|---|---|---|
| Agent, data plane | `agent/device_agent/data` | Python standard library |
| Agent, control plane | `agent/device_agent/control` | Python standard library, paho-mqtt for the MQTT link |
| UI | `ui/device_ui` | PyQt5 |
| Backend (mock) | `backend/device_backend` | FastAPI, SQLite |
| Control service | `control/device_control` | FastAPI, paho-mqtt, SQLite |
| Broker | `broker/` | Mosquitto, per-user ACL |
| Simulator | `simulator/` | Python standard library |

Added to the proposed architecture: a simulator process feeding `ingest.sock`, a control plane and
observability.

## Decisions

| Decision | Reason |
|---|---|
| Commit to SQLite (WAL, `synchronous=FULL`) before sending | A reading acknowledged to the sensor must survive a restart |
| At-least-once delivery, backend unique on `(device_id, measurement_id)` | A lost acknowledgement leads to a resend that the backend stores once |
| Agent assigns `measurement_id`, repeated `(sensor_id, timestamp)` is refused | The id makes the agent's resends harmless, the pair catches a sensor sending the same reading twice |
| One measurement per request, in arrival order | Simple error handling |
| `400`, `409`, `422` set aside and `401`, `403`, `404` hold the queue | A bad reading leaves the queue moving, and a bad token keeps every reading |
| Backoff with jitter, capped at 60 s | Bounded load on recovery |
| A measurement is delivered only if the response echoes `accepted` and its `measurement_id` | A `200` from a captive portal or proxy does not empty the queue |
| UI polls the agent and holds no state of its own | Device logic stays in the agent |
| Agent calls run off the Qt thread | A hung agent does not freeze the screen |
| HTTP over a Unix socket | Standard library on both ends, status codes carry the error classes, `curl --unix-socket` for debugging. No network port, access by group |
| Maintenance mode discards and counts readings | Readings taken while a technician works on the device do not reach the backend |
| Maintenance set on the device is not cleared remotely | Someone may be working on it |
| Sensor types, units and ranges in a catalogue | A new sensor is a configuration change |
| Metrics over UDP, counters sent as running totals | Sending never blocks the agent, and the next datagram makes up for a lost one |

## Data plane and control plane

One process, two planes with separate entry points and storage. Stopping the telemetry API leaves
control working.

| | Data plane | Control plane |
|---|---|---|
| Carries | Every measurement | Mode and sampling interval |
| Needs | No loss, order, acknowledgement | Only the latest value |
| Local entry | `ingest.sock`, group `device-data` (sensors) | `control.sock`, group `device` (UI) |
| Remote link | REST from a disk queue to the telemetry API | Retained MQTT messages, broker and control service |
| Storage | `outbox.db`: queue, latest readings, counters | `state.db`: mode, interval, applied version |
| Reads from the other | the mode, from memory | a queue summary, with a 0.5 s timeout |

The control model follows AWS IoT Device Shadow (`desired`/`reported`), with its own topics and the
full state in every message.

- Sensors can only submit readings. The UI can only read status and set the mode.
- A stuck queue makes the summary `null` after 0.5 s. The UI and MQTT keep working.
- A failed write to `state.db` fails the mode change with `503`. Readings keep flowing.
- `reported` also carries software version, uptime, free storage and a queue summary. Commands such
  as reboot are out of scope (they need acknowledgement, expiry and idempotency).
