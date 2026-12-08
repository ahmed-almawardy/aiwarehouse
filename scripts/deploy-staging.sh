#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.staging.yml)

usage() {
  cat <<'USAGE'
Build and deploy the AI Warehouse staging stack.

Usage:
  ./scripts/deploy-staging.sh                 Build, migrate and deploy staging
  ./scripts/deploy-staging.sh --no-cache      Rebuild images without Docker cache
  ./scripts/deploy-staging.sh --skip-build    Use images already built locally
  ./scripts/deploy-staging.sh --help          Show this help

Requires production-grade staging secrets and a read-only SQL_AGENT_DATABASE_URL
in backend/.env. Persistent Docker volumes are never removed.
USAGE
}

NO_CACHE=0
SKIP_BUILD=0
while (($#)); do
  case "$1" in
    --no-cache) NO_CACHE=1 ;;
    --skip-build) SKIP_BUILD=1 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

command -v docker >/dev/null 2>&1 || { echo "ERROR: Docker is required." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: Docker Compose v2 is required." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: Python 3 is required." >&2; exit 1; }

python3 scripts/configure_env.py --mode production
"${COMPOSE[@]}" config --quiet

echo "Stopping any existing/restarting staging API before migrations..."
"${COMPOSE[@]}" stop api >/dev/null 2>&1 || true

if (( SKIP_BUILD == 0 )); then
  BUILD_ARGS=()
  if (( NO_CACHE == 1 )); then BUILD_ARGS+=(--no-cache); fi
  "${COMPOSE[@]}" build --pull "${BUILD_ARGS[@]}" api frontend
fi

echo "Starting staging PostgreSQL and Qdrant..."
"${COMPOSE[@]}" up -d postgres qdrant

wait_healthy() {
  local service="$1"
  local attempt state
  for attempt in $(seq 1 90); do
    state="$("${COMPOSE[@]}" ps --format json "$service" 2>/dev/null | python3 -c '
import json, sys
raw = sys.stdin.read().strip()
if not raw:
    print("")
else:
    try:
        obj = json.loads(raw)
        if isinstance(obj, list): obj = obj[0] if obj else {}
        print(obj.get("Health", ""))
    except json.JSONDecodeError:
        print("")
' || true)"
    [[ "$state" == "healthy" ]] && return 0
    sleep 2
  done
  echo "ERROR: $service did not become healthy." >&2
  "${COMPOSE[@]}" logs --tail=120 "$service" >&2 || true
  return 1
}

wait_healthy postgres
wait_healthy qdrant

echo "Applying Alembic migrations before API startup..."
"${COMPOSE[@]}" run --rm api alembic upgrade head

echo "Starting staging services..."
"${COMPOSE[@]}" up -d --remove-orphans
for service in api frontend nginx; do wait_healthy "$service"; done

cat <<'INFO'
AI Warehouse staging deployment is healthy.
Check the configured staging URL and use:
  docker compose -f docker-compose.yml -f docker-compose.staging.yml ps
  docker compose -f docker-compose.yml -f docker-compose.staging.yml logs -f
INFO
