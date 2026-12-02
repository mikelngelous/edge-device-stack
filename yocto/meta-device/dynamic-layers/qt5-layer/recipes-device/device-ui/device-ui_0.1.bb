SUMMARY = "Device dashboard (PyQt5)"
LICENSE = "CLOSED"

FILESEXTRAPATHS:prepend := "${THISDIR}/files:${THISDIR}/../../../../../..:"
SRC_URI = " \
    file://ui/device_ui \
    file://device-ui.service \
    file://ui.env \
"
S = "${UNPACKDIR}"

inherit allarch python3-dir systemd useradd features_check

# meta-qt5 builds the QtWidgets binding only when the distro has opengl.
REQUIRED_DISTRO_FEATURES = "systemd opengl"

USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system --gid 2500 device"
USERADD_PARAM:${PN} = "--system --no-create-home --shell /sbin/nologin --gid device --groups video,input device-ui"

SYSTEMD_SERVICE:${PN} = "device-ui.service"
SYSTEMD_AUTO_ENABLE:${PN} = "disable"

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${PYTHON_SITEPACKAGES_DIR}/device_ui
    install -m 0644 ${S}/ui/device_ui/*.py ${D}${PYTHON_SITEPACKAGES_DIR}/device_ui/

    install -d ${D}${sysconfdir}/device-agent
    install -m 0644 ${S}/ui.env ${D}${sysconfdir}/device-agent/ui.env

    install -d ${D}${systemd_system_unitdir}
    install -m 0644 ${S}/device-ui.service ${D}${systemd_system_unitdir}/
}

FILES:${PN} += "${PYTHON_SITEPACKAGES_DIR}/device_ui ${systemd_system_unitdir}"
CONFFILES:${PN} = "${sysconfdir}/device-agent/ui.env"

RDEPENDS:${PN} = " \
    python3-core \
    python3-io \
    python3-json \
    python3-netclient \
    python3-pyqt5 \
    python3-threading \
    qtbase-plugins \
    ttf-dejavu-sans \
"
