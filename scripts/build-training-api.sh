#!/bin/bash

# Build the training API Docker image
echo "Building training-api Docker image"
docker build --no-cache -f ../training-api/Dockerfile -t training-api:latest ..

echo "Training API build complete"
