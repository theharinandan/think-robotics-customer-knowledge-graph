#!/usr/bin/env bash
# SUTRA (Think Robotics Customer Knowledge Graph): one-command launcher (macOS / Linux)
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
PY="${PYTHON:-python3}"

if [ ! -d .venv ]; then
  echo "→ Creating virtual environment (.venv)"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
echo "→ Installing Python dependencies"
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt

if [ ! -f frontend/dist/index.html ]; then
  if command -v npm >/dev/null 2>&1; then
    echo "→ Building frontend (frontend/dist missing)"
    (cd frontend && npm install --no-audit --no-fund && npm run build)
  else
    echo "!! frontend/dist is missing and npm is not installed — API will run, UI will not."
  fi
fi

echo "→ SUTRA running at http://127.0.0.1:${PORT}"
if [ -z "${SUTRA_ADMIN_PASSWORD:-}" ]; then
  echo "→ Sign in as admin@sutra.local. On first start a password is generated into data/initial-admin-password.txt"
  echo "  (set SUTRA_ADMIN_PASSWORD before the first start to choose your own; demo users share it)."
fi
exec python -m uvicorn backend.main:app --host 127.0.0.1 --port "$PORT"
