# Usage Guide

This guide covers how to operate the federated learning system after setup is complete.

## Quick Reference

### Essential Commands
```bash
# Access API (local)
kubectl port-forward svc/training-api 8000:80

# Start training
curl -X POST http://localhost:8000/start -H "Content-Type: application/json" -d '{"continue_training": "true"}'

# Check status
curl http://localhost:8000/status

# Stop training
curl -X POST http://localhost:8000/stop

# Reset system
curl -X POST http://localhost:8000/reset
```

## API Endpoints

### Training Control

#### Start Training
```bash
POST /start
```

**Parameters:**
- `continue_training` (string): "true" to load from staging, "false" to load from incoming
- `staging_model_filename` (string): Custom model filename in staging area

**Examples:**
```bash
# Continue from last trained model
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'

# Start fresh from incoming model
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'

# Use custom staging model
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{
    "continue_training": "true",
    "staging_model_filename": "my_model.keras"
  }'
```

#### Stop Training
```bash
POST /stop
```

Immediately terminates all training jobs. Models are only saved from completed rounds.

```bash
curl -X POST http://API_ENDPOINT/stop
```

#### Restart Training
```bash
POST /restart
```

Combines stop and start in one operation.

```bash
# Restart with same parameters
curl -X POST http://API_ENDPOINT/restart

# Restart with new parameters
curl -X POST http://API_ENDPOINT/restart \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'
```

#### Check Status
```bash
GET /status
```

Returns current system state and training information.

```bash
curl http://API_ENDPOINT/status
```

**Response example:**
```json
{
  "server_jobs": [...],
  "client_jobs": [...],
  "session_id": "20250712-120000",
  "continue_training": "true",
  "staging_model_filename": "latest_trained_model.keras",
  "active": false
}
```

#### Reset System
```bash
POST /reset
```

Removes all CronJobs and Jobs. Optionally clears staging area.

```bash
# Basic reset
curl -X POST http://API_ENDPOINT/reset

# Reset and clear staging
curl -X POST http://API_ENDPOINT/reset \
  -H "Content-Type: application/json" \
  -d '{"clear_staging": true}'
```

### Model Management

#### Upload Model
```bash
POST /models/upload
```

Upload model file directly to the system.

```bash
curl -X POST http://API_ENDPOINT/models/upload \
  -F "model=@/path/to/model.keras" \
  -F "researcher=researcher1" \
  -F "target=incoming"
```

#### List S3 Models
```bash
GET /models/s3?bucket=BUCKET&prefix=PREFIX
```

List available models in S3 storage.

```bash
curl "http://API_ENDPOINT/models/s3?bucket=my-bucket&prefix=models/"
```

#### Load Model from S3
```bash
POST /models/staging/load
POST /models/incoming/load
```

Load model from S3 to staging or incoming area.

```bash
# Load to staging
curl -X POST http://API_ENDPOINT/models/staging/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "my-bucket",
    "s3_key": "models/my-model.keras",
    "model_filename": "latest_trained_model.keras"
  }'

# Load to incoming
curl -X POST http://API_ENDPOINT/models/incoming/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "my-bucket", 
    "s3_key": "models/my-model.keras",
    "model_filename": "incoming_init.keras"
  }'
```

#### Clear Model Areas
```bash
POST /models/staging/clear
POST /models/incoming/clear
```

Clear models from staging or incoming areas.

```bash
# Clear staging
curl -X POST http://API_ENDPOINT/models/staging/clear

# Clear incoming
curl -X POST http://API_ENDPOINT/models/incoming/clear
```

## Common Workflows

### Single Researcher Workflow

#### Initial Training Session
```bash
# 1. Deploy system (includes initial setup)
./scripts/deploy-complete-system.sh

# 2. Access API
kubectl port-forward svc/training-api 8000:80

# 3. Start training
curl -X POST http://localhost:8000/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'

# 4. Monitor progress
curl http://localhost:8000/status

# 5. Stop when satisfied
curl -X POST http://localhost:8000/stop
```

#### Continuing Previous Work
```bash
# Resume training from where you left off
curl -X POST http://localhost:8000/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'
```

#### Starting Fresh
```bash
# Clear previous work and start new
curl -X POST http://localhost:8000/reset \
  -H "Content-Type: application/json" \
  -d '{"clear_staging": true}'

curl -X POST http://localhost:8000/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'
```

### Multi-Researcher Workflow

