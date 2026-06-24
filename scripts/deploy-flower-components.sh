#!/bin/bash
# Deploy the Flower server and client CronJobs
# Run this after initial setup and building Docker images

set -e
set -o pipefail

echo "Deploying Flower components"

# Deploy Flower server and client CronJobs
echo "Step 1: Deploying Flower server CronJob"
kubectl apply -f ../infra/server.yaml

echo "Step 2: Deploying Flower client CronJob"
kubectl apply -f ../infra/client.yaml

echo ""
echo "=== Flower Components Deployed ==="
echo "The Flower server and client CronJobs are now ready for federated learning."
echo ""
echo "Note: The training API must be deployed and running for the Flower components to work properly."
echo "You can check the status of the CronJobs with:"
echo "  kubectl get cronjobs"
echo "  kubectl get jobs"
echo "  kubectl get pods"