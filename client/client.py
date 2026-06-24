# client.py
import os
import time
import socket
import logging
import re
from io import StringIO
import requests, io, zipfile
import numpy as np
import pandas as pd
import flwr as fl
import tensorflow as tf
import mlflow
from mlflow.tracking import MlflowClient
import mlflow.tensorflow
from mlflow.entities import Metric
import json
from common.custom_layer_loader import load_model_with_custom_objects
from custom_callbacks import CgroupCPUGPUMemFixedHz
from plot import stacked_metrics_plot_df

# --- CONFIGURATION ---
MLFLOW_TRACKING_URI = os.environ.get("MLFLOW_TRACKING_URI", "http://mlflow-service:5000")
EXPERIMENT_NAME = os.environ.get("MLFLOW_EXPERIMENT_NAME", "federated-anomaly-detection")
mlflow.set_tracking_uri(MLFLOW_TRACKING_URI)
mlflow.set_experiment(EXPERIMENT_NAME)
# mlflow.enable_system_metrics_logging()

gpus = tf.config.list_physical_devices("GPU")
print("TensorFlow GPUs detected:", gpus)
# tf.debugging.set_log_device_placement(True)

session_id = os.environ.get("SESSION_ID")
if not session_id:
    raise ValueError("SESSION_ID environment variable is not set.")

trained_base = os.environ.get("TRAINED_MODELS_PATH", "/app/models/trained")
incoming_path = os.environ.get("INCOMING_MODELS_PATH", "/app/models/incoming")
staging_path = os.environ.get("STAGING_MODEL_PATH", "/app/models/staging")
current_path = os.environ.get("CURRENT_MODEL_PATH", "/app/models/current")
model_filename = os.environ.get("MODEL_FILENAME", "incoming_init.keras")
session_path = os.path.join(trained_base, session_id)
os.makedirs(session_path, exist_ok=True)

client_id = socket.gethostname()
log_file = os.path.join(session_path, f"client_{client_id}.log")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(log_file), logging.StreamHandler()]
)
logging.info(f"Client {client_id} started with SESSION_ID: {session_id}")


def generate_random_training_data(NUM_SAMPLES=2000, SEQ_LENGTH=8, NUM_FEATURES=4):
    return np.random.rand(NUM_SAMPLES, SEQ_LENGTH, NUM_FEATURES).astype("float32")


def generate_single_input_example(template_data):

    sample_shape = template_data.shape[1:]
    input_shape = (1,) + sample_shape
    return np.random.rand(*input_shape).astype(template_data.dtype)


x_train = generate_random_training_data()
logging.info(f"Loaded {len(x_train)} training samples")

continue_training = os.environ.get("CONTINUE_TRAINING", "true").lower() == "true"
current_model_path = os.path.join(current_path, model_filename)
staging_model_name = os.environ.get("STAGING_MODEL_FILENAME", "latest_trained_model.keras")
staging_model_path = os.path.join(staging_path, staging_model_name)
incoming_model_path = os.path.join(incoming_path, model_filename)



mlflow_client = MlflowClient()


class EpochTimerCallback(tf.keras.callbacks.Callback):
    def __init__(self):
        super().__init__()
        self.epoch_start = None
        self.epoch_times = []

    def on_epoch_begin(self, epoch, logs=None):
        self.epoch_start = time.perf_counter()

    def on_epoch_end(self, epoch, logs=None):
        epoch_time = time.perf_counter() - self.epoch_start
        self.epoch_times.append(epoch_time)


