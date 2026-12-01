FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY device_control device_control
RUN useradd --system app && mkdir /data && chown app /data
USER app
ENV DB_PATH=/data/control.db
EXPOSE 8000
CMD ["uvicorn", "device_control.app:from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
