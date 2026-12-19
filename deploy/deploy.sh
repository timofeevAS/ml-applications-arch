#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

compose=(docker compose -f docker-compose.app.yml)
"${compose[@]}" config --quiet
prefix=$("${compose[@]}" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')
export APP_IMAGE_PREFIX="$prefix"
"${compose[@]}" build backend ingestion consumer

# Reuse the built images on a fresh network and volumes. Only this project is disposable.
test_project="ml-smoke-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
smoke_compose() {
    APP_PORT=0 APP_REPLAY_CSV=/demo.csv APP_POLL_SECONDS=1 \
        "${compose[@]}" -p "$test_project" "$@"
}
cleanup_smoke() {
    if [[ $? -ne 0 ]]; then
        smoke_compose ps -a || true
        smoke_compose logs --tail 10 || true
    fi
    smoke_compose down --volumes --timeout 5
}
trap cleanup_smoke EXIT
smoke_compose up -d --no-build --wait --wait-timeout 150
python3 deploy/smoke.py "http://$(smoke_compose port backend 8000)"
trap - EXIT
cleanup_smoke

"${compose[@]}" up -d --no-build --wait --wait-timeout 150
base="http://$("${compose[@]}" port backend 8000)"
curl -fsS --max-time 8 "$base/api/sensors" >/dev/null
echo "Deployment ready at $base"