#### Researcher Handoff
```bash
# Researcher 1 completes work
curl -X POST http://localhost:8000/stop

# Researcher 2 takes over
curl -X POST http://localhost:8000/models/staging/clear

# Load Researcher 2's model
curl -X POST http://localhost:8000/models/incoming/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "research-models",
    "s3_key": "models/researcher2/initial-model.keras",
    "model_filename": "incoming_init.keras"
  }'

# Start fresh training
curl -X POST http://localhost:8000/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}'
```

#### Collaborative Research
```bash
# Share models via S3
curl -X POST http://localhost:8000/models/upload \
  -F "model=@trained_model.keras" \
  -F "researcher=team_lead" \
  -F "target=staging"

# Other researchers can load shared model
curl -X POST http://localhost:8000/models/staging/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "shared-models",
    "s3_key": "models/team_lead/shared-model.keras",
    "model_filename": "latest_trained_model.keras"
  }'
```

### Development and Testing

#### Quick Iteration Cycle
```bash
# Make code changes, then:
./scripts/build-flower-components.sh
./scripts/build-training-api.sh

# Restart training to test changes
curl -X POST http://localhost:8000/restart \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'
```

#### Local Testing
```bash
# Deploy locally
./scripts/deploy-complete-system.sh

# Set up port forwarding
kubectl port-forward svc/training-api 8000:80

# Run test sequence
curl -X POST http://localhost:8000/start -H "Content-Type: application/json" -d '{"continue_training": "true"}'
sleep 30
curl http://localhost:8000/status
curl -X POST http://localhost:8000/stop
```

## Monitoring and Debugging

### Check System Health

#### API Health
```bash
curl http://API_ENDPOINT/health
```

#### Resource Usage
```bash
# Check pods
kubectl get pods

# Check resource consumption
kubectl top pods

# Check events
kubectl get events --sort-by=.metadata.creationTimestamp
```

#### Training Progress
```bash
# Monitor jobs
kubectl get jobs -w

# Check job logs
kubectl logs job/flower-server-<session-id>
kubectl logs job/flower-client-0-<session-id>
```

### Debugging Issues

#### Training Not Starting
```bash
# Check API logs
kubectl logs deployment/training-api

# Verify CronJobs exist
kubectl get cronjobs

# Check RBAC permissions
kubectl auth can-i create jobs --as=system:serviceaccount:default:training-api-sa
```

#### Jobs Failing
```bash
# Check job status
kubectl describe job flower-server-<session-id>

# Check pod logs
kubectl logs <pod-name>

# Check node resources
kubectl describe nodes
```

#### API Errors
```bash
# Check API pod status
kubectl describe pod <training-api-pod>

# View recent logs
kubectl logs deployment/training-api --tail=50

# Check service connectivity
kubectl get endpoints training-api
```

## Best Practices

### Resource Management

#### Efficient Training Sessions
- Use `continue_training=true` to resume from previous work
- Stop training when not actively needed to free resources
- Use the `/restart` endpoint for quick iterations
- Monitor resource usage with `kubectl top`

#### Model Management
- Clear staging area between different research projects
- Use descriptive filenames for custom models
- Upload models to S3 for backup and sharing
- Use the upload API for automated model deployment

### Multi-User Environment

#### Coordination
- Use the `/reset` endpoint with `clear_staging=true` for clean handoffs
- Communicate training schedules to avoid conflicts
- Use S3 for model sharing between researchers
- Document model versions and training parameters

#### Resource Sharing
- Stop training when not actively monitoring
- Use separate namespaces for different teams (if needed)
- Monitor cluster resources before starting long training sessions
- Coordinate with other users for resource-intensive experiments

### Production Deployment

#### Security
- Use proper RBAC configurations
- Secure API endpoints with authentication
- Use secrets for AWS credentials
- Implement network policies if required

#### Reliability
- Set up monitoring and alerting
- Use persistent volumes for model storage
- Implement backup strategies for trained models
- Test disaster recovery procedures

#### Performance
- Optimize node placement for network efficiency
- Monitor training performance metrics
- Scale client replicas based on available edge nodes
- Use appropriate resource requests and limits

## Troubleshooting Common Issues

### Training Sessions

#### Session Won't Start
**Symptoms**: `/start` returns success but no jobs are created

**Solutions**:
```bash
# Check CronJobs exist
kubectl get cronjobs

# Verify API has permissions
kubectl logs deployment/training-api

# Check for resource constraints
kubectl describe nodes
```

#### Training Stops Unexpectedly
**Symptoms**: Jobs terminate without completing training

**Solutions**:
```bash
# Check job logs for errors
kubectl logs job/flower-server-<session-id>

# Check node resources
kubectl top nodes

# Verify network connectivity between nodes
```

#### Models Not Loading
**Symptoms**: Training starts but can't find models

