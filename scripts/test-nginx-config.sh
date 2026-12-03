#!/usr/bin/env bash
set -euo pipefail

ENVIRONMENT="${1:-dev}"
# Nginx resolves literal upstream hostnames while loading the configuration.
# Add throwaway loopback entries so syntax checks do not require running API/Nuxt
# containers. This is config parsing only; it does not exercise live routing.
RUN_ARGS=(run --rm --no-deps --add-host api:127.0.0.1 --add-host frontend:127.0.0.1 nginx nginx -t)
case "$ENVIRONMENT" in
  dev)
    docker compose "${RUN_ARGS[@]}"
    ;;
  staging)
    docker compose -f docker-compose.yml -f docker-compose.staging.yml \
      "${RUN_ARGS[@]}"
    ;;
  production|prod)
    docker compose -f docker-compose.yml -f docker-compose.prod.yml \
      "${RUN_ARGS[@]}"
    ;;
  *)
    echo "Usage: $0 [dev|staging|production]" >&2
    exit 2
    ;;
esac
