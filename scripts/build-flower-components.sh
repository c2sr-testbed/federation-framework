#!/bin/bash

# build the docker images
echo "build flower-server Docker"
docker build -f ../server/Dockerfile -t server:latest ..

echo "build flower-client Docker"
docker build -f ../client/Dockerfile -t client:latest ..

echo "build complete"