**Solutions**:
```bash
# Check PVC is mounted
kubectl describe pod <training-pod>

# Verify model files exist
kubectl exec -it observer -- ls -la /app/staging/
kubectl exec -it observer -- ls -la /app/incoming/

# Check S3 connectivity (if using S3)
kubectl logs deployment/training-api | grep -i s3
```

### API Issues

#### 403 Forbidden Errors
**Symptoms**: API returns permission denied

**Solutions**:
```bash
# Apply RBAC resources
kubectl apply -f infra/training-api-rbac.yaml

# Restart API deployment
kubectl rollout restart deployment/training-api
```

#### Connection Refused
**Symptoms**: Cannot connect to API

**Solutions**:
```bash
# Check API pod is running
kubectl get pods | grep training-api

# Verify service exists
kubectl get service training-api

# Check port forwarding (local)
kubectl port-forward svc/training-api 8000:80
```

### Performance Issues

#### Slow Training
**Symptoms**: Training takes longer than expected

**Solutions**:
- Check network latency between nodes
- Verify sufficient CPU/memory allocation
- Monitor disk I/O for model loading
- Consider reducing model size or batch size

#### Resource Exhaustion
**Symptoms**: Pods stuck in Pending state

**Solutions**:
- Check node resource availability
- Verify resource requests are appropriate
- Scale cluster if needed
- Optimize resource allocation

## Advanced Usage

### Custom Model Workflows

#### Using Custom Models
```bash
# Upload custom model
curl -X POST http://API_ENDPOINT/models/upload \
  -F "model=@custom_model.keras" \
  -F "target=staging" \
  -F "model_filename=custom_model.keras"

# Start training with custom model
curl -X POST http://API_ENDPOINT/start \
  -H "Content-Type: application/json" \
  -d '{
    "continue_training": "true",
    "staging_model_filename": "custom_model.keras"
  }'
```

#### Model Versioning
```bash
# Upload with timestamp
curl -X POST http://API_ENDPOINT/models/upload \
  -F "model=@model.keras" \
  -F "researcher=team1" \
  -F "timestamp=20250712-120000"

# Load specific version
curl -X POST http://API_ENDPOINT/models/staging/load \
  -H "Content-Type: application/json" \
  -d '{
    "bucket": "models-bucket",
    "s3_key": "models/team1/20250712-120000-model.keras",
    "model_filename": "versioned_model.keras"
  }'
```

### Automation and Integration

#### CI/CD Integration
```bash
# Example GitHub Actions workflow step
- name: Deploy and Start Training
  run: |
    ./scripts/deploy-complete-system.sh
    kubectl wait --for=condition=ready pod -l app=training-api --timeout=300s
    kubectl port-forward svc/training-api 8000:80 &
    sleep 5
    curl -X POST http://localhost:8000/start \
      -H "Content-Type: application/json" \
      -d '{"continue_training": "false"}'
```

#### Scheduled Training
```bash
# Use cron or scheduled jobs to automate training
# Example: Start training every day at 2 AM
0 2 * * * curl -X POST http://API_ENDPOINT/start -H "Content-Type: application/json" -d '{"continue_training": "true"}'
```

### Scaling and Performance

#### Multi-Client Scaling
```bash
# Scale client replicas in infra/client.yaml
spec:
  parallelism: 4  # Run 4 client instances
  completions: 4
```

#### Resource Optimization
```bash
# Monitor resource usage
kubectl top pods
kubectl top nodes

# Adjust resource requests/limits in YAML files
resources:
  requests:
    memory: "2Gi"
    cpu: "1000m"
  limits:
    memory: "4Gi"
    cpu: "2000m"
```

## Reference

### Environment Variables
- `CONTINUE_TRAINING`: Default value for continue_training parameter
- `STAGING_MODEL_FILENAME`: Default staging model filename

### File Locations
- **Models**: `/app/staging/` and `/app/incoming/` on PVC
- **Logs**: `/app/logs/` on PVC
- **Session Data**: `/app/sessions/<session-id>/` on PVC

### Session ID Format
Session IDs follow the format: `YYYYMMDD-HHMMSS` (e.g., `20250712-120000`)

### Model Loading Priority
1. Staging area (when `continue_training=true`)
2. Incoming area (when `continue_training=false`)
3. Default initialization (if no models found)

### Job Naming Convention
- Server jobs: `flower-server-<session-id>`
- Client jobs: `flower-client-<index>-<session-id>`

For more detailed information, see:
- **[Setup Guide](SETUP.md)** - Installation and configuration
- **[API Reference](API_REFERENCE.md)** - Complete API documentation
- **Original documentation files** - For additional technical details
