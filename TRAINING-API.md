# Training API Documentation

## Overview
The Training API is a Flask application that orchestrates federated learning (FL) sessions by coordinating model storage, Kubernetes Jobs/CronJobs, and AWS S3. It exposes REST endpoints that let operators upload models, control training lifecycles, and inspect status without manually interacting with the cluster.

The service expects to run inside (or with network access to) a Kubernetes cluster that already hosts the Flower server/clients as CronJobs and that provides a persistent volume claim (PVC) named `workspace-storage-pvc` for model storage.

## Deployment & Access Assumptions
- The API runs inside Kubernetes and uses in-cluster credentials (`config.load_incluster_config`). If that fails it falls back to the local kubeconfig for testing.
- The cluster must contain CronJobs named `flower-server` and `flower-client`. The API clones their job templates to start real Jobs.
- Nodes intended to run Flower clients must be labeled `group=agx`; the API creates a client Job per node with that label.
- Persistent model storage lives at `/app/models/models` inside the pod, typically backed by the `workspace-storage-pvc` PVC.
- AWS credentials (key, secret, region) and an S3 bucket name must be available via environment variables when using S3-backed endpoints.

## Authentication
No authentication or authorization is enforced by the Training API code itself. If the API is exposed beyond trusted networks, put it behind an authenticating proxy, ingress controller, or service mesh policy.

## Response Conventions
- Success responses are JSON objects containing at least a `status` field (`success`, `started`, or `stopped` depending on context).
- Errors return JSON with `status: "error"` and an explanatory `message`; HTTP status codes are 4xx/5xx as appropriate.

## Model Storage Areas
The PVC is organized into logical areas:
- `incoming/` – default location for models when `continue_training` is `false`.
- `staging/` – default location for models when `continue_training` is `true`.
- `current/` – populated by the training workflow with the model actively being served.
Each area also contains an optional `layers/` subdirectory for custom Keras layer files.

## Endpoints at a Glance
| Method | Path | Description | Request Body |
| --- | --- | --- | --- |
| GET | `/health` | Liveness probe | none |
| POST | `/models/upload-direct` | Upload model/layers directly to PVC | `multipart/form-data`
| POST | `/models/upload` | Upload model/layers via S3 then load to PVC | `multipart/form-data`
| GET | `/models/s3` | List models stored in S3 | query string |
| POST | `/models/staging/clear` | Delete all files from staging area | none |
| POST | `/models/incoming/clear` | Delete all files from incoming area | none |
| POST | `/models/staging/load` | Copy a model from S3 into staging | JSON |
| POST | `/models/incoming/load` | Copy a model from S3 into incoming | JSON |
| POST | `/start` | Start a federated training session | JSON |
| POST | `/stop` | Stop all active training Jobs | none |
| POST | `/restart` | Stop current session then start a new one | JSON (optional) |
| POST | `/reset` | Delete CronJobs/Jobs/ConfigMap; optionally clear staging | JSON (optional) |
| GET | `/status` | Aggregate server/client job status | none |
| GET | `/model` | Download a zipped model directory | query string |

## Endpoint Reference

### GET `/health`
**Purpose**: Lightweight readiness/liveness check.

**Request**: no parameters.

**Response**:
```json
{ "status": "healthy" }
```

**Notes**: Useful for Kubernetes health probes.

---

### POST `/models/upload-direct`
**Purpose**: Accepts model and optional layer files and copies them straight into the PVC without touching S3.

**Body** (`multipart/form-data`):
- `model` *(required)* – Keras model file.
- `layers` *(optional, repeatable)* – Custom layer `.py` files.
- `researcher` *(optional)* – Metadata, stored only in logs (default `"unknown"`).
- `target` *(optional)* – `incoming` (default) or `staging`.
- `model_filename` *(optional)* – Destination filename; defaults to `incoming_init.keras` or `latest_trained_model.keras` based on `target`.
- `timestamp` *(optional)* – Used for temporary file names; defaults to current timestamp.

**Behavior**:
1. Saves uploads to `/tmp/uploads` inside the pod.
2. Creates a short-lived Kubernetes Job (`busybox` image) that copies files from the host path into the PVC subdirectory.
3. Returns immediately after Job creation; the Job handles actual copying.

