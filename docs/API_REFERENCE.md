# API Reference

Complete reference for the Training API endpoints, parameters, and responses.

## Base URL

The API is accessible at the training-api service endpoint:
- **Local**: `http://localhost:8000` (with port forwarding)
- TODO: change this:
- **Production**: `http://EXTERNAL_IP` or `https://your-domain.com`

## Content Types

- **Request**: `application/json` for JSON payloads, `multipart/form-data` for file uploads
- **Response**: `application/json`

## Training Control Endpoints

### Start Training

Start a new training session.

```
POST /start
```

#### Request Body

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `continue_training` | string | No | "true" | Whether to load from staging ("true") or incoming ("false") |
| `staging_model_filename` | string | No | "latest_trained_model.keras" | Model filename in staging area |

#### Example Requests

```bash
# Basic start with defaults
curl -X POST http://API_ENDPOINT/start

# Continue from staging
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'

# Start fresh from incoming
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'

# Use custom staging model
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{
    "continue_training": "true",
    "staging_model_filename": "custom_model.keras"
  }'
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "Training started",
  "session_id": "20250712-120000",
  "continue_training": "true",
  "staging_model_filename": "latest_trained_model.keras"
}
```

**Error (400)**:
```json
{
  "status": "error",
  "message": "Training is already active"
}
```

### Stop Training

Stop the current training session.

```
POST /stop
```

#### Request Body

None

#### Example Request

```bash
curl -X POST http://API_ENDPOINT/stop
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "Training stopped"
}
```

**Error (400)**:
```json
{
  "status": "error",
  "message": "No active training to stop"
}
```

### Restart Training

Stop current training and start a new session.

```
POST /restart
```

#### Request Body

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `continue_training` | string | No | Current value | Whether to load from staging or incoming |
| `staging_model_filename` | string | No | Current value | Model filename in staging area |

#### Example Requests

```bash
# Restart with current parameters
curl -X POST http://API_ENDPOINT/restart

# Restart with new parameters
curl -X POST http://API_ENDPOINT/restart \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "Training restarted",
  "session_id": "20250712-120500",
  "continue_training": "false",
  "staging_model_filename": "latest_trained_model.keras"
}
```

### Check Status

Get current system status and training information.

```
GET /status
```

#### Request Body

None

#### Example Request

```bash
curl http://API_ENDPOINT/status
```

#### Response

**Success (200)**:
```json
{
  "server_jobs": [
    {
      "name": "flower-server-20250712-120000",
      "active": 0,
      "succeeded": 1,
      "failed": 0,
      "completion_time": "2025-07-12 12:05:30",
      "start_time": "2025-07-12 12:00:00"
    }
  ],
  "client_jobs": [
    {
      "name": "flower-client-0-20250712-120000",
      "active": 0,
      "succeeded": 1,
      "failed": 0,
      "completion_time": "2025-07-12 12:05:30",
      "start_time": "2025-07-12 12:00:00"
    },
    {
      "name": "flower-client-1-20250712-120000",
      "active": 0,
      "succeeded": 1,
      "failed": 0,
      "completion_time": "2025-07-12 12:05:30",
      "start_time": "2025-07-12 12:00:00"
    }
  ],
  "server_job_count": 1,
  "client_job_count": 2,
  "session_id": "20250712-120000",
  "continue_training": "true",
  "staging_model_filename": "latest_trained_model.keras",
  "active": false
}
```

### Reset System

Remove all CronJobs and Jobs, optionally clear staging area.

```
POST /reset
```

#### Request Body

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `clear_staging` | boolean | No | false | Whether to clear the staging area |

#### Example Requests

```bash
# Basic reset
curl -X POST http://API_ENDPOINT/reset

# Reset and clear staging
curl -X POST http://API_ENDPOINT/reset \
  -H "Content-Type: application/json" \
  -d '{"clear_staging": true}'
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "System reset completed",
  "staging_cleared": true
}
```

## Model Management Endpoints

### Upload Model

Upload a model file directly to the system.

```
POST /models/upload
```

#### Request Body

Multipart form data with the following fields:

| Field | Type | Required | Default | Description |
|-------|------|----------|---------|-------------|
| `model` | file | Yes | - | Model file (.keras or .h5) |
| `researcher` | string | No | "unknown" | Researcher name |
| `target` | string | No | "incoming" | Target area ("incoming" or "staging") |
| `model_filename` | string | No | Auto-generated | Filename on PVC |
| `timestamp` | string | No | Current time | Timestamp for versioning |

#### Example Request

```bash
curl -X POST http://API_ENDPOINT/models/upload \
  -F "model=@/path/to/model.keras" \
  -F "researcher=researcher1" \
  -F "target=incoming" \
  -F "model_filename=custom_model.keras"
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "Model uploaded and being loaded to incoming area",
  "job_name": "load-incoming-20250712-120000",
  "s3_bucket": "your-bucket-name",
  "s3_key": "models/researcher1/20250712-120000-model.keras",
  "destination": "incoming/custom_model.keras"
}
```

