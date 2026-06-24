FROM python:3.10-slim

WORKDIR /app

COPY setup/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY setup/init-autoencoder.py /app/init-autoencoder.py
COPY setup/download_mnist.py /app/download_mnist.py

ENTRYPOINT ["python", "/app/init-autoencoder.py"]