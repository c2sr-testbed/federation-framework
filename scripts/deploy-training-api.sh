#!/bin/bash
# Deploy the training API
# Run this after initial setup and building Docker images

set -e
set -o pipefail

echo "Deploying training API components"

# Deploy training API and RBAC
echo "Step 1: Deploying training API RBAC resources"
kubectl apply -f ../infra/training-api-rbac.yaml

echo "Step 2: Deploying training API"
kubectl apply -f ../infra/training-api.yaml

# Get the training API service details
echo "Getting training API service details"
kubectl get service training-api

echo ""
echo "=== Training API Deployed ==="
echo "The training API is now ready."
echo ""
echo "To start training, use the training API:"
echo "  kubectl port-forward svc/training-api 8000:80"
echo "  curl -X POST http://localhost:8000/start -H 'Content-Type: application/json' -d '{\"continue_training\":\"true\"}'"
echo ""
echo "To check status:"
echo "  curl http://localhost:8000/status"