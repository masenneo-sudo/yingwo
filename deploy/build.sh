#!/bin/bash
set -euo pipefail
cd /opt/still-pic
release=${1:?}
[[ $release =~ ^[0-9a-z-]+$ ]]
docker build -f "releases/$release/server/Dockerfile.production" -t "still-pic:$release" "releases/$release/server"
