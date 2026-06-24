# Setup Guide

## Installation Steps

### Build Docker Images

Build all required images:
```bash
# Build Flower server and client components
./scripts/build-flower-components.sh

# Build training API
./scripts/build-training-api.sh
```

**For production**: Push images to your container registry and update image references in YAML files.


### Deploy the System

Choose one of the deployment options:

#### Option A: Complete System Deployment (Recommended)
```bash
./scripts/deploy-complete-system.sh
```

This runs:
1. Initial setup (PVC, sample model, observer)
2. Training system deployment (API, RBAC, Flower CronJobs)

#### Option B: Step-by-Step Deployment
```bash
# Step 1: One-time initial setup
./scripts/setup-initial.sh

# Step 2: Build images (if not done already)
./scripts/build-flower-components.sh
./scripts/build-training-api.sh

# Step 3: Deploy training system
./scripts/deploy-training-system.sh
```

### Step 5: Verify Deployment

1. **Check pods**
   ```bash
   kubectl get pods
   ```
   Expected: `training-api-xxx` pod in Running state

2. **Check CronJobs**
   ```bash
   kubectl get cronjobs
   ```
   Expected: `flower-server` and `flower-client` in Suspended state

3. **Check services**
   ```bash
   kubectl get services
   ```
   Expected: `training-api` service available

4. **Check PVC**
   ```bash
   kubectl get pvc
   ```
   Expected: `workspace-storage-pvc` in Bound state

## Configuration

### Environment Variables

Set these in your deployment scripts or YAML files:

| Variable | Default | Description |
|----------|---------|-------------|
| `CONTINUE_TRAINING` | `true` | Load from staging vs incoming directory |
| `STAGING_MODEL_FILENAME` | `latest_trained_model.keras` | Default staging model filename |

### Node Affinity Configuration

Update `infra/server.yaml` and `infra/client.yaml` for your cluster:

```yaml
# For cloud worker nodes
nodeAffinity:
  requiredDuringSchedulingIgnoredDuringExecution:
    nodeSelectorTerms:
    - matchExpressions:
      - key: node-type
        operator: In
        values: ["cloud-worker"]

# For edge nodes  
nodeAffinity:
  requiredDuringSchedulingIgnoredDuringExecution:
    nodeSelectorTerms:
    - matchExpressions:
      - key: node-type
        operator: In
        values: ["agx"]
```

### Storage Configuration

Modify `infra/pvc.yaml` for your storage requirements:

```yaml
spec:
  accessModes:
    - ReadWriteMany  # multi-node access
  resources:
    requests:
      storage: 10Gi  
```

## Access Configuration

### Local Access (Port Forwarding)
```bash
# Forward API service to localhost
kubectl port-forward svc/training-api 8000:80

# Test access
curl http://localhost:8000/status
```

### Production Access (LoadBalancer)

1. **Update service type in `infra/training-api.yaml`**
   ```yaml
   spec:
     type: LoadBalancer
   ```

2. **Get external IP**
   ```bash
   kubectl get service training-api
   ```

3. **Test access**
   ```bash
   curl http://EXTERNAL_IP/status
   ```

### Production Access (Ingress)

1. **Create ingress resource**
   ```yaml
   apiVersion: networking.k8s.io/v1
   kind: Ingress
   metadata:
     name: training-api-ingress
   spec:
     rules:
     - host: training-api.yourdomain.com
       http:
         paths:
         - path: /
           pathType: Prefix
           backend:
             service:
               name: training-api
               port:
                 number: 80
   ```

2. **Apply ingress**
   ```bash
   kubectl apply -f ingress.yaml
   ```

## Initial Setup Verification

### Test Basic Functionality

1. **Check API health**
   ```bash
   curl http://API_ENDPOINT/health
   ```

2. **Check system status**
   ```bash
   curl http://API_ENDPOINT/status
   ```

3. **Start a test training session**
   ```bash
   curl -X POST http://API_ENDPOINT/start \
     -H "Content-Type: application/json" \
     -d '{"continue_training": "true"}'
   ```

4. **Monitor job creation**
   ```bash
   kubectl get jobs -w
   ```

5. **Stop training**
   ```bash
   curl -X POST http://API_ENDPOINT/stop
   ```

### Verify Resource Cleanup

After stopping training:
```bash
# Should show no active jobs
kubectl get jobs

# Should show completed jobs (they remain for history)
kubectl get jobs --show-all

# Pods should be terminated
kubectl get pods
```

## Troubleshooting Setup Issues

### Common Problems

#### 1. PVC Not Binding
**Symptoms**: PVC stuck in Pending state
```bash
kubectl describe pvc workspace-storage-pvc
```

**Solutions**:
- Check if storage class exists: `kubectl get storageclass`
- Verify sufficient storage available
- For local testing, ensure Docker Desktop has enough disk space

#### 2. API Pod CrashLoopBackOff
**Symptoms**: training-api pod keeps restarting
```bash
kubectl logs deployment/training-api
```

**Common causes**:
- Import errors (Flask/Werkzeug compatibility)
- Missing RBAC permissions
- Invalid configuration

**Solutions**:
```bash
# Rebuild with latest requirements
./scripts/build-training-api.sh

# Ensure RBAC is applied
kubectl apply -f infra/training-api-rbac.yaml

# Redeploy
./scripts/deploy-training-system.sh
```

#### 3. 403 Forbidden API Errors
**Symptoms**: API returns permission denied errors
```bash
curl http://API_ENDPOINT/status
# Returns: {"message": "(403) Reason: Forbidden", "status": "error"}
```

**Solution**:
```bash
# Apply RBAC resources
kubectl apply -f infra/training-api-rbac.yaml

# Restart API deployment
kubectl rollout restart deployment/training-api
```

#### 4. Images Not Found
**Symptoms**: Pods stuck in ImagePullBackOff
```bash
kubectl describe pod training-api-xxx
```

**Solutions**:
- Verify images were built: `docker images | grep -E "(server|client|training-api)"`
- For production: Ensure images are pushed to registry and YAML files reference correct registry

#### 5. Node Affinity Issues
**Symptoms**: Pods stuck in Pending with node affinity errors
```bash
kubectl describe pod flower-server-xxx
```

**Solutions**:
- Check node labels: `kubectl get nodes --show-labels`
- Update node affinity in YAML files to match your cluster
- For local testing, remove node affinity constraints

### Validation Checklist

Before proceeding to usage, verify:

- [ ] All pods are running or completed successfully
- [ ] API responds to health checks
- [ ] CronJobs are created and suspended
- [ ] PVC is bound and accessible
- [ ] Test training session can start and stop
- [ ] Jobs are created when training starts
- [ ] Jobs terminate when training stops
- [ ] No resources consumed when idle

### Next Steps

Once setup is complete, proceed to:
- **[Usage Guide](USAGE.md)** - Learn how to operate the system
- **[API Reference](API_REFERENCE.md)** - Detailed API documentation

### Getting Help

If you encounter issues not covered here:

1. Check the logs:
   ```bash
   kubectl logs deployment/training-api
   kubectl logs job/flower-server-<session-id>
   kubectl logs job/flower-client-0-<session-id>
   ```

2. Verify Kubernetes resources:
   ```bash
   kubectl get all
   kubectl describe deployment training-api
   ```

3. Check the troubleshooting section in the main README.md

4. Review the original documentation files for additional context
