#!/bin/sh
set -eu
mkdir -p /tmp/broker
mosquitto_passwd -b -c /tmp/broker/passwd "$DEVICE_ID" "$MQTT_DEVICE_PASSWORD"
mosquitto_passwd -b /tmp/broker/passwd control "$MQTT_CONTROL_PASSWORD"
# More devices as "ID:password,ID:password". The ACL already limits each one to its own topics.
for entry in $(echo "${EXTRA_DEVICES:-}" | tr ',' ' '); do
    mosquitto_passwd -b /tmp/broker/passwd "${entry%%:*}" "${entry#*:}"
done
cp /mosquitto/config/acl /tmp/broker/acl
# Mosquitto drops to its own user and refuses files readable by others.
chown -R mosquitto:mosquitto /tmp/broker /mosquitto/data
chmod 700 /tmp/broker/passwd /tmp/broker/acl
exec mosquitto -c /mosquitto/config/mosquitto.conf
