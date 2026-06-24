import os
import logging
import shutil
from datetime import datetime
import flwr as fl
import numpy as np
import re
from io import StringIO
import tensorflow as tf
import mlflow
import time
from common.custom_layer_loader import load_model_with_custom_objects


MLFLOW_TRACKING_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://mlflow-service:5000")
EXPERIMENT_NAME = os.environ.get("MLFLOW_EXPERIMENT_NAME", "federated-anomaly-detection")
mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
mlflow.set_experiment(EXPERIMENT_NAME)

DEFAULT_LOCAL_EPOCHS = 10
DEFAULT_LOCAL_BATCH_SIZE = 32
DEFAULT_ROUNDS = 3

# == Configs ==
# def fit_config(server_round: int):
#     return {
#         "server_round": server_round,
#         "local_epochs": 10,
#         "local_batch_size": 32,
#         "parent_run_id": self.parent_run_id
#     }

def evaluate_config(server_round: int):
    return {"server_round": server_round}



# === Utility functions for safe file operations ===
def cleanup_directory_safely(directory_path, description="directory"):
    """Safely cleanup a directory with proper error handling and verification"""
    if not os.path.exists(directory_path):
        logging.info(f"{description} doesn't exist, nothing to clean: {directory_path}")
        return True

    try:
        shutil.rmtree(directory_path)
        os.makedirs(directory_path, exist_ok=True)  # Recreate empty directory
        logging.info(f"Successfully cleaned {description}: {directory_path}")
        return True
    except Exception as e:
        logging.error(f"Failed to clean {description} {directory_path}: {e}")
        return False

def copy_layers_if_exist(source_path, dest_path, description=""):
    """Copy layers directory only if it exists"""
    source_layers = os.path.join(source_path, "layers")
    dest_layers = os.path.join(dest_path, "layers")

    if os.path.exists(source_layers):
        try:
            if os.path.exists(dest_layers):
                shutil.rmtree(dest_layers)
            shutil.copytree(source_layers, dest_layers)
            logging.info(f"Copied layers {description}: {source_layers} -> {dest_layers}")
            return True
        except Exception as e:
            logging.error(f"Failed to copy layers {description}: {e}")
            return False
    else:
        logging.info(f"No layers directory found at {source_layers}, skipping layer copy {description}")
        return True  # Not an error condition

# === Load or create session ID ===
session_id = os.environ.get("SESSION_ID")
if not session_id:
    # Error out if SESSION_ID environment variable is not set
    raise ValueError("SESSION_ID environment variable is not set. Please ensure it is provided via ConfigMap.")

# === Define paths ===
trained_base = os.environ.get("TRAINED_MODELS_PATH", "/app/models/trained")
incoming_path = os.environ.get("INCOMING_MODELS_PATH", "/app/models/incoming")
staging_path = os.environ.get("STAGING_MODEL_PATH", "/app/models/staging")
current_path = os.environ.get("CURRENT_MODEL_PATH", "/app/models/current")
model_filename = os.environ.get("MODEL_FILENAME", "incoming_init.keras")
session_path = os.path.join(trained_base, session_id)
os.makedirs(session_path, exist_ok=True)
os.makedirs(staging_path, exist_ok=True)
os.makedirs(current_path, exist_ok=True)

# === Set up logging ===
log_file = os.path.join(session_path, "server.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(log_file),
        logging.StreamHandler()
    ]
)
logging.info(f"Started Flower server with SESSION_ID: {session_id}")

# === Load model ===
# Check if we should continue training from the last model
continue_training = os.environ.get("CONTINUE_TRAINING", "true").lower() == "true"

# First try to load from staging if continuing training
# Allow overriding the staging model filename through environment variable
staging_model_name = os.environ.get("STAGING_MODEL_FILENAME", "latest_trained_model.keras")
staging_model_path = os.path.join(staging_path, staging_model_name)
incoming_model_path = os.path.join(incoming_path, model_filename)

if continue_training and os.path.exists(staging_model_path):
    # Load from staging and move to current
    model_area = 'staging'
    logging.info(f"Loading model from staging: {staging_model_path}")
    model_path = staging_model_path

    # Load model with custom objects support
    model = load_model_with_custom_objects(model_path)

    # Copy model and layers to current path
    current_model_path = os.path.join(current_path, model_filename)
    logging.info(f"Moving model from staging to current: {current_model_path}")
    model.save(current_model_path)

    # Copy layers directory if it exists using safe function
    copy_layers_if_exist(staging_path, current_path, "from staging to current")

    # Clear staging after moving to current using safe cleanup
    cleanup_directory_safely(staging_path, "staging directory")
