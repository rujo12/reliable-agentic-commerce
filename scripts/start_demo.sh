#!/usr/bin/env bash
# Start the full local Docker stack (PostgreSQL + Redpanda + all workers).
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose up --build
