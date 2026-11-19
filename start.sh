#!/usr/bin/env bash
# Starts Finance Control on http://localhost:8000
#   ./start.sh         build the UI if needed, run the app
#   ./start.sh --dev   backend + Vite dev server with hot reload (http://localhost:5173)
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x backend/.venv/bin/python ]; then
  echo "Setting up Python environment..."
  python3 -m venv backend/.venv
  backend/.venv/bin/pip install -q -r backend/requirements.txt
fi
if [ ! -d frontend/node_modules ]; then
  echo "Installing frontend packages..."
  (cd frontend && npm install --no-fund --no-audit)
fi

if [ "${1:-}" = "--dev" ]; then
  (cd frontend && npm run dev) &
  trap 'kill 0' EXIT
  cd backend && exec .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
fi

# rebuild the UI when sources are newer than the last build
if [ ! -f frontend/dist/index.html ] || [ -n "$(find frontend/src frontend/index.html -newer frontend/dist/index.html -print -quit)" ]; then
  echo "Building UI..."
  (cd frontend && npm run build >/dev/null)
fi

echo "Finance Control running at http://localhost:8000  (Ctrl+C to stop)"
cd backend && exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
