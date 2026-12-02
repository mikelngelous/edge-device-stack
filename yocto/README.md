# Yocto integration

```
meta-device/
  conf/layer.conf
  recipes-device/device-agent/        recipe, systemd unit, environment file
  dynamic-layers/qt5-layer/.../device-ui/   parsed only with meta-qt5
  dynamic-layers/qt5-layer/.../qtbase      enables the linuxfb platform
```

## Add to an image

```sh
bitbake-layers add-layer <repo>/yocto/meta-device
```

In `local.conf` or the image recipe:

```
IMAGE_INSTALL:append = " device-agent device-ui"
PACKAGECONFIG:append:pn-device-agent = " mqtt"   # control channel, needs meta-python
```

Distro features `systemd`, and `opengl` for `device-ui` (`meta-qt5` builds QtWidgets only with it).

## On the device

| Path | Content |
|---|---|
| `python3 site-packages/device_agent`, `device_ui` | Code |
| `/etc/device-agent/agent.env` | Device id, token, backend URL (root only, `0600`) |
| `/etc/device-agent/sensors.json` | Sensor catalogue |
| `/etc/device-agent/ui.env` | Qt platform and socket path |
| `/var/lib/device-agent/` | Queue and state databases |
| `/run/device-agent/ingest.sock` | Readings from sensors, group `device-data` |
| `/run/device-agent/control.sock` | Status and mode for the UI, group `device` |

- `device-agent.service`: enabled, does not wait for the network.
- `device-ui.service`: disabled. With a screen, `systemctl enable --now device-ui`.
- Set `agent.env` per device. With the placeholders the agent only queues.

## Validation status

BitBake 2.16, `openembedded-core` and `meta-openembedded` (`whinlatter`), `meta-qt5`
(`wrynose`), `MACHINE = "qemuarm64"`, systemd and opengl:

- `device-agent` builds, with and without `mqtt`
- `device-ui` builds, with PyQt5 5.15.10 against Python 3.14
- units pass `systemd-analyze verify`

With the NXP BSP (`whinlatter`, `MACHINE = "imx93-11x11-lpddr4x-frdm"`) an image with both packages
and `mqtt` builds (325 MB). `meta-qt5` and `meta-qt6` cannot share a build, so `meta-qt6` was
removed. The image has not been flashed or run on the board. It predates the `qtbase` append, so
its UI still lacks the linuxfb platform.
