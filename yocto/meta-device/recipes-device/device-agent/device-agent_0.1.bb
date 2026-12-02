SUMMARY = "Device agent: validates, queues and syncs sensor measurements"
LICENSE = "CLOSED"

# The layer lives inside the application repository, so sources are taken from its root.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:${THISDIR}/../../../..:"
SRC_URI = " \
    file://agent/device_agent \
    file://config/sensors.json \
    file://device-agent.service \
    file://agent.env \
"
S = "${UNPACKDIR}"

inherit allarch python3-dir systemd useradd features_check

INHIBIT_DEFAULT_DEPS = "1"

REQUIRED_DISTRO_FEATURES = "systemd"

USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system --gid 2500 device; --system --gid 2501 device-data"
USERADD_PARAM:${PN} = "--system --no-create-home --home-dir /var/lib/device-agent --shell /sbin/nologin --gid device --groups device-data device-agent"

SYSTEMD_SERVICE:${PN} = "device-agent.service"

# The control channel needs paho-mqtt (meta-python); without it the agent builds with core only.
PACKAGECONFIG ??= ""
PACKAGECONFIG[mqtt] = ",,,python3-paho-mqtt"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    for package in device_agent device_agent/data device_agent/control; do
        install -d ${D}${PYTHON_SITEPACKAGES_DIR}/$package
        install -m 0644 ${S}/agent/$package/*.py ${D}${PYTHON_SITEPACKAGES_DIR}/$package/
    done

    install -d ${D}${sysconfdir}/device-agent
    install -m 0644 ${S}/config/sensors.json ${D}${sysconfdir}/device-agent/sensors.json
    # Holds the device token. systemd reads it as root; the UI user must not.
    install -m 0600 ${S}/agent.env ${D}${sysconfdir}/device-agent/agent.env

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${S}/device-agent.service ${D}${systemd_system_unitdir}/
}

FILES:${PN} += "${PYTHON_SITEPACKAGES_DIR}/device_agent ${systemd_system_unitdir}"
CONFFILES:${PN} = "${sysconfdir}/device-agent/agent.env ${sysconfdir}/device-agent/sensors.json"

RDEPENDS:${PN} = " \
    ca-certificates \
    python3-core \
    python3-datetime \
    python3-io \
    python3-json \
    python3-logging \
    python3-math \
    python3-netclient \
    python3-netserver \
    python3-sqlite3 \
    python3-threading \
"
