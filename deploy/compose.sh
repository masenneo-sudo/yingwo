#!/bin/bash
set -eu
cd /opt/still-pic
export RELEASE="${RELEASE:-$(cat current)}"
exec docker compose --env-file .env -p still-pic -f "releases/$RELEASE/deploy/compose.yaml" "$@"
