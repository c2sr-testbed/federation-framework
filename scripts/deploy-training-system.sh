#!/bin/bash
# Deploy the training API and Flower components
# Run this after initial setup and building Docker images

set -e
set -o pipefail

echo "Deploying training system components"

# Deploy training API and RBAC
echo "Step 1: Deploying training API RBAC resources"
kubectl apply -f ../infra/training-api-rbac.yaml

echo "Step 2: Deploying training API"
kubectl apply -f ../infra/training-api.yaml

# Deploy Flower server and client CronJobs
echo "Step 3: Deploying Flower server CronJob"
kubectl apply -f ../infra/server.yaml

echo "Step 4: Deploying Flower client CronJob"
kubectl apply -f ../infra/client.yaml

# Get the training API service details
echo "Getting training API service details"
kubectl get service training-api

echo ""
echo "=== Training System Deployed ==="
echo "The system is now ready for training."
echo ""
echo "To start training, use the training API:"
echo "  kubectl port-forward svc/training-api 8000:80"
echo "  curl -X POST http://localhost:8000/start -H 'Content-Type: application/json' -d '{\"continue_training\":\"true\"}'"
echo ""
echo "To check status:"
echo "  curl http://localhost:8000/status"
