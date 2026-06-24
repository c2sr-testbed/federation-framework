#!/bin/bash
# One-time setup script for federated learning system
# This creates the PVC and initial model

set -e
set -o pipefail

echo "Running one-time setup for federated learning system"

# Step 1: Deploy PVC
echo "Step 1: Deploying Persistent Volume Claim"
kubectl apply -f ../infra/pvc.yaml

# Step 2: Run one-time setup (creates sample model)
echo "Step 2: Running setup to create initial model"
kubectl apply -f ../setup/init-autoencoder.yaml
echo "Waiting for setup job to complete..."
kubectl wait --for=condition=complete job/init-autoencoder --timeout=300s

# Step 3: Deploy observer
echo "Step 3: Deploying observer pod"
kubectl apply -f ../observer/observer.yaml

echo ""
echo "=== Initial Setup Complete ==="
echo "PVC created, initial model generated, and observer deployed."
echo "Next steps:"
echo "  1. Build Docker images: ./build-flower-components.sh && ./build-training-api.sh"
echo "  2. Deploy API and training components: ./deploy-training-system.sh"
