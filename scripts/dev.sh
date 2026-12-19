#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.dev.yml)
# The backend: the API, the background-job worker (Celery: store imports, photo indexing, media clean-up, the nightly
# schedule) and what they use. Without the worker, jobs wait in Redis and never run.
BACKEND=(postgres qdrant redis api worker)
# ./scripts/dev-nofront.sh: the same backend, without Nuxt (run the frontend yourself).
NO_FRONTEND="${DEV_NO_FRONTEND:-0}"
SELF="./scripts/dev.sh"
[[ "$NO_FRONTEND" == "1" ]] && SELF="./scripts/dev-nofront.sh"

usage() {
  cat <<USAGE
AI Warehouse local development launcher

Usage:
  $SELF                 Start PostgreSQL, Qdrant, Redis, the API and the worker$([[ "$NO_FRONTEND" == "1" ]] || echo ", then Nuxt HMR")
  $SELF --rebuild-api   Rebuild the backend image (API and worker) before starting
  $SELF --logs          Follow the backend logs (API, worker, Redis, PostgreSQL, Qdrant)
  $SELF --stop          Stop the dev backend containers
  $SELF --help          Show this help

Frontend: http://localhost:3000$([[ "$NO_FRONTEND" == "1" ]] && echo " (not started by this script)")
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
  "${COMPOSE[@]}" stop worker api redis qdrant postgres
  echo "AI Warehouse development services stopped. Persistent volumes were kept."
  exit 0
fi

if [[ "$MODE" == "logs" ]]; then
  "${COMPOSE[@]}" logs -f --tail=150 "${BACKEND[@]}"
  exit 0
fi

if [[ "$NO_FRONTEND" != "1" ]]; then
  command -v bun >/dev/null 2>&1 || { echo "ERROR: Bun is required (https://bun.sh)." >&2; exit 1; }
  command -v node >/dev/null 2>&1 || { echo "ERROR: Node.js is required for the Nuxt dev server (Node 20+ recommended)." >&2; exit 1; }
  if [[ ! -x "node_modules/.bin/nuxt" ]]; then
    echo "Installing frontend dependencies with Bun..."
    bun install
  fi
fi

echo "Starting PostgreSQL first..."
"${COMPOSE[@]}" up -d postgres --remove-orphans --renew-anon-volumes --force-recreate

# Persistent PostgreSQL volumes retain the password from their original init.
# Synchronize the aiw role with the current root .env password before the API/migrations start.
python3 scripts/sync_postgres_password.py

# Stop the old API so it never serves requests against a half-migrated schema (and the old worker: it would run jobs
# against it, and an old worker drops jobs it does not know).
"${COMPOSE[@]}" stop worker >/dev/null 2>&1 || true
"${COMPOSE[@]}" stop api >/dev/null 2>&1 || true

API_BUILD_ARGS=(--pull=false)  # never empty: bash 3.2 (macOS) rejects "${empty[@]}" under set -u
if [[ "$MODE" == "rebuild" ]]; then
  echo "Rebuilding the AI Warehouse API image..."
  API_BUILD_ARGS=(--pull)
fi
"${COMPOSE[@]}" build "${API_BUILD_ARGS[@]}" api
# The worker is the same Dockerfile and code: its build comes from the API's layers (no second download).
"${COMPOSE[@]}" build --pull=false worker

echo "Applying database migrations..."
"${COMPOSE[@]}" run --rm api alembic upgrade head

echo "Starting Qdrant, Redis and FastAPI..."
"${COMPOSE[@]}" up -d qdrant redis --remove-orphans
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
  "${COMPOSE[@]}" logs --tail=120 api postgres qdrant redis >&2 || true
  exit 1
fi

# Always a fresh worker: it runs the current code and knows every job (it also restarts itself when backend code changes).
echo "Starting the background-job worker..."
"${COMPOSE[@]}" up -d worker --no-deps --force-recreate
echo "Waiting for the worker to answer..."
worker_ready=0
for _ in $(seq 1 60); do
  if "${COMPOSE[@]}" exec -T worker celery -A app.jobs.celery_app:celery_app inspect ping --timeout 5 >/dev/null 2>&1; then
    worker_ready=1
    break
  fi
  sleep 3
done
if [[ "$worker_ready" != "1" ]]; then
  echo "ERROR: The worker did not start. Background jobs (store imports, photo indexing) would wait forever. Recent logs:" >&2
  "${COMPOSE[@]}" logs --tail=120 worker redis >&2 || true
  exit 1
fi
echo "Worker is ready."

if [[ "$NO_FRONTEND" == "1" ]]; then
  cat <<'INFO'

AI Warehouse development backend is ready.
  Backend API:         http://localhost:8000
  Backend docs:        http://localhost:8000/docs
  API health:          http://localhost:8000/health
  Qdrant:              http://localhost:6333
  Worker:              running (./scripts/dev-nofront.sh --logs)

Start the frontend yourself (for example: bun run dev).
Use ./scripts/dev-nofront.sh --stop to stop the backend containers.
INFO
  exit 0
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
  Worker:              running (./scripts/dev.sh --logs)

Edit Vue files and Nuxt will hot-reload automatically.
Press Ctrl+C to stop Nuxt. Backend containers remain running.
Use ./scripts/dev.sh --stop to stop PostgreSQL, Qdrant, Redis, the API and the worker.
INFO

exec bun run dev