**Error (400)**:
```json
{
  "status": "error",
  "message": "No model file in request"
}
```

### List S3 Models

List available models in S3 storage.

```
GET /models/s3
```

#### Query Parameters

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `bucket` | string | Yes | S3 bucket name |
| `prefix` | string | No | Key prefix to filter results |

#### Example Request

```bash
curl "http://API_ENDPOINT/models/s3?bucket=my-bucket&prefix=models/"
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "models": [
    {
      "key": "models/researcher1/20250712-120000-model.keras",
      "size": 1048576,
      "last_modified": "2025-07-12T12:00:00Z"
    },
    {
      "key": "models/researcher2/20250712-110000-model.keras",
      "size": 2097152,
      "last_modified": "2025-07-12T11:00:00Z"
    }
  ]
}
```

**Error (400)**:
```json
{
  "status": "error",
  "message": "Missing required parameter: bucket"
}
```

### Load Model from S3

Load a model from S3 to staging or incoming area.

```
POST /models/staging/load
POST /models/incoming/load
```

#### Request Body

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `bucket` | string | Yes | S3 bucket name |
| `s3_key` | string | Yes | S3 object key |
| `model_filename` | string | No | Filename on PVC (auto-generated if not provided) |

#### Example Requests

```bash
# Load to staging
curl -X POST http://API_ENDPOINT/models/staging/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "my-bucket",
    "s3_key": "models/researcher1/model.keras",
    "model_filename": "latest_trained_model.keras"
  }'

# Load to incoming
curl -X POST http://API_ENDPOINT/models/incoming/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "my-bucket",
    "s3_key": "models/researcher1/model.keras",
    "model_filename": "incoming_init.keras"
  }'
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "Model loading job created",
  "job_name": "load-staging-20250712-120000",
  "source": "s3://my-bucket/models/researcher1/model.keras",
  "destination": "staging/latest_trained_model.keras"
}
```

**Error (400)**:
```json
{
  "status": "error",
  "message": "Missing required parameter: bucket"
}
```

### Clear Model Areas

Clear models from staging or incoming areas.

```
POST /models/staging/clear
POST /models/incoming/clear
```

#### Request Body

None

#### Example Requests

```bash
# Clear staging area
curl -X POST http://API_ENDPOINT/models/staging/clear

# Clear incoming area
curl -X POST http://API_ENDPOINT/models/incoming/clear
```

#### Response

**Success (200)**:
```json
{
  "status": "success",
  "message": "Staging area cleared"
}
```

## Health Check Endpoint

### Health Check

Check API health and readiness.

```
GET /health
```

#### Request Body

None

#### Example Request

```bash
curl http://API_ENDPOINT/health
```

#### Response

**Success (200)**:
```json
{
  "status": "healthy",
  "timestamp": "2025-07-12T12:00:00Z",
  "version": "1.0.0"
}
```

## Error Responses

### Standard Error Format

All error responses follow this format:

```json
{
  "status": "error",
  "message": "Error description",
  "error_code": "ERROR_CODE",
  "timestamp": "2025-07-12T12:00:00Z"
}
```

### Common Error Codes

| Code | HTTP Status | Description |
|------|-------------|-------------|
| `TRAINING_ALREADY_ACTIVE` | 400 | Training session is already running |
| `NO_ACTIVE_TRAINING` | 400 | No training session to stop |
| `MISSING_PARAMETER` | 400 | Required parameter not provided |
| `INVALID_PARAMETER` | 400 | Parameter value is invalid |
| `KUBERNETES_ERROR` | 500 | Error communicating with Kubernetes API |
| `S3_ERROR` | 500 | Error accessing S3 storage |
| `FILE_NOT_FOUND` | 404 | Requested file not found |
| `PERMISSION_DENIED` | 403 | Insufficient permissions |

### HTTP Status Codes

| Status | Description |
|--------|-------------|
| 200 | Success |
| 400 | Bad Request - Invalid parameters or request |
| 403 | Forbidden - Insufficient permissions |
| 404 | Not Found - Resource not found |
| 500 | Internal Server Error - Server-side error |

## Rate Limiting

Currently, no rate limiting is implemented. For production deployments, consider implementing:
- Request rate limiting per IP
- Concurrent training session limits
- File upload size limits
- API key-based quotas

## Request/Response Examples

### Complete Training Workflow

```bash
# 1. Check system status
curl http://API_ENDPOINT/status

# 2. Upload a model (optional)
curl -X POST http://API_ENDPOINT/models/upload \
  -F "model=@my_model.keras" \
  -F "target=staging"

# 3. Start training
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'

# 4. Monitor progress
curl http://API_ENDPOINT/status

# 5. Stop training when done
curl -X POST http://API_ENDPOINT/stop
```

