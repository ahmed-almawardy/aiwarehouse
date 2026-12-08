#!/usr/bin/env bash
# Create a Let's Encrypt certificate for AI Warehouse behind HOST nginx (Certbot runs in Docker).
#
#   sudo ./scripts/certbot-issue.sh -d example.com -d www.example.com -m admin@example.com
#
# Steps: 1) install the nginx routes and an HTTP site that answers the Let's Encrypt challenge,
#        2) request the certificate (webroot), 3) switch the site to HTTPS and reload nginx.
# Then schedule renewals once:  sudo ./scripts/certbot-renew.sh --install
set -euo pipefail
# shellcheck source=scripts/certbot-common.sh
source "$(dirname "${BASH_SOURCE[0]}")/certbot-common.sh"

usage() {
  cat <<EOF
Usage: sudo $0 -d DOMAIN [-d DOMAIN ...] -m EMAIL [options]

  -d, --domain DOMAIN     DNS name for the certificate (repeat for www.); the first one names the certificate
  -m, --email EMAIL       Let's Encrypt account e-mail (expiry warnings)
      --staging           Use the Let's Encrypt test server (untrusted certificate; for trying the setup)
      --api-port PORT     FastAPI port published on 127.0.0.1 by Docker (default 8000)
      --frontend-port P   Nuxt port on the instance (default 3000)
      --no-nginx          Only request the certificate; you manage the nginx site yourself
                          (it must serve /.well-known/acme-challenge/ from $CERTBOT_WEBROOT)
  -h, --help              Show this help

Environment overrides: NGINX_SITE ($NGINX_SITE), NGINX_SNIPPETS_DIR, LETSENCRYPT_DIR, CERTBOT_WEBROOT.
EOF
}

DOMAINS=() EMAIL="" STAGING=0 API_PORT=8000 FRONTEND_PORT=3000 MANAGE_NGINX=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--domain) DOMAINS+=("${2:?missing domain}"); shift 2 ;;
    -m|--email) EMAIL="${2:?missing e-mail}"; shift 2 ;;
    --staging) STAGING=1; shift ;;
    --api-port) API_PORT="${2:?missing port}"; shift 2 ;;
    --frontend-port) FRONTEND_PORT="${2:?missing port}"; shift 2 ;;
    --no-nginx) MANAGE_NGINX=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
done

