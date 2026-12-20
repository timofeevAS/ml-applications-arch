#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

compose_app() {
    docker compose -f docker-compose.app.yml "$@"
}

# Build once. Both workers share the consumer image.
compose_app config --quiet
compose_app build backend ingestion consumer

# A failed check stops the script before the update.
./deploy/check.sh

compose_app up -d --no-build --wait --wait-timeout 150
base="http://$(compose_app port backend 8000)"
curl -fsS --max-time 8 "$base/api/sensors" >/dev/null
echo "Deployment ready at $base"