else:
    model_area = 'incoming'
    # Load from incoming and copy to current
    if not os.path.exists(incoming_model_path):
        raise FileNotFoundError(f"[Server] Model file not found: {incoming_model_path}")

    logging.info(f"Loading initial model from incoming: {incoming_model_path}")
    model_path = incoming_model_path

    # Load model with custom objects support
    model = load_model_with_custom_objects(model_path)

    # Copy model and layers to current path
    current_model_path = os.path.join(current_path, model_filename)
    logging.info(f"Copying model from incoming to current: {current_model_path}")
    model.save(current_model_path)

    # Copy layers directory if it exists using safe function
    copy_layers_if_exist(incoming_path, current_path, "from incoming to current")

# From this point, we'll work with the model in current_path
model_path = current_model_path


# === Define strategy with save on each round ===
class SaveModelStrategy(fl.server.strategy.FedAvg):
    def __init__(self, model, parent_run_id, model_uri, model_area):
        self.model = model
        self.parent_run_id = parent_run_id
        self.model_uri = ""
        self.model_area = model_area
        num_clients = int(os.environ.get("MIN_CLIENTS", "2"))
        self.required_clients = num_clients
        self.client_wait_timeout = float(os.environ.get("CLIENT_WAIT_TIMEOUT_SECONDS", "0"))
        self.client_wait_interval = float(os.environ.get("CLIENT_WAIT_POLL_SECONDS", "5"))
        super().__init__(
            initial_parameters=fl.common.ndarrays_to_parameters(model.get_weights()),
            # initial_parameters=None,
            # on_fit_config_fn = self.configure_fit,
            # on_evaluate_config_fn = evaluate_config,
            # Forcing single client
            min_available_clients=num_clients,
            min_fit_clients=num_clients,
            min_evaluate_clients=num_clients,
            fraction_fit=1.0,
            fraction_evaluate=1.0,
            accept_failures=False,

        )


    def configure_fit(self, server_round, parameters, client_manager):
        # Ensure the required number of clients are available before sampling
        required = self.required_clients
        if required > 0:
            start_wait = time.perf_counter()
            while client_manager.num_available() < required:
                elapsed = time.perf_counter() - start_wait
                if self.client_wait_timeout and elapsed >= self.client_wait_timeout:
                    logging.warning(
                        "[Server] Waited %.2fs for %d clients but only %d available; proceeding anyway",
                        elapsed,
                        required,
                        client_manager.num_available(),
                    )
                    break

                logging.info(
                    "[Server] Waiting for clients: %d available of required %d (round %d)",
                    client_manager.num_available(),
                    required,
                    server_round,
                )
                time.sleep(self.client_wait_interval)

        config = {
            "server_round": server_round,
            "local_epochs": int(os.environ.get("LOCAL_EPOCHS", f"{DEFAULT_LOCAL_EPOCHS}")),
            "local_batch_size": int(os.environ.get("LOCAL_BATCH_SIZE", f"{DEFAULT_LOCAL_BATCH_SIZE}")),
            "parent_run_id": self.parent_run_id,
            "last_round": server_round == num_rounds,
            "model_uri": self.model_uri,
            "model_area": self.model_area
        }
        fit_ins = fl.common.FitIns(parameters, config)
        clients = super().configure_fit(server_round, parameters, client_manager)
        return [(client, fit_ins) for client, _ in clients]

    # def configure_evaluate(self, server_round, parameters, client_manager):
    #     config = {
    #         "server_round": server_round,
    #         "parent_run_id": self.parent_run_id,
    #         "model_uri": self.model_uri,
    #         "model_area": self.model_area,
    #     }
    #     eval_ins = fl.common.EvaluateIns(parameters, config)
    #     # send to every client
    #     return [(c, eval_ins) for c in client_manager.all().values()]

    def aggregate_fit(self, server_round, results, failures):
        try:
            round_start = time.perf_counter()
            # Call the default FedAvg implementation to aggregate results
            aggregated_params, metrics = super().aggregate_fit(server_round, results, failures)
            round_end = time.perf_counter()
            round_duration = round_end - round_start
            logging.info(f"Round {server_round}: duration {round_duration} seconds")
            mlflow.log_metric("round_duration_seconds", round_duration, step=server_round)
            num_clients = len(results)
            num_failures = len(failures)
            mlflow.log_metric("num_clients", num_clients, step=server_round)
            mlflow.log_metric("client_failures", num_failures, step=server_round)
            # Log if there were any client failures in this round
            if failures:
                logging.warning(f"[Server] Round {server_round} had {len(failures)} failure(s)")

            # If aggregation was successful, update and save the model
            if aggregated_params:
                weights = fl.common.parameters_to_ndarrays(aggregated_params)
                self.model.set_weights(weights)

                weights_path = os.path.join(session_path, f"session_{session_id}-round-{server_round}aggregated.weights.h5")
                self.model.save_weights(weights_path)
                mlflow.log_artifact(weights_path, artifact_path=f"aggregated_weights/round_{server_round}")

                # TODO: Check with LV is model saving required ?
                round_path = os.path.join(session_path, f"global_model_round_{server_round}.keras")
                self.model.save(round_path)
                logging.info(f"[Server] Saved model for round {server_round} to: {round_path}")

            else:
                logging.warning(f"[Server] No aggregated parameters returned for round {server_round}")

            return aggregated_params, metrics
        except Exception as e:
            logging.error(f"[Server] Exception encountered while saving model: {e}")
            raise


