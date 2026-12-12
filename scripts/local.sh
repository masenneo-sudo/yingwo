#!/bin/bash
# Mac development fallback with an isolated SQLite database. No external email.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
root="${STILL_DATA_DIR:-$PWD/data/local}"
mkdir -p "$root" data
if [[ ! -e .env ]]; then
  printf 'DJANGO_SECRET=%s\nDB_PASSWORD=%s\nAI_MODE=demo\n' "$(openssl rand -hex 32)" "$(openssl rand -hex 24)" > .env
fi
set -a
source .env
set +a
export LOCAL_PREVIEW=1 PHOTO_ROOT="$root/photos" LOCAL_DB="$root/db.sqlite3"
unset DB_HOST
if [[ ! -x "$root/venv/bin/python" ]]; then
  "${PYTHON:-python3.13}" -m venv "$root/venv"
  "$root/venv/bin/python" -m pip install -r server/requirements.txt
fi
python_bin="$root/venv/bin/python"
"$python_bin" server/manage.py migrate --noinput
"$python_bin" server/manage.py bootstrap >> data/local-access.txt
echo "Admin http://127.0.0.1:8765/admin/ · credentials in data/local-access.txt"
"$python_bin" server/manage.py worker &
worker=$!
trap 'kill "$worker" 2>/dev/null || true' EXIT
"$python_bin" server/manage.py runserver 127.0.0.1:8765 --noreload
