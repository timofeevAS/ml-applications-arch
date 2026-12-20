#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

: "${APP_IMAGE_PREFIX:?Set the prefix of the tested images}"
target=${DEPLOY_DIR:-/opt/sensor-recovery}
if [[ ! -r "$target/.env" ]]; then
    echo "Missing or unreadable server configuration: $target/.env" >&2
    exit 1
fi

# Compose reads bind mounts relative to the installed file, outside Jenkins workspace.
for file in docker-compose.app.yml db/01_init_schema.sql db/02_create_status.sql deploy/demo.csv; do
    install -D -m 644 "$file" "$target/$file"
done

cd "$target"
docker compose -p ml-arch-prod -f docker-compose.app.yml up -d --no-build --wait --wait-timeout 150
