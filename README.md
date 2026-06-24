# Federated Learning with API-Controlled Training

Commit tags:
Only deploy: `[deploy-only]`
Deploy to dev: `[dev]`
A Kubernetes-based federated learning system that implements zero resource usage when idle through API-controlled training sessions.

## Overview

This system enables federated learning across multiple nodes with:
- **Zero resource consumption** when training is not active
- **API-controlled training** for easy automation and integration
- **Persistent model storage** for quick restarts and continuity
- **Flexible deployment options** for different use cases

## Quick Start

### Prerequisites
- Kubernetes cluster with kubectl configured
- Docker for building images
- 5Gi+ storage available for PVC

### Deploy the Complete System
```bash
# Option 1: Complete deployment (includes initial setup)
./scripts/deploy-complete-system.sh

# Option 2: Step-by-step deployment
# Step 1: One-time initial setup (PVC, sample model, observer)
./scripts/setup-initial.sh

# Step 2: Build Docker images
./scripts/build-flower-components.sh
./scripts/build-training-api.sh

# Step 3: Deploy training API and Flower components
./scripts/deploy-training-api.sh
./scripts/deploy-flower-components.sh
```

### Start Training
```bash
# Set up API access (for local testing)
kubectl port-forward svc/training-api 8000:80

# Start training
curl -X POST http://localhost:8000/start \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "true"}'
```

## Architecture

- **Training API**: Flask-based REST API that controls the training lifecycle
- **Flower Server**: Coordinates federated learning rounds (runs as Kubernetes Jobs)
- **Flower Clients**: Execute training on distributed nodes (runs as Kubernetes Jobs)
- **Persistent Storage**: PVC for model persistence across training sessions

### Node Placement
- **Training API**: Cloud worker nodes
- **Flower Server**: Cloud worker nodes  
- **Flower Clients**: AGX nodes (edge devices)

## Key Features

### Resource Efficiency
- **Zero idle consumption**: No compute resources used when training is inactive
- **Automatic scaling**: Jobs terminate completely after training completion
- **Quick restarts**: Models persist on PVC for fast session resumption

### API Control
- Start/stop training via REST endpoints
- Check training status and progress
- Restart training with single command
- Reset system for new researchers

### Model Management
- Load models from S3 to staging/incoming areas
- Upload models directly via API
- Clear staging areas between researchers
- Automatic model versioning and storage

## Documentation

- **[Setup Guide](docs/SETUP.md)** - Detailed installation and configuration
- **[Usage Guide](docs/USAGE.md)** - API endpoints and common workflows
- **[API Reference](docs/API_REFERENCE.md)** - Complete API documentation

## Scripts

All deployment and build scripts are located in the `scripts/` directory:

### Build Scripts
- `build-flower-components.sh` - Build server and client Docker images
- `build-training-api.sh` - Build training API Docker image

### Setup Scripts
- `setup-initial.sh` - One-time setup (PVC, sample model, observer)
- `deploy-training-api.sh` - Deploy training API and RBAC
- `deploy-flower-components.sh` - Deploy Flower server and client CronJobs
- `deploy-complete-system.sh` - Complete deployment (runs setup + all components)

## Common Workflows

### Single Researcher
```bash
# Deploy system
./scripts/deploy-complete-system.sh

# Start training
curl -X POST http://API_IP/start -H "Content-Type: application/json" -d '{"continue_training": "true"}'

# Check status
curl http://API_IP/status

# Stop when done
curl -X POST http://API_IP/stop
```

### Multiple Researchers
```bash
# Researcher 1 finishes, Researcher 2 starts fresh
curl -X POST http://API_IP/reset -H "Content-Type: application/json" -d '{"clear_staging": true}'
curl -X POST http://API_IP/start -H "Content-Type: application/json" -d '{"continue_training": "false"}'

curl -X POST http://localhost:8000/reset -H "Content-Type: application/json" -d '{"clear_staging": true}'
```

## Troubleshooting

### Common Issues

**API Pod Crashes with Import Error**
```bash
# Rebuild with latest requirements
./scripts/build-training-api.sh
./scripts/deploy-training-api.sh
```

**403 Forbidden Errors**
```bash
# Apply RBAC resources
kubectl apply -f infra/training-api-rbac.yaml
./scripts/deploy-training-api.sh
```

**Training Not Starting**
```bash
# Check API logs
kubectl logs deployment/training-api

# Verify CronJobs exist
kubectl get cronjobs
```


**Cannot Access Status Endpoint**
```bash
# Error: Unable to connect to http://localhost:8000/status

# Solution: Set up port forwarding to access the training API
kubectl port-forward svc/training-api 8000:80

# Keep this terminal window open while accessing the API
# Then try accessing the endpoint in a separate terminal:
curl http://localhost:8000/status

## Configuration

### Environment Variables
- `CONTINUE_TRAINING=true/false` - Load from staging vs incoming directory
- `STAGING_MODEL_FILENAME` - Custom model filename in staging area

### Model Loading Behavior
1. `continue_training=true` → Load from staging directory
2. `continue_training=false` → Load from incoming directory
3. After training → Save to session directory + staging area

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make changes and test locally
4. Submit a pull request

## License

[Add your license information here]
