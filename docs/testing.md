# Testing

```sh
pytest
ruff check .
```

Broker tests are skipped without `mosquitto`.

## Coverage

| Scenario | File |
|---|---|
| Backend outage and recovery, lost acknowledgement, error classes | `tests/test_sync.py` |
| Malformed and out-of-range readings | `tests/test_validation.py`, `tests/test_ingest_api.py` |
| Restart and killed process with queued data, full queue | `tests/test_outbox.py` |
| Duplicate submission | `tests/test_backend.py`, `tests/test_outbox.py` |
| Agent absent, hung or answering garbage | `tests/test_ui.py` |
| Stale desired state, local maintenance, last will, ACL, `reported` content | `tests/test_control.py` |
| Metrics never block the agent, delivery lag and sync age | `tests/test_metrics.py` |
| One plane failing while the other keeps working, socket permissions | `tests/test_isolation.py`, `tests/test_ingest_api.py`, `tests/test_control_api.py` |

Power loss, TLS and more than one device are not covered.

## Manual scenarios

With `docker compose up -d`:

```sh
docker compose stop api       # backend outage: the queue grows
docker compose restart agent  # queued measurements survive
docker compose start api      # recovery: the queue drains
docker compose stop agent     # the UI shows OFFLINE
docker compose logs -f simulator agent
```

Control plane, with the backend API stopped:

```sh
set -a; . ./.env; set +a
URL=http://127.0.0.1:8001/control/v1/devices/$DEVICE_ID
curl -X PUT $URL/desired -H "Authorization: Bearer $CONTROL_TOKEN" -H 'Content-Type: application/json' \
  -d '{"operating_mode": "maintenance", "sampling_interval_s": 5}'
curl $URL -H "Authorization: Bearer $CONTROL_TOKEN"
```

`SIM_INVALID_RATIO` (0 to 1) sets the share of invalid readings.

## Constrained device

Limits the agent to 64 MB and half a core, and the UI to 256 MB:

```sh
docker compose -f compose.yaml -f compose.constrained-device.yaml up -d
```

On an i.MX93, 5 minutes at one reading every 2 s: agent 26 MB RSS and 0.7 % of a core, UI container
68 to 75 MiB, queue database 4 MB (mostly WAL).