# === Start server ===
num_rounds = int(os.environ.get("NUM_ROUNDS", 5))

def get_model_stats(model):
    def extract_param_info(summary_str, param_type="Total"):
        # param_type should be "Total", "Trainable", "Non-trainable"
        pattern = rf"{param_type} params:\s+([\d,]+)\s+\(([\d\.,]+)\s*([KM]B|B)\)"
        match = re.search(pattern, summary_str)
        if match:
            count = int(match.group(1).replace(",", ""))
            size = match.group(2) + " " + match.group(3)
            return count, size
        else:
            return "NA", "NA"

    stream = StringIO()
    model.summary(print_fn=lambda x: stream.write(x + "\n"))
    summary_str = stream.getvalue()
    total_params, total_size = extract_param_info(summary_str, "Total")
    trainable_params, trainable_size = extract_param_info(summary_str, "Trainable")
    non_trainable_params, non_trainable_size = extract_param_info(summary_str, "Non-trainable")
    num_layers = len(model.layers)
    return {
        "total_params": total_params,
        "total_params_size": total_size,
        "trainable_params": trainable_params,
        "trainable_params_size": trainable_size,
        "non_trainable_params": non_trainable_params,
        "non_trainable_params_size": non_trainable_size,
        "num_layers": num_layers,
        "model_summary": summary_str
    }