**Success Response** (200): includes `job_name`, destination paths, and the recorded layer filenames.

**curl example**:
```bash
curl -X POST http://API_HOST/models/upload-direct \
  -F "model=@model.keras" \
  -F "layers=@layers/custom_layer.py" \
  -F "target=staging"
```

**Failure Modes**:
- Missing `model` file → HTTP 400.
- Invalid `target` value → HTTP 400.
- Kubernetes API failure → HTTP 500 with details.

---

### POST `/models/upload`
**Purpose**: Uploads model/layer files to S3 and then schedules a Job to download them into the PVC.

**Body** (`multipart/form-data`):
- Same fields as `/models/upload-direct`.

**Behavior**:
1. Saves files to `/tmp/model-uploads`.
2. Uploads them to `s3://S3_BUCKET_NAME/models/{researcher}/…` (timestamped).
3. Removes local temp files.
4. Creates an `amazon/aws-cli` Job that downloads the artifacts into `incoming/` or `staging/`.

**Success Response** (200):
```json
{
  "status": "success",
  "message": "Model and 0 layer files uploaded and being loaded to staging area",
  "job_name": "load-staging-20240520-120000",
  "s3_bucket": "example-bucket",
  "model_s3_key": "models/researcher/20240520-120000-model.keras",
  "layer_s3_keys": [],
  "destination": "staging/latest_trained_model.keras",
  "layers_destination": "staging/layers/"
}
```

**curl example**:
```bash
curl -X POST http://API_HOST/models/upload \
  -F "model=@model.keras" \
  -F "researcher=alice" \
  -F "target=incoming"
```

**Notes**:
- Requires valid AWS credentials and bucket configuration via environment variables.
- The Job inherits AWS credentials through injected env vars.

---

### GET `/models/s3`
**Purpose**: Enumerate `.keras` objects in an S3 bucket.

**Query Parameters**:
- `bucket` *(optional)* – Overrides `S3_BUCKET_NAME`.
- `prefix` *(optional)* – Defaults to `models/`.

**Response**:
```json
{
  "bucket": "example-bucket",
  "prefix": "models/",
  "models": [
    {
      "key": "models/alice/20240520-120000-model.keras",
      "size": 12345678,
      "last_modified": "2024-05-20 12:00:00"
    }
  ]
}
```

**Errors**: Failures to contact S3 return an empty list with HTTP 200; severe errors are logged.

---

### POST `/models/staging/clear`
**Purpose**: Delete all files under the staging directory in the PVC.

**Body**: none.

**Behavior**: Launches a `busybox` Job that runs `rm -rf /app/models/staging/*` inside the mounted PVC. The Job name embeds a timestamp (e.g., `clear-staging-20240520-120000`).

**Response**: Returns `job_name` when the cleanup Job is created.

**Notes**: Use when transitioning between researchers but keep the CronJobs intact.

---

### POST `/models/incoming/clear`
Identical to the staging clear endpoint but targets `/app/models/incoming/*`.

---

### POST `/models/staging/load`
**Purpose**: Copy a specific S3 object into the staging area.

**Body** (`application/json`):
- `s3_key` *(required)* – Object key under the bucket.
- `bucket` *(optional)* – Overrides default bucket.
- `model_filename` *(optional)* – Destination filename (default `latest_trained_model.keras`).

**Behavior**: Schedules an `amazon/aws-cli` Job that copies the requested object into `/app/models/staging/{model_filename}`.

**Success Response**: Includes `job_name`, source, and destination.

**curl example**:
```bash
curl -X POST http://API_HOST/models/staging/load \
  -H "Content-Type: application/json" \
  -d '{"s3_key": "models/alice/model.keras"}'
```

**Errors**: Missing `s3_key` → HTTP 400.

---

### POST `/models/incoming/load`
Same contract as `/models/staging/load` but deposits into the `incoming/` area (default filename `incoming_init.keras`).

---

### POST `/start`
**Purpose**: Begin a new training session by instantiating Flower server/client Jobs.

