#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.dev.yml)

usage() {
  cat <<'USAGE'
AI Warehouse local Nuxt development launcher

Usage:
  ./scripts/dev.sh                 Start PostgreSQL, Qdrant, API and Nuxt HMR
  ./scripts/dev.sh --rebuild-api   Rebuild the API image before starting
  ./scripts/dev.sh --logs          Show backend logs (does not start Nuxt)
  ./scripts/dev.sh --stop          Stop the dev backend containers
  ./scripts/dev.sh --help          Show this help

Frontend: http://localhost:3000
API:      http://localhost:8000
Qdrant:   http://localhost:6333
USAGE
}

MODE="start"
case "${1:-}" in
  "") ;;
  --rebuild-api) MODE="rebuild" ;;
  --logs) MODE="logs" ;;
  --stop) MODE="stop" ;;
  --help|-h) usage; exit 0 ;;
  *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
esac

command -v docker >/dev/null 2>&1 || {
  echo "ERROR: Docker is required. Install Docker Engine/Desktop and enable Compose v2." >&2
  exit 1
}
docker compose version >/dev/null 2>&1 || {
  echo "ERROR: Docker Compose v2 is unavailable (expected: docker compose)." >&2
  exit 1
}

command -v python3 >/dev/null 2>&1 || { echo "ERROR: Python 3 is required for first-run secret setup and API health checks." >&2; exit 1; }

# Configure local development secrets/profile and origins without overwriting user secrets.
python3 backend/scripts/configure_env.py

if [[ "$MODE" == "stop" ]]; then
  "${COMPOSE[@]}" stop api qdrant postgres
  echo "AI Warehouse development services stopped. Persistent volumes were kept."
  exit 0
fi

if [[ "$MODE" == "logs" ]]; then
  "${COMPOSE[@]}" logs -f --tail=150 postgres qdrant api
  exit 0
fi

command -v bun >/dev/null 2>&1 || { echo "ERROR: Bun is required (https://bun.sh)." >&2; exit 1; }
command -v node >/dev/null 2>&1 || { echo "ERROR: Node.js is required for the Nuxt dev server (Node 20+ recommended)." >&2; exit 1; }

if [[ ! -x "node_modules/.bin/nuxt" ]]; then
  echo "Installing frontend dependencies with Bun..."
  bun install
fi

echo "Starting PostgreSQL first..."
"${COMPOSE[@]}" up -d postgres --remove-orphans --renew-anon-volumes --force-recreate

# Persistent PostgreSQL volumes retain the password from their original init.
# Synchronize the aiw role with the current root .env password before the API/migrations start.
python3 scripts/sync_postgres_password.py

# Stop the old API so it never serves requests against a half-migrated schema.
"${COMPOSE[@]}" stop api >/dev/null 2>&1 || true

API_BUILD_ARGS=(--pull=false)  # never empty: bash 3.2 (macOS) rejects "${empty[@]}" under set -u
if [[ "$MODE" == "rebuild" ]]; then
  echo "Rebuilding the AI Warehouse API image..."
  API_BUILD_ARGS=(--pull)
fi
"${COMPOSE[@]}" build "${API_BUILD_ARGS[@]}" api

echo "Applying database migrations..."
"${COMPOSE[@]}" run --rm api alembic upgrade head

echo "Starting Qdrant and FastAPI..."
"${COMPOSE[@]}" up -d qdrant --remove-orphans
"${COMPOSE[@]}" up -d api --remove-orphans --force-recreate

echo "Waiting for FastAPI health endpoint at http://127.0.0.1:8000/health ..."
if ! python3 <<'PY'
import time
import urllib.error
import urllib.request

url = "http://127.0.0.1:8000/health"
for attempt in range(120):
    try:
        with urllib.request.urlopen(url, timeout=2) as response:
            if 200 <= response.status < 300:
                print("API is healthy.")
                raise SystemExit(0)
    except (urllib.error.URLError, TimeoutError, OSError):
        pass
    time.sleep(2)
print("API health check timed out after 240 seconds.")
raise SystemExit(1)
PY
then
  echo "ERROR: FastAPI did not become healthy. Recent container logs:" >&2
  "${COMPOSE[@]}" logs --tail=120 api postgres qdrant >&2 || true
  exit 1
fi

export NUXT_PUBLIC_API_BASE="${NUXT_PUBLIC_API_BASE:-http://localhost:8000}"
export NUXT_API_INTERNAL_BASE="${NUXT_API_INTERNAL_BASE:-http://127.0.0.1:8000}"
export NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=4096}"
export HOST="0.0.0.0"
export PORT="3000"

cat <<'INFO'

AI Warehouse development stack is ready.
  Frontend (Nuxt HMR): http://localhost:3000
  Backend API:         http://localhost:8000
  Backend docs:        http://localhost:8000/docs
  API health:          http://localhost:8000/health
  Qdrant:              http://localhost:6333

Edit Vue files and Nuxt will hot-reload automatically.
Press Ctrl+C to stop Nuxt. Backend containers remain running.
Use ./scripts/dev.sh --stop to stop PostgreSQL, Qdrant and API.
INFO

exec bun run dev