with mlflow.start_run(run_name=f"session_{session_id}") as run:
    parent_run_id = run.info.run_id
    logging.info(f"Started MLflow parent run with ID: {parent_run_id}")

    mlflow.log_param("num_rounds", num_rounds)
    mlflow.log_param("continue_training", continue_training)
    mlflow.log_param("local_epochs", int(os.environ.get("LOCAL_EPOCHS", f"{DEFAULT_LOCAL_EPOCHS}")))
    mlflow.log_param("local_batch_size", os.environ.get("LOCAL_BATCH_SIZE"))
    logging.info("Logging base model architecture to MLflow Model Registry...")
    for model_param_key, model_param_value in get_model_stats(model).items():
        mlflow.log_param(model_param_key, model_param_value)

    # TODO: Mandate a sample input for the model
    artifact_path = "base_model_architecture_from_server"
    input_example = np.random.rand(1, 8, 4).astype("float32")
    model_paths = ["models/current/layers/layers.py"]
    mlflow.tensorflow.log_model(
        model=model,
        artifact_path=artifact_path,
        code_paths=model_paths,
        registered_model_name="base_model_architecture_from_server",
        input_example=input_example,
        # keras_model_kwargs={"save_format": "h5"}
    )
    model_uri = f"runs:/{parent_run_id}/{artifact_path}"
    logging.info(f"Published model at: {model_uri}")

    # Needs to make a decissionmodel_uri or model_area
    strategy = SaveModelStrategy(model, parent_run_id=parent_run_id, model_uri=model_uri, model_area=model_area)
    session_start_time = time.perf_counter()
    try:
        grpc_option_env_map = {
            "GRPC_KEEPALIVE_TIME_MS": "grpc.keepalive_time_ms",
            "GRPC_KEEPALIVE_TIMEOUT_MS": "grpc.keepalive_timeout_ms",
            "GRPC_HTTP2_MIN_RECV_PING_INTERVAL_WITHOUT_DATA_MS": "grpc.http2.min_ping_interval_without_data_ms",
            "GRPC_HTTP2_MAX_PINGS_WITHOUT_DATA": "grpc.http2.max_pings_without_data",
            "GRPC_KEEPALIVE_PERMIT_WITHOUT_CALLS": "grpc.keepalive_permit_without_calls",
        }
        grpc_server_options = []
        for env_name, option_key in grpc_option_env_map.items():
            value = os.environ.get(env_name)
            if value is None or value == "":
                continue
            try:
                grpc_server_options.append((option_key, int(value)))
            except ValueError:
                logging.warning(
                    "Invalid integer for %s (value=%s); skipping gRPC option %s",
                    env_name,
                    value,
                    option_key,
                )

        if os.environ.get("GRPC_KEEPALIVE_ENABLE_DEFAULTS", "true").lower() == "true":
            defaults = [
                ("grpc.keepalive_time_ms", 120_000),
                ("grpc.keepalive_timeout_ms", 60_000),
                ("grpc.http2.max_pings_without_data", 0),
                ("grpc.keepalive_permit_without_calls", 1),
            ]
            existing_keys = {key for key, _ in grpc_server_options}
            for key, val in defaults:
                if key not in existing_keys:
                    grpc_server_options.append((key, val))
                    existing_keys.add(key)

        start_kwargs = dict(
            server_address="0.0.0.0:8080",
            config=fl.server.ServerConfig(num_rounds=num_rounds),
            strategy=strategy,
        )

        if grpc_server_options:
            logging.info("Using gRPC server options: %s", grpc_server_options)
            start_kwargs["grpc_server_options"] = grpc_server_options

        try:
            fl.server.start_server(**start_kwargs)
        except TypeError as err:
            if "grpc_server_options" in start_kwargs:
                logging.warning(
                    "grpc_server_options not supported by this Flower version (%s); retrying without",
                    err,
                )
                start_kwargs.pop("grpc_server_options", None)
                fl.server.start_server(**start_kwargs)
            else:
                raise
    except Exception as e:
        logging.error(f"Error in Flower server: {e}")
        raise
    finally:
        session_end_time = time.perf_counter()
        duration_seconds = session_end_time - session_start_time
        logging.info(f"Total session duration: {duration_seconds:.2f} seconds")
        mlflow.log_metric("session_duration", duration_seconds)

# === Save final model ===
final_path = os.path.join(session_path, "global_model_final.keras")
model.save(final_path)
logging.info(f"Saved final model to: {final_path}")

# Save to staging for next training session with a fixed name
# Use the same staging model name that was defined earlier
staging_final_path = os.path.join(staging_path, staging_model_name)
model.save(staging_final_path)
logging.info(f"Saved final model to staging: {staging_final_path}")

# Copy layers to staging if they exist in current using safe function
copy_layers_if_exist(current_path, staging_path, "from current to staging")
# Clear current directory after training is complete using safe cleanup
cleanup_directory_safely(current_path, "current directory")

# Auto-scale down deployments if AUTO_SCALE_DOWN is enabled
auto_scale_down = os.environ.get("AUTO_SCALE_DOWN", "false").lower() == "true"
if auto_scale_down:
    try:
        import kubernetes
        from kubernetes import client, config

        logging.info("Auto-scale down is enabled. Scaling down deployments...")

        try:
            config.load_incluster_config()
            logging.info("Loaded in-cluster Kubernetes configuration")

            api = client.AppsV1Api()

            # Scale down server deployment
            api.patch_namespaced_deployment_scale(
                name='flower-server',
                namespace='default',
                body={'spec': {'replicas': 0}}
            )
            logging.info("Scaled down server deployment")

            # Scale down client deployment
            api.patch_namespaced_deployment_scale(
                name='flower-client',
                namespace='default',
                body={'spec': {'replicas': 0}}
            )
            logging.info("Scaled down client deployment")

        except Exception as e:
            logging.error(f"Error scaling down deployments: {e}")

    except ImportError:
        logging.warning("Kubernetes client not available. Skipping auto-scale down.")
