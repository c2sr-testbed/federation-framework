FROM ghcr.io/ar-ramchandra/tf-jetson-full-base:2.17.0-full

WORKDIR /app

COPY client/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY client/*.py ./
COPY common/ ./common/

ENV TRAINED_MODELS_PATH=/app/models/trained \
    INCOMING_MODELS_PATH=/app/models/incoming \
    DATA_DIR=/app/data \
    LOG_DIR=/app/logs \
    SESSION_FILE=/app/session/session_id.txt \
    SERVER_ADDRESS=flower-server:8080

# folders will be created by Kubernetes volume mounts,
# but we make them here so it works standalone too (local docker testing)
RUN mkdir -p /app/models/trained \
    && mkdir -p /app/models/incoming \
    && mkdir -p /app/data \
    && mkdir -p /app/logs \
    && mkdir -p /app/session

# Run the client
CMD ["python3", "client.py"]
