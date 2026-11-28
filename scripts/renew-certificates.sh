#!/usr/bin/env bash
set -euo pipefail

# Set COMPOSE_FILE when using an override, for example:
# COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml ./scripts/renew-certificates.sh

docker compose --profile certbot run --rm certbot renew \
  --webroot -w /var/www/certbot --quiet

docker compose exec -T nginx nginx -t
docker compose exec -T nginx nginx -s reload
