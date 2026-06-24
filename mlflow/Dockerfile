# Use the official MLflow image as the starting point
FROM ghcr.io/mlflow/mlflow:v3.1.4



# Install the PostgreSQL database driver
# This is required for MLflow to communicate with the PostgreSQL backend store.
RUN pip install psycopg2-binary
RUN pip install boto3


# Install the optional 'auth' dependencies
RUN pip install "mlflow[auth]"