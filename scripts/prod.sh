#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"
COMPOSE=(docker compose -f ../docker-compose.yml -f ../docker-compose.prod.yml)

usage() {
  cat <<'USAGE'
Build CatalogAI production Docker images (does not start containers).

Usage:
  ./prod.sh                 Build API and Nuxt production images
  ./prod.sh --no-cache      Build without Docker layer cache
  ./prod.sh --help          Show this help

Required files: .env and backend/.env (create them from the *.env.example files).
USAGE
}

NO_CACHE=()
case "${1:-}" in
  "") ;;
  --no-cache) NO_CACHE=(--no-cache) ;;
  --help|-h) usage; exit 0 ;;
  *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
esac

command -v docker >/dev/null 2>&1 || { echo "ERROR: Docker is required." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: Docker Compose v2 is required." >&2; exit 1; }
[[ -f ../.env ]] || { echo "ERROR: .env is missing. Run ./deploy.sh for first-time setup or copy .env.example to .env." >&2; exit 1; }
[[ -f ../backend/.env ]] || { echo "ERROR: backend/.env is missing. Copy backend/.env.example to backend/.env and configure secrets." >&2; exit 1; }

"${COMPOSE[@]}" config --quiet

echo "Building CatalogAI API and Nuxt production images..."
"${COMPOSE[@]}" build --pull "${NO_CACHE[@]}" api frontend

echo "Production images built successfully. Containers were not started."
