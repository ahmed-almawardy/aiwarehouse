#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.prod.yml)

usage() {
  cat <<'USAGE'
Build and deploy AI Warehouse production containers.

Usage:
  ./deploy.sh                 Initialize local env if needed, build, migrate and deploy
  ./deploy.sh --no-cache      Rebuild production images without Docker cache
  ./deploy.sh --skip-build    Deploy already-built production images
  ./deploy.sh --help          Show this help

This script preserves Docker volumes and never runs `down -v`.
USAGE
}

NO_CACHE=0
SKIP_BUILD=0
SHOW_LOGS=0
while (($#)); do
  case "$1" in
    --no-cache) NO_CACHE=1 ;;
    --skip-build) SKIP_BUILD=1 ;;
    --logs) SHOW_LOGS=1 ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

command -v docker >/dev/null 2>&1 || { echo "ERROR: Docker is required." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: Docker Compose v2 is required." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: Python 3 is required for secure first-run secret generation." >&2; exit 1; }

# Create environment files once; never overwrite existing credentials.
python3 <<'PY'
from pathlib import Path
import base64
import os
import secrets


def read(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


def value(lines: list[str], key: str) -> str | None:
    prefix = key + "="
    for line in lines:
        if line.startswith(prefix):
            return line[len(prefix):]
    return None


def set_value(lines: list[str], key: str, new_value: str) -> list[str]:
    prefix = key + "="
    for i, line in enumerate(lines):
        if line.startswith(prefix):
            lines[i] = prefix + new_value
            return lines
    lines.append(prefix + new_value)
    return lines


def initialize(path: Path, example: Path, generated: dict[str, str]) -> list[str]:
    if not path.exists():
        if not example.exists():
            raise SystemExit(f"Missing template: {example}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(example.read_text())
    lines = read(path)
    changed = False
    for key, generated_value in generated.items():
        current = value(lines, key)
        if not current or current.startswith("replace-with-"):
            lines = set_value(lines, key, generated_value)
            changed = True
    if changed or not path.exists():
        path.write_text("\n".join(lines).rstrip() + "\n")
    os.chmod(path, 0o600)
    return lines

root = Path.cwd()

root_lines = initialize(
    root / ".env",
    root / ".env.example",
    {"POSTGRES_PASSWORD": secrets.token_urlsafe(36)},
)
backend_lines = initialize(
    root / "backend/.env",
    root / "backend/.env.example",
    {
        "JWT_SECRET": secrets.token_urlsafe(64),
        "ADMIN_SESSION_SECRET": secrets.token_urlsafe(64),
        "SESSION_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"),
    },
)

# Security guard: do not let production deploy proceed with development auth bypass.
if value(backend_lines, "DEV_AUTH_BYPASS") and value(backend_lines, "DEV_AUTH_BYPASS").lower() in {"1", "true", "yes", "on"}:
    raise SystemExit("ERROR: backend/.env has DEV_AUTH_BYPASS enabled; disable it before deployment.")
for key in ("JWT_SECRET", "ADMIN_SESSION_SECRET", "SESSION_ENCRYPTION_KEY"):
    secret = value(backend_lines, key) or ""
    if not secret or secret.startswith("replace-with-"):
        raise SystemExit(f"ERROR: backend/.env must contain a strong {key} value.")

print("Environment files are ready (permissions set to 0600); existing values were preserved.")
PY

"${COMPOSE[@]}" config --quiet

if (( SKIP_BUILD == 0 )); then
  BUILD_ARGS=()
  if (( NO_CACHE == 1 )); then
    BUILD_ARGS+=(--no-cache)
  fi
  ./scripts/prod.sh "${BUILD_ARGS[@]}"
fi

compose_health() {
  local service="$1"
  local output
  output="$("${COMPOSE[@]}" ps --format json "$service" 2>/dev/null || true)"
  HEALTH_JSON="$output" python3 - <<'PYHEALTH'
import json
import os
raw = os.environ.get("HEALTH_JSON", "").strip()
if not raw:
    print("")
    raise SystemExit(0)
try:
    decoded = json.loads(raw)
    objects = decoded if isinstance(decoded, list) else [decoded]
except json.JSONDecodeError:
    objects = []
    for line in raw.splitlines():
        try:
            objects.append(json.loads(line))
        except json.JSONDecodeError:
            pass
print(str(objects[0].get("Health", "")) if objects else "")
PYHEALTH
}

echo "Starting PostgreSQL and Qdrant..."
"${COMPOSE[@]}" up -d postgres qdrant


#if [[ $SHOW_LOGS == 1 ]]; then
#  "${COMPOSE[@]}" logs -f --tail=150 postgres qdrant api
#  exit 0
#fi

echo "Waiting for PostgreSQL and Qdrant health checks..."
for attempt in $(seq 1 90); do
  postgres_state="$(compose_health postgres)"
  qdrant_state="$(compose_health qdrant)"
  if [[ "$postgres_state" == "healthy" && "$qdrant_state" == "healthy" ]]; then
    break
  fi
  if (( attempt == 90 )); then
    echo "ERROR: PostgreSQL/Qdrant did not become healthy." >&2
    "${COMPOSE[@]}" logs --tail=120 postgres qdrant >&2 || true
    exit 1
  fi
  sleep 2
done

# Run migrations as a one-off process before starting the API service.
echo "Applying Alembic migrations..."
"${COMPOSE[@]}" run --rm api alembic upgrade head

echo "Starting production services..."
"${COMPOSE[@]}" up -d --remove-orphans

echo "Waiting for API, frontend and Nginx..."
for attempt in $(seq 1 90); do
  api_state="$(compose_health api)"
  frontend_state="$(compose_health frontend)"
  nginx_state="$(compose_health nginx)"
  if [[ "$api_state" == "healthy" && "$frontend_state" == "healthy" && "$nginx_state" == "healthy" ]]; then
    break
  fi
  if (( attempt == 90 )); then
    echo "ERROR: services did not become healthy. Recent logs follow:" >&2
    "${COMPOSE[@]}" logs --tail=150 api frontend nginx >&2 || true
    exit 1
  fi
  sleep 2
done

HTTP_PORT="$(grep -E '^HTTP_PORT=' .env | tail -1 | cut -d= -f2- || true)"
HTTP_PORT="${HTTP_PORT:-8080}"
cat <<INFO

AI Warehouse production services are healthy.
  URL:       http://localhost:${HTTP_PORT}
  Dashboard: http://localhost:${HTTP_PORT}/admin/dashboard
  Users:     http://localhost:${HTTP_PORT}/admin/users
  Chat:      Open Team Chat from inside the dashboard

IMPORTANT: The bundled production Nginx config currently uses HTTP until you
configure a real domain and enable its TLS server block. Do not expose this
HTTP-only setup to the public Internet with secure cookies disabled.

Useful commands:
  docker compose -f docker-compose.yml -f docker-compose.prod.yml logs -f
  docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
INFO