**Body** (`application/json`, all fields optional):
- `continue_training` – String flag (`"true"`/`"false"`) that determines whether training resumes from staging (`true`) or starts fresh from incoming (`false`).
- `staging_model_filename` – Filename located under `staging/` to load when continuing (default `latest_trained_model.keras`).
- `session_id` – Overrides the generated timestamp-based session identifier.

**Behavior**:
1. Recreates the `fl-session-config` ConfigMap with the session metadata.
2. Reads the `flower-server` CronJob and creates a one-off Job named `flower-server-{session_id}`.
3. Waits for the server pod to report ready (polls Kubernetes; retry count and interval come from environment variables).
4. Reads the `flower-client` CronJob, discovers all nodes labeled `group=agx`, and creates a client Job per node, pinning each Job to its node (`spec.node_name`).

**Success Response**:
```json
{
  "status": "started",
  "session_id": "20240520-120500",
  "continue_training": "true",
  "staging_model_filename": "latest_trained_model.keras",
  "server_job": "flower-server-20240520-120500",
  "client_jobs": ["flower-client-0-20240520-120500-node123"]
}
```

**Notes**:
- Ensure the CronJobs exist before calling `/start`.
- The readiness loop continues even if the server never becomes ready; after exhausting retries the API proceeds with client creation and logs a warning.

---

### POST `/stop`
**Purpose**: Terminate all active Flower server/client Jobs.

**Body**: none.

**Behavior**:
1. Reads the current session ID from the `fl-session-config` ConfigMap (fallback `unknown`).
2. Lists Jobs labeled `app=flower-server` and `app=flower-client` and deletes them with background propagation.

**Success Response**: `{ "status": "stopped", "session_id": "20240520-120500" }`.

**Failure Modes**: Kubernetes API errors produce HTTP 500 responses.

---

### POST `/restart`
**Purpose**: Convenience endpoint to stop any running session and immediately start a new one.

**Body** (`application/json`, optional):
- `continue_training` – Overrides the existing value.
- `staging_model_filename` – Overrides the existing value.

**Behavior**:
1. Reads existing config for defaults.
2. Calls `stop_training()`.
3. Calls `start_training()` within an internal request context using the merged parameters.

**Notes**: If stop fails, the restart call returns the stop error.

---

### POST `/reset`
**Purpose**: Fully tear down the Flower deployment so it can be redeployed cleanly.

**Body** (`application/json`, optional):
- `clear_staging` *(bool)* – If true, invokes `/models/staging/clear` as part of the reset.

**Behavior**:
1. Deletes all Jobs labeled `app=flower-server`/`app=flower-client` (ignoring 404s).
2. Deletes the `flower-server` and `flower-client` CronJobs.
3. Deletes the `fl-session-config` ConfigMap.
4. Optionally clears the staging directory.

**Response**: Reports whether staging was cleared and reminds operators to redeploy the CronJobs (e.g., via `deploy-flower-server.sh`/`deploy-flower-client.sh`).

**Caution**: After a reset you must redeploy the CronJobs before calling `/start` again.

---

### GET `/status`
**Purpose**: Aggregate live information about Flower server/client Jobs and the current session metadata.

**Response**:
```json
{
  "server_jobs": [
    {
      "name": "flower-server-20240520-120500",
      "active": 1,
      "succeeded": 0,
      "failed": 0,
      "completion_time": null,
      "start_time": "2024-05-20 12:05:10"
    }
  ],
  "client_jobs": [],
  "server_job_count": 1,
  "client_job_count": 0,
  "session_id": "20240520-120500",
  "continue_training": "true",
  "staging_model_filename": "latest_trained_model.keras",
  "active": true
}
```

**Behavior**: Summarizes Kubernetes Job status fields and whether any pods are still running (`active` flag).

**Notes**: If the ConfigMap is missing, session fields return `"unknown"`.

---

### GET `/model`
**Purpose**: Download a zip archive containing the contents of an area (`incoming`, `staging`, or `current`).

**Query Parameters**:
- `area` *(optional)* – One of `incoming`, `staging`, or `current` (default `staging`).

**Behavior**: Walks `/app/models/models/{area}`, builds a ZIP in-memory, and streams it back.

**Response**: Binary ZIP download; the filename is `{area}-model.zip`.

**Errors**: Invalid `area` → HTTP 400.

