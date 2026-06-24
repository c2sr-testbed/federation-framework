FROM python:3.9-slim

WORKDIR /app

COPY training-api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY training-api/app.py .

EXPOSE 8000

CMD ["gunicorn", "--workers", "3", "--bind", "0.0.0.0:8000", "--timeout", "300", "app:app"]