# --- FLOWER CLIENT DEFINITION ---
class FlowerClient(fl.client.NumPyClient):
    def __init__(self):
        self.client_run_id = None  # To be created on first fit
        self.callbacks_to_fit = []
        self._local_model = None
        logging.info("FlowerClient instance initialized and ready for training")

    def _ensure_model_loaded(self, config):
        logging.info(f"Running ensure load model with config {config}")
        if self._local_model is not None:
            logging.info(f"Local model found.")
            return

        if config.get("model_uri"):
            uri = config["model_uri"]
            logging.info(f"Downloading model from MLflow URI: {uri}")
            downloaded = mlflow.tensorflow.load_model(uri)
            logging.info(f"Completed downloading model from MLflow.")
            downloaded.compile(optimizer='adam', loss='mse', metrics=['mae'])
            logging.info(f"Model Compiled.")
            self._local_model = downloaded
            logging.info("Lazy-loaded model for MLflow %s", uri)

        else:
            ##### Moded to pull from training api server instead
            # if os.path.exists(current_model_path):
            #     model_path = current_model_path
            #     logging.info(f"Loading model from current path: {model_path}")
            # elif continue_training and os.path.exists(staging_model_path):
            #     model_path = staging_model_path
            #     logging.info(f"Loading model from staging path: {model_path}")
            # else:
            #     model_path = incoming_model_path
            #     logging.info(f"Loading model from incoming path: {model_path}")
            #
            # if not os.path.exists(model_path):
            #     raise FileNotFoundError(f"[Client] Model file not found: {model_path}")
            try:
                logging.info("--- Entering Training API model loading path ---")

                model_area = config.get("model_area", "staging")
                training_api_url = os.environ.get("TRAINING_API_URL", "http://training-api")
                bundle_url = f"{training_api_url}/model?area={model_area}"

                logging.info(f"Step 1: Attempting to fetch model from URL: {bundle_url}")
                resp = requests.get(bundle_url, timeout=30)  # Added a timeout
                logging.info(f"Step 2: Received response with status code: {resp.status_code}")

                resp.raise_for_status()  # This will raise an error for 4xx or 5xx status codes
                logging.info("Step 3: Response status is OK (2xx).")

                mem_zip = io.BytesIO(resp.content)
                extract_dir = os.path.join("/app/models", model_area)
                os.makedirs(extract_dir, exist_ok=True)

                logging.info(f"Step 4: Extracting zip bundle to {extract_dir}")
                with zipfile.ZipFile(mem_zip) as zf:
                    zf.extractall(path=extract_dir)
                logging.info(f"Step 5: Extraction complete. Contents: {os.listdir(extract_dir)}")

                model_to_find = staging_model_name if model_area == 'staging' else model_filename
                model_path = os.path.join(extract_dir, model_to_find)
                if not os.path.exists(model_path):
                    logging.error(
                        f"FATAL: Model file '{model_filename}' not found in '{extract_dir}' after extraction.")
                    raise FileNotFoundError(f"[Client] Model file not found after extraction: {model_path}")

                logging.info(f"Step 6: Found model file at {model_path}. Loading model...")
                model = load_model_with_custom_objects(model_path)
                model.compile(optimizer='adam', loss='mse', metrics=['mae'])
                self._local_model = model
                logging.info("--- Successfully loaded model from Training API ---")

            except requests.exceptions.RequestException as e:
                logging.error(f"NETWORK ERROR: Failed to connect to the training API. Details: {e}", exc_info=True)
                raise
            except zipfile.BadZipFile as e:
                logging.error(f"ZIP FILE ERROR: The response from the API was not a valid zip file. Details: {e}",
                              exc_info=True)
                raise
            except Exception as e:
                logging.error(f"UNEXPECTED ERROR during model loading from API. Details: {e}", exc_info=True)
                raise

    def get_parameters(self, config):
        logging.info("Preparing to send current model parameters to server")
        return self._local_model.get_weights()

    def fit(self, parameters, config):
        try:
            # ---------- load model & set round config ----------
            self._ensure_model_loaded(config)
            self._local_model.set_weights(parameters)

            epochs = config["local_epochs"]
            batch_size = config["local_batch_size"]
            round_num = config.get("server_round", 0)
            parent_run_id = config.get("parent_run_id")
            logging.info(
                f"Starting local training round {round_num} with epochs={epochs}, batch_size={batch_size}, "
                f"parent_run_id={parent_run_id}"
            )

            base_rounds_dir = os.path.join(session_path, client_id, "rounds")
            round_dir = os.path.join(base_rounds_dir, f"round_{round_num}")
            os.makedirs(round_dir, exist_ok=True)

            # Create/remember the parent client run (once)
            if self.client_run_id is None:
                with mlflow.start_run(run_id=parent_run_id):
                    with mlflow.start_run(
                            run_name=f"client_{client_id}",
                            nested=True,
                            tags={"client_id": client_id},
                    ) as client_run:
                        self.client_run_id = client_run.info.run_id
                logging.info(
                    f"Created MLflow client run: {self.client_run_id} (parent: {parent_run_id})"
                )

            # ---------- callbacks ----------
            checkpoint_cb = tf.keras.callbacks.ModelCheckpoint(
                filepath=os.path.join(
                    round_dir, "epoch_weights",
                    f"client_{client_id}_round_{round_num}_epoch_{{epoch:02d}}.weights.h5"
                ),
                save_weights_only=True,
                save_freq="epoch",
            )

            best_model_dir = os.path.join(round_dir, "best_model")
            os.makedirs(best_model_dir, exist_ok=True)
            best_model_cb = tf.keras.callbacks.ModelCheckpoint(
                filepath=os.path.join(
                    best_model_dir, f"client_{client_id}_round_{round_num}_best_weights.weights.h5"
                ),
                save_weights_only=True,
                save_best_only=True,
                monitor="val_loss",
                mode="min",
            )

            system_cb = CgroupCPUGPUMemFixedHz(
                hz=float(os.environ.get("SYSTEM_SAMPLER_HZ", "4.0")),
                record_outside_epochs=True,
            )
            epoch_timer_cb = EpochTimerCallback()

            callbacks = [checkpoint_cb, best_model_cb, system_cb, epoch_timer_cb]

            # ---------- train ----------
            train_start = time.perf_counter()
            history = self._local_model.fit(
                x_train,
                x_train,
                epochs=epochs,
                batch_size=batch_size,
                validation_split=0.2,
                verbose=0,
                callbacks=callbacks,
            )
            total_train_time = time.perf_counter() - train_start
            logging.info(
                f"Completed round {round_num} training in {total_train_time:.2f}s; beginning artifact persistence"
            )

            last_metrics = {m: float(v[-1]) for m, v in history.history.items()}

            # ---------- persist round artifacts locally ----------
            weights_path = os.path.join(round_dir, f"round_{round_num}_weights.weights.h5")
            self._local_model.save_weights(weights_path)
            logging.info(f"Saved weight snapshot for round {round_num} to {weights_path}")

            full_model_path = os.path.join(round_dir, f"round_{round_num}_full_model.keras")
            self._local_model.save(full_model_path)
            logging.info(f"Saved full model for round {round_num} to {full_model_path}")

            history_path = os.path.join(round_dir, f"round_{round_num}_history.json")
            with open(history_path, "w") as f:
                json.dump({k: [float(x) for x in v] for k, v in history.history.items()}, f)
            logging.info(f"Persisted training history for round {round_num} to {history_path}")

            # ---------- build system dataframe & CSV/HTML ----------
            sys_df = system_cb.to_dataframe()
            csv_path, html_path = None, None
            if not sys_df.empty:
                if "mem_used_bytes" in sys_df.columns:
                    sys_df["dram_used_gb"] = sys_df["mem_used_bytes"] / (1024 ** 3)
                else:
                    sys_df["dram_used_gb"] = pd.Series([None] * len(sys_df), dtype="float64")

                if "gpu_mem_used_bytes" in sys_df.columns and sys_df["gpu_mem_used_bytes"].notna().any():
                    sys_df["vram_used_gb"] = sys_df["gpu_mem_used_bytes"] / (1024 ** 3)
                else:
                    sys_df["vram_used_gb"] = pd.Series([None] * len(sys_df), dtype="float64")

                csv_base = f"{client_id}_round_{round_num}_system"
                csv_path = os.path.join(round_dir, f"{csv_base}.csv")
                sys_df.to_csv(csv_path, index=False)
                logging.info(
                    f"Recorded system metrics for round {round_num} with {len(sys_df)} samples to {csv_path}"
                )

                if stacked_metrics_plot_df is not None:
                    try:
                        html_path = stacked_metrics_plot_df(
                            sys_df,
                            round_num=round_num,
                            out_dir=round_dir,
                            base_name=csv_base,
                            metrics_label="metrics",
                        )
                    except Exception as e:
                        logging.warning(f"Plot build failed (will still log CSV): {e}")

            # ---------- ONE nested round run: log EVERYTHING here ----------
            with mlflow.start_run(run_id=self.client_run_id):
                with mlflow.start_run(
                        run_name=f"client_{client_id}_round_{round_num}", nested=True
                ) as round_run:
                    # tags/params
                    mlflow.set_tag("client_id", client_id)
                    mlflow.log_param("round", round_num)
                    mlflow.log_param("epochs", epochs)
                    mlflow.log_param("batch_size", batch_size)

                    # system timeseries
                    if not sys_df.empty:
                        # for _, r in sys_df.iterrows():
                        #     step = int(r["global_step"]) if "global_step" in r and pd.notna(r["global_step"]) else None
                        #     if step is None:
                        #         continue
                        #
                        #     def _log_if_num(name, val):
                        #         try:
                        #             if val is not None and pd.notna(val) and np.isfinite(float(val)):
                        #                 mlflow.log_metric(name, float(val), step=step)
                        #         except Exception:
                        #             pass
                        #
                        #     _log_if_num("system/cpu_cores_used", r.get("cpu_cores_used"))
                        #     _log_if_num("system/gpu_util_pct", r.get("gpu_util_pct"))
                        #     _log_if_num("system/dram_gb", r.get("dram_used_gb"))
                        #     _log_if_num("system/vram_gb", r.get("vram_used_gb"))
                        #     _log_if_num("system/mem_util", r.get("mem_util"))
                        #     _log_if_num("system/gpu_mem_util", r.get("gpu_mem_util"))
                        #     _log_if_num("system/gpu_power_mw", r.get("gpu_power_mw"))

                        ##########################
                        # ---- per-epoch system metrics (compact) ----
                        # We expect columns: 'epoch', 'cpu_cores_used', 'gpu_util_pct', 'mem_util',
                        # 'dram_used_gb', 'vram_used_gb', 'gpu_power_mw', 'global_step', etc.

                        ############## Bulk write Test
                        # derive GB cols if needed
                        if "dram_used_gb" not in sys_df.columns and "mem_used_bytes" in sys_df.columns:
                            sys_df["dram_used_gb"] = sys_df["mem_used_bytes"] / (1024 ** 3)
                        if "vram_used_gb" not in sys_df.columns and "gpu_mem_used_bytes" in sys_df.columns:
                            sys_df["vram_used_gb"] = sys_df["gpu_mem_used_bytes"] / (1024 ** 3)

                        # choose a step column
                        if "global_step" in sys_df.columns and pd.to_numeric(sys_df["global_step"],
                                                                             errors="coerce").notna().any():
                            step_series = pd.to_numeric(sys_df["global_step"], errors="coerce")
                        elif "epoch" in sys_df.columns and pd.to_numeric(sys_df["epoch"],
                                                                         errors="coerce").notna().any():
                            step_series = pd.to_numeric(sys_df["epoch"], errors="coerce")
                        else:
                            step_series = pd.Series(range(len(sys_df)), index=sys_df.index, dtype="Int64")

                        # map df columns -> MLflow keys
                        key_map = {
                            "cpu_cores_used": "system/cpu_cores_used",
                            "gpu_util_pct": "system/gpu_util_pct",
                            "dram_used_gb": "system/dram_gb",
                            "vram_used_gb": "system/vram_gb",
                            "mem_util": "system/mem_util",
                            "gpu_mem_util": "system/gpu_mem_util",
                            "gpu_power_mw": "system/gpu_power_mw",
                        }

                        ts = int(time.time() * 1000)  # same timestamp for this batch
                        metrics_to_log = []

                        for i, r in sys_df.iterrows():
                            step = step_series.loc[i]
                            if pd.isna(step):
                                continue
                            step = int(step)
                            for col, ml_key in key_map.items():
                                if col in sys_df.columns:
                                    val = r[col]
                                    if val is not None and pd.notna(val):
                                        try:
                                            fval = float(val)
                                            if np.isfinite(fval):
                                                metrics_to_log.append(
                                                    Metric(key=ml_key, value=fval, timestamp=ts, step=step))
                                        except Exception:
                                            pass

                        # bulk insert (split to respect API limit of 1000 metrics per call)
                        for j in range(0, len(metrics_to_log), 1000):
                            mlflow_client.log_batch(run_id=round_run.info.run_id, metrics=metrics_to_log[j:j + 1000])

                        ##########################
                        if not sys_df.empty and "epoch" in sys_df.columns:
                            # Make sure epoch is integer so we can use it as the MLflow "step"
                            sys_df["epoch"] = pd.to_numeric(sys_df["epoch"], errors="coerce").astype("Int64")

                            per_epoch = sys_df.groupby("epoch").agg(
                                epoch_time_s=("dt", "sum"),  # if 'dt' is per-sample duration in seconds
                                cpu_cores_used_max=("cpu_cores_used", "max"),
                                gpu_util_pct_p95=("gpu_util_pct",
                                                  lambda s: pd.to_numeric(s, errors="coerce").dropna().quantile(
                                                      0.95) if len(
                                                      pd.to_numeric(s, errors="coerce").dropna()) else None),
                                gpu_util_pct_max=("gpu_util_pct", "max"),
                                mem_util_p95=("mem_util", lambda s: pd.to_numeric(s, errors="coerce").dropna().quantile(
                                    0.95) if len(pd.to_numeric(s, errors="coerce").dropna()) else None),
                                dram_gb_max=("dram_used_gb", "max"),
                                vram_gb_max=("vram_used_gb", "max"),
                                gpu_power_mw_mean=("gpu_power_mw", "mean"),
                            ).reset_index()

                            # Log one compact set per epoch
                            for _, row in per_epoch.iterrows():
                                if pd.isna(row["epoch"]):
                                    continue
                                step = int(row["epoch"])
                                metrics = {
                                    "system/epoch_time_s": row.get("epoch_time_s"),
                                    "system/cpu_cores_max": row.get("cpu_cores_used_max"),
                                    "system/gpu_util_p95": row.get("gpu_util_pct_p95"),
                                    "system/gpu_util_max": row.get("gpu_util_pct_max"),
                                    "system/mem_util_p95": row.get("mem_util_p95"),
                                    "system/dram_gb_max": row.get("dram_gb_max"),
                                    "system/vram_gb_max": row.get("vram_gb_max"),
                                    "system/gpu_power_mw_mean": row.get("gpu_power_mw_mean"),
                                }
                                # Drop Nones/NaNs before logging
                                metrics = {k: float(v) for k, v in metrics.items() if
                                           v is not None and pd.notna(v) and np.isfinite(v)}
                                if metrics:
                                    mlflow.log_metrics(metrics, step=step)
                        ######################



                        # per-round aggregates
                        def _q(series, q):
                            s = pd.to_numeric(series, errors="coerce").dropna()
                            return float(s.quantile(q)) if not s.empty else None

                        aggregates = {
                            "system/cpu_cores_used_p95": _q(sys_df.get("cpu_cores_used", []), 0.95),
                            "system/gpu_util_pct_p95": _q(sys_df.get("gpu_util_pct", []), 0.95),
                            "system/dram_gb_max": _q(sys_df.get("dram_used_gb", []), 1.00),
                            "system/vram_gb_max": _q(sys_df.get("vram_used_gb", []), 1.00),
                        }
                        for k, v in aggregates.items():
                            if v is not None and np.isfinite(v):
                                mlflow.log_metric(k, v, step=round_num)

                        # system artifacts
                        mlflow.log_artifact(csv_path, artifact_path=f"round_{round_num}/system")
                        if html_path and os.path.exists(html_path):
                            mlflow.log_artifact(html_path, artifact_path=f"round_{round_num}/system")

                    # model metrics (per-epoch)
                    # for epoch, epoch_time in enumerate(epoch_timer_cb.epoch_times):
                    #     mlflow.log_metric(f"system/round_{round_num}_epoch_time_s", epoch_time, step=epoch)
                    #
                    # for metric, values in history.history.items():
                    #     for epoch, value in enumerate(values):
                    #         mlflow.log_metric(f"epoch_{metric}", float(value), step=epoch)
                    #
                    # # last metrics + total train time as round-level points
                    # for metric, value in last_metrics.items():
                    #     mlflow.log_metric(f"round_{metric}", value, step=round_num)
                    # mlflow.log_metric("system/train_time_s", total_train_time, step=round_num)
                    ######################## Model Metrics
                    # --- BULK WRITE: epoch_timer, history per-epoch, and round-level metrics ---
                    ts = int(time.time() * 1000)
                    metrics_to_log = []

                    # 1) Per-epoch timing
                    for epoch, epoch_time in enumerate(epoch_timer_cb.epoch_times):
                        metrics_to_log.append(
                            Metric(key=f"system/round_{round_num}_epoch_time_s",
                                   value=float(epoch_time), timestamp=ts, step=int(epoch))
                        )

                    # 2) Keras History per-epoch metrics
                    for mname, values in history.history.items():
                        base_key = f"epoch_{mname}"
                        for epoch, v in enumerate(values):
                            metrics_to_log.append(
                                Metric(key=base_key, value=float(v), timestamp=ts, step=int(epoch))
                            )

                    # 3) Round-level last metrics + total train time
                    for mname, v in last_metrics.items():
                        metrics_to_log.append(
                            Metric(key=f"round_{mname}", value=float(v), timestamp=ts, step=int(round_num))
                        )
                    metrics_to_log.append(
                        Metric(key="system/train_time_s", value=float(total_train_time),
                               timestamp=ts, step=int(round_num))
                    )

                    # 4) Bulk insert (chunk to respect API limits)
                    if metrics_to_log:
                        MAX = 1000
                        for i in range(0, len(metrics_to_log), MAX):
                            mlflow_client.log_batch(
                                run_id=round_run.info.run_id,
                                metrics=metrics_to_log[i:i + MAX],
                                params=[],  # not needed here
                                tags=[],
                            )

                    #######################################
                    # round artifacts
                    mlflow.log_artifact(weights_path, artifact_path=f"round_{round_num}")
                    mlflow.log_artifact(full_model_path, artifact_path=f"round_{round_num}")
                    mlflow.log_artifact(history_path, artifact_path=f"round_{round_num}")

                    ew = os.path.join(round_dir, "epoch_weights")
                    if os.path.exists(ew) and os.listdir(ew):
                        mlflow.log_artifacts(ew, artifact_path=f"round_{round_num}/weights")

                    bm = os.path.join(round_dir, "best_model")
                    if os.path.exists(bm) and os.listdir(bm):
                        mlflow.log_artifacts(bm, artifact_path=f"round_{round_num}/best_model")
                        logging.info(f"Uploaded best-model artifacts for round {round_num} to MLflow")

            # Return to server
            logging.info(f"Round {round_num} complete; NOT returning updated weights to server")
            return self._local_model.get_weights(), len(x_train), {}

        except Exception as e:
            logging.error(f"FATAL error during client-side fit: {e}", exc_info=True)
            raise

    def evaluate(self, parameters, config):
        try:
            self._ensure_model_loaded(config)
            self._local_model.set_weights(parameters)
            batch_size = 32
            logging.info(
                f"Starting evaluation on {len(x_train)} samples with batch_size={batch_size}"
            )
            loss, mae = self._local_model.evaluate(x_train, x_train, batch_size=batch_size, verbose=0)
            logging.info(f"Evaluation — loss: {loss:.4f}, mae: {mae:.4f}")
            return loss, len(x_train), {"mae": mae}
        except Exception as e:
            logging.error(f"Failed to evaluate model: {e}")
            raise


# --- RUN FLOWER CLIENT ---
server_address = os.environ.get("SERVER_ADDRESS", "flower-server:8080")
max_retries = int(os.environ.get("MAX_CONNECTION_RETRIES", "5"))
retry_delay = int(os.environ.get("CONNECTION_RETRY_DELAY", "10"))

for retry in range(max_retries):
    try:
        logging.info(f"Attempting to connect to server at {server_address} (attempt {retry + 1}/{max_retries})")
        fl.client.start_numpy_client(server_address=server_address, client=FlowerClient())
        # fl.client.start_client(
        #     server_address=server_address,
        #     client=FlowerClient().to_client()
        # )
        logging.info("Finished client session and disconnected from server")
        break
    except Exception as e:
        if retry < max_retries - 1:
            logging.warning(f"Failed to connect to server: {e}. Retrying in {retry_delay} seconds...")
            time.sleep(retry_delay)
        else:
            logging.error(f"Failed to connect to server after {max_retries} attempts: {e}")
            raise