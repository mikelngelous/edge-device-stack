FROM python:3.13-slim
RUN pip install --no-cache-dir paho-mqtt==2.1.0
COPY agent/device_agent /app/device_agent
COPY simulator /app/simulator
COPY config/sensors.json /etc/device-agent/sensors.json
RUN groupadd --gid 2500 device \
    && groupadd --gid 2501 device-data \
    && useradd --uid 10000 --gid 2500 --groups device-data --no-create-home app \
    && mkdir /var/lib/device-agent /run/device-agent \
    && chown app:device /var/lib/device-agent /run/device-agent \
    && chmod 0711 /run/device-agent
USER app
WORKDIR /app
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "device_agent"]
