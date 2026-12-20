#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# Use the built image tags even though the test project has a different name.
prefix=$(docker compose -f docker-compose.app.yml config --format json |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["consumer"]["image"].removesuffix("-recovery:local"))')
export APP_IMAGE_PREFIX="$prefix"
export APP_HOST=127.0.0.1 APP_PORT=0 POLLING_SECONDS_TIMEOUT=1
export DIGITRAFFIC_SOURCES='{"20002":"/demo.csv"}'

test_project="ml-smoke-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
smoke_compose() {
    docker compose -f docker-compose.app.yml -p "$test_project" "$@"
}

# Only this temporary project and its volumes are disposable.
cleanup() {
    if [[ $? -ne 0 ]]; then
        smoke_compose ps -a || true
        smoke_compose logs --tail 10 || true
    fi
    smoke_compose down --volumes --timeout 5
}
trap cleanup EXIT

smoke_compose up -d --no-build --wait --wait-timeout 150
python3 deploy/smoke.py "http://$(smoke_compose port backend 8000)"