### Multi-Researcher Handoff

```bash
# Researcher 1 finishes
curl -X POST http://API_ENDPOINT/stop

# Clear staging for handoff
curl -X POST http://API_ENDPOINT/models/staging/clear

# Researcher 2 loads their model
curl -X POST http://API_ENDPOINT/models/incoming/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "research-bucket",
    "s3_key": "models/researcher2/initial.keras"
  }'

# Start fresh training
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'
```

## SDK and Client Libraries

Currently, only REST API is available. Consider implementing client libraries for:
- Python
- JavaScript/Node.js
- Go
- Java

### Python Example

```python
import requests
import json

class TrainingAPIClient:
    def __init__(self, base_url):
        self.base_url = base_url

    def start_training(self, continue_training=True, staging_model_filename=None):
        data = {"continue_training": str(continue_training).lower()}
        if staging_model_filename:
            data["staging_model_filename"] = staging_model_filename

        response = requests.post(
            f"{self.base_url}/start",
            headers={"Content-Type": "application/json"},
            data=json.dumps(data)
        )
        return response.json()

    def stop_training(self):
        response = requests.post(f"{self.base_url}/stop")
        return response.json()

    def get_status(self):
        response = requests.get(f"{self.base_url}/status")
        return response.json()

    def upload_model(self, model_path, researcher="unknown", target="incoming"):
        with open(model_path, 'rb') as f:
            files = {'model': f}
            data = {'researcher': researcher, 'target': target}
            response = requests.post(
                f"{self.base_url}/models/upload",
                files=files,
                data=data
            )
        return response.json()

# Usage example
client = TrainingAPIClient("http://localhost:8000")
result = client.start_training(continue_training=True)
print(result)
```

## Webhooks and Notifications

Currently, the API does not support webhooks or notifications. For production deployments, consider implementing:
- Training completion webhooks
- Error notification webhooks
- Status change notifications
- Email/Slack integration

## Monitoring and Metrics

The API does not currently expose metrics endpoints. Consider implementing:
- Prometheus metrics endpoint (`/metrics`)
- Training session metrics
- Resource usage metrics
- API performance metrics

## Versioning

The API currently does not implement versioning. For future versions, consider:
- URL-based versioning (`/v1/start`, `/v2/start`)
- Header-based versioning (`API-Version: v1`)
- Backward compatibility guarantees

## Security Considerations

For production deployments, implement:

### Authentication
- API key authentication
- JWT token validation
- OAuth 2.0 integration
- Kubernetes service account tokens

### Authorization
- Role-based access control (RBAC)
- Resource-level permissions
- Rate limiting per user/role

### Data Protection
- HTTPS/TLS encryption
- Input validation and sanitization
- File upload restrictions
- Audit logging

### Network Security
- Network policies
- Firewall rules
- VPN access requirements
- IP whitelisting

## Performance Considerations

### Scalability
- Horizontal API scaling
- Load balancing
- Database connection pooling
- Caching strategies

### Optimization
- Request/response compression
- Connection keep-alive
- Async processing for long operations
- Background job queues

## Troubleshooting API Issues

### Common Problems

#### Connection Issues
```bash
# Test connectivity
curl -v http://API_ENDPOINT/health

# Check DNS resolution
nslookup API_ENDPOINT

# Verify port forwarding (local)
kubectl port-forward svc/training-api 8000:80
```

#### Authentication Errors
```bash
# Check RBAC permissions
kubectl auth can-i create jobs --as=system:serviceaccount:default:training-api-sa

# Verify service account
kubectl get serviceaccount training-api-sa
```

#### Timeout Issues
```bash
# Increase timeout in requests
curl --max-time 300 http://API_ENDPOINT/start

# Check API logs for performance issues
kubectl logs deployment/training-api
```

### Debug Mode

Enable debug logging by setting environment variables in the API deployment:
```yaml
env:
- name: LOG_LEVEL
  value: "DEBUG"
- name: FLASK_DEBUG
  value: "1"
```

## Related Documentation

- **[Setup Guide](SETUP.md)** - Installation and configuration
- **[Usage Guide](USAGE.md)** - Common workflows and examples
- **[Model Upload API](../training-api/MODEL_UPLOAD_API.md)** - Detailed model upload documentation
- **Original Documentation** - Legacy documentation files for additional context

## API Changelog

### Version 1.0.0 (Current)
- Initial API implementation
- Training control endpoints
- Model management endpoints
- S3 integration
- Basic error handling

### Future Versions
- Authentication and authorization
- Webhooks and notifications
- Metrics and monitoring
- API versioning
- Enhanced error handling
