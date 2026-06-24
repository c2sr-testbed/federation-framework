# Model Upload API Documentation

This document describes the new `/models/upload` endpoint added to the Training API, which allows direct upload of model files to the API.

## Endpoint

```
POST /models/upload
```

## Description

This endpoint allows uploading a model file directly to the API, which then:
1. Saves the file temporarily
2. Uploads it to S3
3. Creates a Kubernetes job to download the model from S3 to the appropriate PVC directory (incoming or staging)

This endpoint is designed to be used by the GitHub Actions workflow in the model-loader repository, but can also be used by other clients that need to upload models to the federated learning infrastructure.

## Request Format

The request must be a `multipart/form-data` request with the following parts:

### Required

- `model`: The model file to upload (`.keras` or `.h5` format)

### Optional

- `layers`: Custom layer Python files (`.py` format) - can be multiple files
- `researcher`: The name of the researcher who created the model (default: "unknown")
- `target`: The target area to load the model to, either "incoming" or "staging" (default: "incoming")
  - "incoming": Used when the system is started with `continue_training=false`
  - "staging": Used when the system is started with `continue_training=true`
- `model_filename`: The filename to use when saving the model to the PVC (default depends on target: "incoming_init.keras" for incoming, "latest_trained_model.keras" for staging)
- `timestamp`: A timestamp to use in the S3 key (default: current timestamp)

**Important**: The `continue_training` parameter in the training API directly determines which directory is used:
- When `continue_training=false`: The system loads models from the "incoming" directory
- When `continue_training=true`: The system loads models from the "staging" directory

## Response Format

```json
{
  "status": "success",
  "message": "Model uploaded and being loaded to incoming area",
  "job_name": "load-incoming-20250707-175500",
  "s3_bucket": "your-bucket-name",
  "s3_key": "models/researcher1/20250707-175500-model.keras",
  "destination": "incoming/incoming_init.keras"
}
```

## Error Responses

### No Model File

```json
{
  "status": "error",
  "message": "No model file in request"
}
```

### Invalid Target Area

```json
{
  "status": "error",
  "message": "Invalid target area"
}
```

### Other Errors

```json
{
  "status": "error",
  "message": "Error message details"
}
```

## Example Usage

### Using curl (Model Only)

```bash
curl -X POST \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  -F "model=@/path/to/your/model.keras" \
  -F "researcher=researcher1" \
  -F "target=incoming" \
  http://your-api-url/models/upload
```

### Using curl (Model with Custom Layers)

```bash
curl -X POST \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  -F "model=@/path/to/your/model.keras" \
  -F "layers=@/path/to/layers.py" \
  -F "layers=@/path/to/additional_layers.py" \
  -F "researcher=researcher1" \
  -F "target=incoming" \
  http://your-api-url/models/upload
```

### Using Python (Model Only)

```python
import requests
import os

api_url = "http://your-api-url/models/upload"
model_path = "/path/to/your/model.keras"

with open(model_path, 'rb') as f:
    files = {'model': (os.path.basename(model_path), f)}
    data = {
        'researcher': "researcher1",
        'target': "incoming",
        'model_filename': "incoming_init.keras"
    }

    headers = {}
    if api_token:
        headers['Authorization'] = f'Bearer {api_token}'

    response = requests.post(api_url, files=files, data=data, headers=headers)

    print(f"Status code: {response.status_code}")
    print(f"Response: {response.text}")
```

### Using Python (Model with Custom Layers)

```python
import requests
import os

api_url = "http://your-api-url/models/upload"
model_path = "/path/to/your/model.keras"
layer_paths = ["/path/to/layers.py", "/path/to/additional_layers.py"]

# Prepare files for upload
files = []
with open(model_path, 'rb') as f:
    files.append(('model', (os.path.basename(model_path), f, 'application/octet-stream')))

# Add layer files
layer_file_handles = []
for layer_path in layer_paths:
    if os.path.exists(layer_path):
        f = open(layer_path, 'rb')
        layer_file_handles.append(f)
        files.append(('layers', (os.path.basename(layer_path), f, 'text/x-python')))

data = {
    'researcher': "researcher1",
    'target': "incoming",
    'model_filename': "custom_model.keras"
}

headers = {}
if api_token:
    headers['Authorization'] = f'Bearer {api_token}'

try:
    response = requests.post(api_url, files=files, data=data, headers=headers)
    print(f"Status code: {response.status_code}")
    print(f"Response: {response.text}")
finally:
    # Close all file handles
    for f in layer_file_handles:
        f.close()
```

## Integration with GitHub Actions

This endpoint is designed to be used with the GitHub Actions workflow in the model-loader repository. The workflow:

1. Detects when a model file is pushed to the repository
2. Validates the model file
3. Uploads the model file to this endpoint
4. The API handles the rest of the process

See the `.github/workflows/submit-model.yml` file in the model-loader repository for details.
