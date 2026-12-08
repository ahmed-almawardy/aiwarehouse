#!/usr/bin/env bash
# Shared by scripts/certbot-issue.sh and scripts/certbot-renew.sh (host nginx + Certbot in Docker).
# Every path can be overridden through the environment.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE_CERTBOT="${COMPOSE_FILE_CERTBOT:-$ROOT/docker-compose.certbot.yml}"
export LETSENCRYPT_DIR="${LETSENCRYPT_DIR:-/etc/letsencrypt}"
export CERTBOT_WEBROOT="${CERTBOT_WEBROOT:-/var/www/certbot}"
export CERTBOT_WORK_DIR="${CERTBOT_WORK_DIR:-/var/lib/letsencrypt}"
export CERTBOT_LOG_DIR="${CERTBOT_LOG_DIR:-/var/log/letsencrypt}"
NGINX_SITE="${NGINX_SITE:-/etc/nginx/conf.d/aiwarehouse.conf}"
NGINX_SNIPPETS_DIR="${NGINX_SNIPPETS_DIR:-/etc/nginx/snippets}"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

require_root() {
  [[ "$(id -u)" -eq 0 ]] || die "run as root (sudo): it writes $LETSENCRYPT_DIR and the nginx configuration."
}

require_docker() {
  command -v docker >/dev/null 2>&1 || die "docker is not installed."
  docker compose version >/dev/null 2>&1 || die "the Docker Compose plugin (docker compose) is not installed."
}

certbot_run() {
  mkdir -p "$LETSENCRYPT_DIR" "$CERTBOT_WEBROOT" "$CERTBOT_WORK_DIR" "$CERTBOT_LOG_DIR"
  docker compose -f "$COMPOSE_FILE_CERTBOT" run --rm certbot "$@"
}

# Check the configuration, then reload host nginx without dropping connections.
reload_nginx() {
  nginx -t >/dev/null 2>&1 || { nginx -t; return 1; }
  if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet nginx 2>/dev/null; then
    systemctl reload nginx
  else
    nginx -s reload
  fi
  log "nginx reloaded."
}
