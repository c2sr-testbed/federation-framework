FROM python:3.10-slim

WORKDIR /app

# Install Python dependencies
COPY server/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy only what you need
COPY server/server.py ./server.py
COPY common/ ./common/

# Declare all necessary environment variables
ENV TRAINED_MODELS_PATH=/app/models/trained \
    INCOMING_MODELS_PATH=/app/models/incoming \
    LOG_DIR=/app/logs \
    SESSION_FILE=/app/session/session_id.txt

# Default command to run the server
CMD ["python", "server.py"]
