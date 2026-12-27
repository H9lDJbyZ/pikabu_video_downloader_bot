#!/bin/bash
DEPLOY_PATH="./deploy"
DOCKER_FILE="${DEPLOY_PATH}/Dockerfile"
COMPOSE_FILE="${DEPLOY_PATH}/docker-compose.yml"

DB_PATH="./db"
FILE_PATH="./files"

docker compose -f $COMPOSE_FILE down
docker rmi pvd_bot_image 2>/dev/null

docker build -t pvd_bot_image -f $DOCKER_FILE .
docker compose -f $COMPOSE_FILE up -d
docker ps