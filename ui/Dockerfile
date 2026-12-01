# Local demo of the HMI in a browser. PyQt5 comes from Debian; the device uses the Yocto recipe.
FROM debian:trixie-slim
# Xvfb and x11vnc instead of Qt's vnc platform, which showed red and blue swapped in noVNC.
# The slim base ships no fonts and Qt needs one to draw any text.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3-pyqt5 fonts-dejavu-core xvfb x11vnc novnc websockify \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 2500 device \
    && useradd --uid 10001 --gid 2500 --create-home --shell /usr/sbin/nologin hmi \
    && mkdir -m 1777 /tmp/.X11-unix \
    && install -d -m 700 -o hmi -g device /home/hmi/.run
COPY device_ui /app/device_ui
COPY entry.sh /app/entry.sh
USER hmi
WORKDIR /app
ENV DISPLAY=:0 \
    QT_QPA_PLATFORM=xcb \
    XDG_RUNTIME_DIR=/home/hmi/.run \
    PYTHONUNBUFFERED=1
CMD ["sh", "/app/entry.sh"]
