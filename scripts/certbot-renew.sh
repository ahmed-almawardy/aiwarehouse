#!/usr/bin/env bash
# Renew the Let's Encrypt certificates of AI Warehouse (Certbot in Docker, HOST nginx).
#
#   sudo ./scripts/certbot-renew.sh               renew what is due (< 30 days left); reload nginx only if renewed
#   sudo ./scripts/certbot-renew.sh --dry-run     test renewal against the Let's Encrypt test server
#   sudo ./scripts/certbot-renew.sh --install     run it automatically twice a day (systemd timer, or cron)
#   sudo ./scripts/certbot-renew.sh --uninstall   remove the schedule
#   sudo ./scripts/certbot-renew.sh --status      show the schedule and the certificates' expiry dates
set -euo pipefail
# shellcheck source=scripts/certbot-common.sh
source "$(dirname "${BASH_SOURCE[0]}")/certbot-common.sh"

UNIT=aiwarehouse-certbot-renew
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
CRON_FILE="${CRON_FILE:-/etc/cron.d/$UNIT}"
LOG_FILE="${LOG_FILE:-/var/log/$UNIT.log}"
SELF="$ROOT/scripts/certbot-renew.sh"
FLAG=".aiwarehouse-renewed"   # written by Certbot's deploy hook inside $LETSENCRYPT_DIR when a certificate changed

has_systemd() { command -v systemctl >/dev/null 2>&1 && [[ -d /run/systemd/system ]]; }

renew() {
  local extra=("$@")
  require_root
  require_docker
  # One renewal at a time (the timer and a manual run must not overlap).
  exec 9>"/run/lock/$UNIT.lock" 2>/dev/null || exec 9>"/tmp/$UNIT.lock"
  flock -n 9 || die "another renewal is already running."
  rm -f "$LETSENCRYPT_DIR/$FLAG"
  log "Checking certificates for renewal"
  certbot_run renew --webroot -w /var/www/certbot --non-interactive \
    --deploy-hook "touch /etc/letsencrypt/$FLAG" "${extra[@]}"
  if [[ -f "$LETSENCRYPT_DIR/$FLAG" ]]; then
    rm -f "$LETSENCRYPT_DIR/$FLAG"
    log "A certificate was renewed; reloading nginx so it serves the new one."
    reload_nginx
  else
    log "Nothing renewed (certificates are not due yet)."
  fi
}

install_schedule() {
  require_root
  [[ -x "$SELF" ]] || chmod +x "$SELF"
  if has_systemd; then
    cat > "$SYSTEMD_DIR/$UNIT.service" <<EOF
[Unit]
Description=Renew AI Warehouse Let's Encrypt certificates (Certbot in Docker) and reload nginx
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=$SELF
EOF
    cat > "$SYSTEMD_DIR/$UNIT.timer" <<EOF
[Unit]
Description=Twice-daily renewal of AI Warehouse certificates

[Timer]
OnCalendar=*-*-* 03,15:17:00
RandomizedDelaySec=1h
Persistent=true

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now "$UNIT.timer"
    log "Installed systemd timer $UNIT.timer (twice a day). Logs: journalctl -u $UNIT.service"
  else
    command -v crontab >/dev/null 2>&1 || [[ -d "$(dirname "$CRON_FILE")" ]] || die "neither systemd nor cron is available."
    echo "17 3,15 * * * root $SELF >> $LOG_FILE 2>&1" > "$CRON_FILE"
    chmod 644 "$CRON_FILE"
    log "Installed cron job $CRON_FILE (twice a day). Log: $LOG_FILE"
  fi
}

uninstall_schedule() {
  require_root
  if has_systemd && [[ -f "$SYSTEMD_DIR/$UNIT.timer" ]]; then
    systemctl disable --now "$UNIT.timer" || true
    rm -f "$SYSTEMD_DIR/$UNIT.timer" "$SYSTEMD_DIR/$UNIT.service"
    systemctl daemon-reload
  fi
  rm -f "$CRON_FILE"
  log "Automatic renewal removed."
}

status() {
  if has_systemd && [[ -f "$SYSTEMD_DIR/$UNIT.timer" ]]; then systemctl list-timers "$UNIT.timer" --no-pager || true
  elif [[ -f "$CRON_FILE" ]]; then echo "cron: $(cat "$CRON_FILE")"
  else echo "No automatic renewal installed (run: sudo $SELF --install)."; fi
  require_docker
  certbot_run certificates
}

case "${1:-}" in
  "") renew --quiet ;;
  --dry-run) renew --dry-run ;;
  --install) install_schedule ;;
  --uninstall) uninstall_schedule ;;
  --status) status ;;
  -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) die "unknown option: $1 (see --help)" ;;
esac
