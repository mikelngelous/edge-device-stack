# Edge device stack

Python agent with a durable queue, Qt5 UI, mock backend, MQTT control channel and
observability, run with Docker Compose. Yocto layer for the target.

## Run

Needs Docker with Compose.

```sh
cp .env.example .env
docker compose up -d --build
```

| URL | What |
|---|---|
| http://127.0.0.1:6080/vnc.html?autoconnect=1&resize=scale | Device UI |
| http://127.0.0.1:3000 | Grafana |
| http://127.0.0.1:8000/docs | Backend API |
| http://127.0.0.1:8001/docs | Control API |

## Test

Linux, Python 3.10 or later.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```

Coverage and failure scenarios: [docs/testing.md](docs/testing.md).

## Architecture and decisions

Sensors write to the agent's data plane, which stores each reading in SQLite and sends it over
REST. The UI talks to the control plane, which holds the mode and sampling interval and syncs them
over MQTT. Each plane has its own socket and database.

- A reading the backend rejects is dropped and sending continues. An authentication error stops
  sending and keeps the whole queue.
- The UI holds no state and shows `OFFLINE` when the agent does not answer.

See [docs/architecture.md](docs/architecture.md) and [docs/data-contract.md](docs/data-contract.md).

## Assumptions and limitations

- Delivery is at-least-once. The backend stores a resent measurement once, by `measurement_id`.
- The compose MQTT broker has no TLS.

See [docs/limitations.md](docs/limitations.md).

## Yocto

`yocto/meta-device`, with recipes and systemd units for the agent and the UI. Packages and an
i.MX93 image build. See [yocto/README.md](yocto/README.md).

## With more time

- TLS for MQTT, credential provisioning and rotation.
- Batch upload and a compact encoding, to cut data per device.
- Run the image on hardware.

See [docs/roadmap.md](docs/roadmap.md).

## AI usage

Claude Code for code, tests and documentation

Rejected or changed:

- Qt6 binding of the board's BSP for the UI
