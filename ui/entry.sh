#!/bin/sh
set -eu
# A restarted container keeps /tmp, and a stale lock stops Xvfb.
rm -f /tmp/.X0-lock /tmp/.X11-unix/X0
Xvfb :0 -screen 0 800x600x24 -nolisten tcp &
tries=0
until [ -S /tmp/.X11-unix/X0 ]; do
    tries=$((tries + 1))
    [ "$tries" -lt 100 ] || { echo "Xvfb did not start" >&2; exit 1; }
    sleep 0.1
done
# No VNC password: it listens on loopback only and compose publishes noVNC on localhost.
x11vnc -display :0 -localhost -rfbport 5900 -forever -shared -nopw -quiet &
websockify --web /usr/share/novnc 6080 127.0.0.1:5900 &
exec python3 -m device_ui
