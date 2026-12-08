# HTTPS with host nginx (Certbot in Docker)

For this layout:

| Part | Runs | Reached by nginx at |
|---|---|---|
| nginx | on the instance | — |
| Nuxt frontend | on the instance (`bun .output/server/index.mjs`) | `127.0.0.1:3000` |
| FastAPI, PostgreSQL, Qdrant | `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d` | `127.0.0.1:8000` (published by `docker-compose.dev.yml`) |
| Certbot | Docker, on demand (`docker-compose.certbot.yml`) | writes `/etc/letsencrypt`, `/var/www/certbot` on the host |

## 1. Create the certificate (once)

Point the DNS records at the instance and open ports 80 and 443, then:

```bash
sudo ./scripts/certbot-issue.sh -d example.com -d www.example.com -m admin@example.com
```

It installs `/etc/nginx/snippets/aiwarehouse-routes.conf` and `/etc/nginx/conf.d/aiwarehouse.conf` (HTTP first, to answer
the Let's Encrypt check), requests the certificate, switches the site to HTTPS (HTTP → HTTPS redirect, HTTP/2, HSTS),
checks the configuration with `nginx -t` and reloads nginx. If nginx rejects a step, the previous site file is put back.

- `--staging` tries the whole flow against the Let's Encrypt test server first (no rate limits, untrusted certificate).
- `--api-port` / `--frontend-port` if the API or Nuxt listen elsewhere.
- `--no-nginx` only requests the certificate, when you keep your own nginx site. That site must serve
  `location ^~ /.well-known/acme-challenge/ { root /var/www/certbot; }` on port 80.
- Running it again is safe: it keeps a valid certificate and adds new `-d` names to it.
- Set `FRONTEND_ORIGINS=https://example.com,https://www.example.com` for the API (root `.env`) and restart it.

## 2. Renew automatically

```bash
sudo ./scripts/certbot-renew.sh --install     # systemd timer (or cron), twice a day
sudo ./scripts/certbot-renew.sh --dry-run     # test a renewal now
sudo ./scripts/certbot-renew.sh --status      # schedule + expiry dates
```

Certbot renews a certificate in its last 30 days; nginx is reloaded only when one was actually renewed.
Logs: `journalctl -u aiwarehouse-certbot-renew.service` (systemd) or `/var/log/aiwarehouse-certbot-renew.log` (cron).
