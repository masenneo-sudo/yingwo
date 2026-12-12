#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ ! -f .env ]]; then
  printf 'DJANGO_SECRET=%s\nDB_PASSWORD=%s\nAI_MODE=demo\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 24)" > .env
fi
docker compose build api
docker compose up -d db
docker compose run --rm api python manage.py migrate --noinput
mkdir -p data
docker compose run --rm -T api python manage.py bootstrap >> data/access.txt
docker compose up -d api worker
echo 'Local admin http://127.0.0.1:8765/admin/ · credentials in data/access.txt'