[[ ${#DOMAINS[@]} -gt 0 ]] || { usage >&2; die "at least one -d DOMAIN is required."; }
[[ "$EMAIL" == *@*.* ]] || die "a valid -m EMAIL is required."
for domain in "${DOMAINS[@]}"; do
  [[ "$domain" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ && "$domain" == *.* ]] || die "invalid domain: $domain"
done
[[ "$API_PORT" =~ ^[0-9]+$ && "$FRONTEND_PORT" =~ ^[0-9]+$ ]] || die "ports must be numbers."
require_root
require_docker
CERT_NAME="${DOMAINS[0]}"
CERT_DIR="$LETSENCRYPT_DIR/live/$CERT_NAME"

for domain in "${DOMAINS[@]}"; do
  getent hosts "$domain" >/dev/null 2>&1 || log "Warning: $domain does not resolve yet; Let's Encrypt must reach this server on port 80."
done

# Fill a site template and install it; on an nginx error the previous site file is put back.
install_site() {
  local template="$1" previous=""
  if [[ -f "$NGINX_SITE" ]]; then
    previous="$(mktemp)"; cp "$NGINX_SITE" "$previous"
    grep -q 'managed by AI Warehouse' "$NGINX_SITE" || cp "$NGINX_SITE" "$NGINX_SITE.bak.$(date +%Y%m%d%H%M%S)"
  fi
  mkdir -p "$(dirname "$NGINX_SITE")"
  sed -e "s|__DOMAINS__|${DOMAINS[*]}|g" -e "s|__CERT_NAME__|$CERT_NAME|g" \
      -e "s|__API_PORT__|$API_PORT|g" -e "s|__FRONTEND_PORT__|$FRONTEND_PORT|g" \
      -e "s|__WEBROOT__|$CERTBOT_WEBROOT|g" -e "s|__LETSENCRYPT_DIR__|$LETSENCRYPT_DIR|g" \
      -e "s|__SNIPPETS_DIR__|$NGINX_SNIPPETS_DIR|g" "$template" > "$NGINX_SITE"
  # Instances without IPv6 cannot open [::] sockets: keep only the IPv4 listeners there.
  [[ -f /proc/net/if_inet6 ]] || sed -i '/listen \[::\]/d' "$NGINX_SITE"
  # nginx older than 1.25.1 has no "http2 on;": it takes HTTP/2 on the listen line instead.
  local version; version="$(nginx -v 2>&1 | sed -n 's|.*nginx/\([0-9.]*\).*|\1|p')"
  if [[ -n "$version" ]] && [[ "$(printf '%s\n1.25.1\n' "$version" | sort -V | head -1)" != "1.25.1" ]]; then
    sed -i -e '/^ *http2 on;/d' -e 's/listen \(.*\)443 ssl;/listen \1443 ssl http2;/' "$NGINX_SITE"
  fi
  if ! reload_nginx; then
    if [[ -n "$previous" ]]; then cp "$previous" "$NGINX_SITE"; else rm -f "$NGINX_SITE"; fi
    reload_nginx || true
    die "nginx rejected $NGINX_SITE; the previous configuration was restored."
  fi
  [[ -z "$previous" ]] || rm -f "$previous"
}

mkdir -p "$CERTBOT_WEBROOT" "$LETSENCRYPT_DIR"
if [[ $MANAGE_NGINX -eq 1 ]]; then
  command -v nginx >/dev/null 2>&1 || die "nginx is not installed on this instance (use --no-nginx to only request the certificate)."
  # The shared routes (/api, /media, WebSocket, Nuxt) for host nginx.
  mkdir -p "$NGINX_SNIPPETS_DIR"
  # shellcheck disable=SC2016 # $connection_upgrade is nginx syntax, not a shell variable
  sed -e 's/\$connection_upgrade/$aiwarehouse_connection_upgrade/g' -e "s|root /var/www/certbot;|root $CERTBOT_WEBROOT;|" \
    "$ROOT/deploy/nginx/snippets/aiwarehouse-proxy-routes.conf" > "$NGINX_SNIPPETS_DIR/aiwarehouse-routes.conf"
  if [[ ! -f "$CERT_DIR/fullchain.pem" ]]; then
    log "Installing the HTTP site for the Let's Encrypt challenge: $NGINX_SITE"
    install_site "$ROOT/deploy/nginx/host/aiwarehouse-http.conf.template"
  fi
fi

log "Requesting the certificate for: ${DOMAINS[*]}"
args=(certonly --webroot -w /var/www/certbot --cert-name "$CERT_NAME" --email "$EMAIL"
      --agree-tos --no-eff-email --non-interactive --keep-until-expiring --expand)
for domain in "${DOMAINS[@]}"; do args+=(-d "$domain"); done
[[ $STAGING -eq 0 ]] || args+=(--staging)
certbot_run "${args[@]}"
[[ -f "$CERT_DIR/fullchain.pem" && -f "$CERT_DIR/privkey.pem" ]] || die "Certbot finished but $CERT_DIR has no certificate."

if [[ $MANAGE_NGINX -eq 1 ]]; then
  log "Switching $NGINX_SITE to HTTPS"
  install_site "$ROOT/deploy/nginx/host/aiwarehouse-https.conf.template"
else
  log "Certificate ready. Point your nginx site at $CERT_DIR/fullchain.pem and privkey.pem, then reload nginx."
fi

log "Done: https://$CERT_NAME is served with the Let's Encrypt certificate."
log "Next (once): sudo $ROOT/scripts/certbot-renew.sh --install   # renews automatically twice a day"
