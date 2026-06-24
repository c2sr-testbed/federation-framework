#!/bin/bash
# Usage:
#   ./deploy-complete-system.sh    # Deploy the complete federated learning system

set -e
set -o pipefail

echo "Deploying complete federated learning system"
echo "This script runs initial setup and deploys all components."
echo ""

# Run initial setup
echo "Running initial setup..."
./setup-initial.sh

echo ""
echo "Initial setup complete. Now deploying components..."
echo ""

# Deploy training API
echo "Deploying training API..."
./deploy-training-api.sh

echo ""
echo "Training API deployed. Now deploying Flower components..."
echo ""

# Deploy Flower components
./deploy-flower-components.sh

echo ""
echo "=== Complete System Deployment Finished ==="
echo "The federated learning system is now fully deployed and ready for use."
