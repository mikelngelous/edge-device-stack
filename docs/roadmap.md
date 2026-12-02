# With more time

## Data usage

On the compose network, one measurement every 2 s, plain HTTP:

| | Bytes per measurement |
|---|---|
| JSON body | 202 |
| Request headers | 257 |
| On the wire, with connection setup and teardown | about 1 600 |

About 70 MB a day per device. Reductions, largest saving first:

1. Reuse the connection (HTTP keep-alive).
2. Batches, with per-measurement acceptance so the queue deletes only what was accepted.
3. A binary encoding (CBOR or Protobuf), with the sensor as a catalogue index and the timestamp as
   an offset from the batch start. About 11 bytes per measurement.
4. Send a reading only when it moves beyond a dead band, with band and interval set from the control
   plane.
5. On cellular links, MQTT or CoAP with the same payload, or LwM2M.

Metrics add about 10 MB a day (13 gauges every 5 s), send them less often or on change. A control
message is under 150 bytes.

## Observability

| KPI | Why |
|---|---|
| Retries and backoff time | Link quality |
| Queue fill against its limit | Warning before data is refused |
| Time from `desired` to `reported`, devices not in sync | Control plane health |
| Bytes sent per device per day | Data cost |
| Timestamp against receive time | Wrong clocks |

Fleet view with a device selector. Alerts for a device silent over a minute, `config_error`, a queue
above 80 % or a high delivery lag.

## Device

- systemd watchdog, notified only while both planes respond, so a hung agent restarts.
- Keep `reported` to configuration and its acknowledgement, and move health data to the metrics.
- Check NTP before trusting timestamps, flag earlier readings or correct them from monotonic time
  and boot id.
- Read-only root, f2fs data partition, several readings per commit to cut flash wear.
- Power-cut tests in CI with LazyFS or dm-log-writes.
- Per-device certificates, TLS for MQTT, credential provisioning and rotation.
- Over-the-air image updates (A/B partitions).
- Flash the image and run it on the board, with the UI on the image's Qt5 instead of the demo
  container.

## Transport

- One connection for data and control (MQTT with QoS 1, or Zenoh), sending only what changed since
  the last acknowledged state.
- Metrics over that connection, with a sequence number to detect gaps.
- Device commands (reboot, flush) with acknowledgement, expiry and idempotency.
- Optimistic concurrency in the control service, so two operators cannot overwrite each other.