## Training Workflow Deep Dive

### 1. Model Preparation Paths
- **Direct Uploads**: `/models/upload-direct` is best when the caller can reach the API directly from within the cluster. It bypasses S3 entirely, placing files directly onto the PVC through a short-lived Job.
- **S3-backed Uploads**: `/models/upload` supports remote automation (e.g., GitHub Actions). Files are persisted in S3, allowing reproducibility and archiving. The follow-up Job downloads from S3 into the PVC using AWS credentials supplied as environment variables.
- **Manual Loads**: `/models/staging/load` and `/models/incoming/load` let operators hydrate the PVC from existing S3 objects without re-uploading binaries.
- **Cleanup**: `/models/*/clear` Jobs ensure stale artifacts do not bleed between training sessions.

### 2. Session Startup Sequence (`/start`)
1. **Session Metadata**: The API resets `fl-session-config` with the requested `continue_training` flag and target model filename. Downstream Jobs read this ConfigMap to decide which model to load.
2. **Server Job Launch**: A Job is created from the `flower-server` CronJob template. Labels (`app=flower-server`, `session=<id>`) allow later cleanup and status aggregation.
3. **Readiness Polling**: The API queries pods with `job-name=<server-job>` until a pod is running and all containers report ready. Retry tuning comes from `SERVER_READINESS_MAX_RETRIES` and `SERVER_READINESS_RETRY_INTERVAL`.
4. **Client Fan-out**: Once the server is ready (or the retry limit is hit), the API clones the `flower-client` CronJob for each node labeled `group=agx`, pins each Job to its node, and sets `restart_policy=Never` so Jobs terminate cleanly after completion.

### 3. Session Management
- **Stop**: `/stop` deletes all server/client Jobs, allowing them to terminate gracefully. It does not remove CronJobs or the ConfigMap.
- **Restart**: `/restart` chains stop + start, preserving or overriding parameters as desired.
- **Status Monitoring**: `/status` queries Kubernetes to expose progress information (active/succeeded/failed pods) and surfaces session metadata from the ConfigMap.

### 4. Environment Reset (`/reset`)
`/reset` is destructive: it removes both CronJobs and Jobs so the cluster returns to an idle state. This is typically used between research cohorts or before redeploying updated Flower binaries. After reset, redeploy using the helper scripts under `scripts/`.

### 5. Model Distribution (`/model`)
The ZIP export endpoint allows quick inspection or download of whichever model directory is relevant (incoming seed model, staging continuation model, or the `current` directory produced by the latest training round). This is especially handy for debugging or archiving trained weights.

### 6. Logging & Diagnostics
The API uses Python's logging module with INFO level default. Each endpoint logs high-level operations (Job names, S3 keys, upload destinations) to aid operators when troubleshooting.

## Environment Variables & Configuration
| Variable | Purpose | Default |
| --- | --- | --- |
| `S3_BUCKET_NAME` | Bucket used for model artifacts when interacting with S3. | `default-bucket` |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` | Credentials passed into S3-interacting Jobs. | empty / `us-east-1` |
| `SERVER_READINESS_MAX_RETRIES` | Number of readiness polls before proceeding anyway. | `80` |
| `SERVER_READINESS_RETRY_INTERVAL` | Seconds between server readiness checks. | `2` |
| `PORT` | Flask listening port. | `8000` |

Other cluster resources the API assumes exist:
- PVC: `workspace-storage-pvc` with `models/` subpath.
- CronJobs: `flower-server`, `flower-client` (with templates pointing to appropriate container images and PVC mounts).
- Node label: `group=agx` on nodes that should host client Jobs.

## Operational Tips
- Use `/models/upload-direct` for large models when you are already inside the cluster network; it avoids S3 round trips.
- Always call `/stop` before `/reset` when ending a regular session; `/reset` is intended for full redeployments.
- After `/reset`, run `./scripts/deploy-flower-components.sh` (or equivalent) to re-create the CronJobs before starting training.
- Monitor Kubernetes Job logs (`kubectl logs job/<name>`) referenced in the API responses for detailed progress or errors.
- Regularly check `/status` to confirm both server and client Jobs report `succeeded` or to detect failures early.
