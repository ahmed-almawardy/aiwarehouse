# AI Warehouse load tests (Locust)

Heavy load tests for the API and the dashboard's realtime socket, judged on the **95th and 99th percentile**
response times and the failure ratio. The run exits with code `1` when any budget is exceeded, so it can gate CI.

## What it simulates

| Simulated user | Share | Traffic |
|---|---|---|
| `DashboardReader` | 6 | Product list (search, stock filter, paging), product inventory, barcode scan, duplicate check, merchants, dashboard, stock analytics, notifications, withdrawals, barcode preview, an occasional sign-in |
| `RealtimeUser` | 3 | One WebSocket per user with RPC commands: `products.list`, `dashboard.snapshot`, `merchants.list`, `notifications.list` |
| `InventoryWriter` | 1 | Opt-in (`LOAD_WRITES=1`): Add inventory (product + 1–3 variants + photos in one transaction), then the same product again, which must be rejected with `409` |

Users of one account share its session, as signed-in dashboard users do. Sign-in (Argon2, the most CPU-expensive
endpoint) is measured through an occasional re-login.

## Setup

```bash
# 1. Tooling, in its own virtualenv (kept out of the API image)
python -m venv .venv-load && .venv-load/bin/pip install -r loadtests/requirements.txt

# 2. A realistic catalogue and an account pool (never against production)
cd backend
LOADTEST_PASSWORD='choose-a-password' python -m scripts.seed_loadtest --products 2000 --variants 3 --accounts 20
cd ..
```

## Run

```bash
export LOAD_EMAIL='loadtest-{n:02d}@aiwarehouse-load.com' LOAD_ACCOUNTS=20 LOAD_PASSWORD='choose-a-password'

# Profiles: smoke | load | stress (heavy, up to 1000 users) | spike | soak; LOAD_SCALE multiplies the user counts
LOAD_PROFILE=stress LOAD_WRITES=1 .venv-load/bin/locust -f loadtests/locustfile.py --config loadtests/locust.conf

# Or choose users/rate/duration yourself
LOAD_PROFILE=manual .venv-load/bin/locust -f loadtests/locustfile.py --config loadtests/locust.conf -u 200 -r 20 --run-time 5m
```

For the web UI and live p95/p99 charts, add `--headless false` and open http://localhost:8089.
Use `--host https://your-server` to test another environment.

Results go to `loadtests/results/`: `report.html` (charts), CSV files (`*_stats.csv` with p50…p100, `*_stats_history.csv`)
and a JSON summary (`LOAD_SUMMARY`, default `loadtest-summary.json`) listing every endpoint's p95/p99 and each breach.

| Profile | Stages (users, before `LOAD_SCALE`) |
|---|---|
| `smoke` | 5 for 1 min |
| `load` | 50 for 2 min, then 200 until 10 min |
| `stress` | 100 → 300 → 600 → 1000, 3 min each |
| `spike` | 50, then a jump to 800 for 2 min, back to 50 |
| `soak` | 200 for 1 hour |

## Budgets

| Variable | Default | Applies to |
|---|---|---|
| `LOAD_P95_MS` / `LOAD_P99_MS` | 500 / 1000 | Reads (GET and WebSocket commands), overall and per endpoint |
| `LOAD_WRITE_P95_MS` / `LOAD_WRITE_P99_MS` | 2000 / 4000 | Writes (every POST: sign-in, product creation) |
| `LOAD_MAX_FAIL_RATIO` | 0.01 | Overall and per endpoint |
| `LOAD_MIN_SAMPLES` | 50 | Per-endpoint budgets apply only above this many requests |

## Baseline (local, 2 vCPUs shared by the API, PostgreSQL and Locust, 2,000 products × 3 variants)

| Users | Workers | Throughput | p95 | p99 | Failures |
|---|---|---|---|---|---|
| 25 | 2 | 14 req/s | 250 ms | 600 ms | 0 |
| 60 | 2 | 31 req/s | 910 ms | 1.9 s | 0 |
| 200 | 2 | 39 req/s | 9.1 s | 15 s | 0.1 % |

On this machine the API is CPU-bound at about 35–40 req/s, so p95/p99 hold up to roughly 25–40 concurrent users.
Run the profiles on production-sized hardware with the database on its own host, and size `WEB_CONCURRENCY`
(uvicorn workers, about one per core) and `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` from the results
(see `backend/.env.production.example`).

Clean up afterwards with `cd backend && python -m scripts.seed_loadtest --cleanup` (photos created by
`InventoryWriter` stay in the media folder).
