# AI Warehouse: migrate the Nuxt frontend from Node/npm to Bun

This bundle contains only the files that need to be replaced. Paths are relative to the AI Warehouse project root.

## Included files

- `nuxt.config.ts`
- `package.json`
- `Dockerfile.frontend`
- `docker-compose.yml`
- `playwright.config.ts`
- `scripts/dev.sh`
- `scripts/dev-nofront.sh`
- `scripts/check-frontend-imports.mjs`
- `scripts/check-frontend-regressions.mjs`

## 1. Install Bun

Use the current pinned project version, Bun 1.4.5:

```bash
curl -fsSL https://bun.com/install | bash
source ~/.bashrc
bun --version
```

## 2. Generate Bun's lockfile

From the project root, after replacing `package.json`:

```bash
rm -rf node_modules
bun install
```

Bun can read the existing npm `package-lock.json` (lockfile version 3), but it writes its own `bun.lock`. The project `postinstall` runs `nuxt prepare` explicitly through Bun. Review the install output for blocked dependency lifecycle scripts. Only trust a package when you know its install script is required:

```bash
bun pm untrusted
bun pm trust PACKAGE_NAME
```

After `bun install` succeeds and the project has been checked, remove `package-lock.json` and commit `bun.lock`. Do not commit both lockfiles as competing sources of dependency versions.

## 3. Run locally

```bash
bun --bun run dev
```

The supplied `scripts/dev.sh` also starts PostgreSQL, Qdrant, and FastAPI, then starts Nuxt using Bun:

```bash
./scripts/dev.sh
```

## 4. Build and run production locally

```bash
bun --bun run build
bun run ./.output/server/index.mjs
```

Nuxt's Nitro Bun preset is set in `nuxt.config.ts`. Nuxt type checking is set to run during production builds; run `bun --bun run typecheck` separately when you want an early check without building.

## 5. Run Playwright with Bun

Playwright's Bun runtime support was added in Playwright 1.65. The package version is raised to `^1.65.0` in this bundle.

```bash
bun run test:e2e
```

The Playwright web server command is also changed to start Nuxt with `bun --bun`.

## 6. Build and deploy with Docker

The frontend Dockerfile now uses `oven/bun:1.4.5` for both build and runtime. The Docker Compose health check now uses Bun instead of Node.

```bash
./scripts/prod.sh --no-cache
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

FastAPI remains Python/Uvicorn. PostgreSQL, Qdrant, and Nginx are unchanged.

## 7. Upgrading an existing server

Unzip a new version into a **fresh folder**, then copy your `.env`, `backend/.env` and `backend/data/` across.
If you unzip over the old folder instead, remove what newer versions renamed or deleted first:

```bash
./scripts/remove-obsolete-files.sh          # lists obsolete files
./scripts/remove-obsolete-files.sh --yes    # removes them (a leftover old migration causes "Multiple head revisions")
```

The Docker Compose project is named `aiwarehouse` (it used to be named after the old product name). Docker prefixes
volumes with that name, so a server set up before the rename must copy its data volumes once, with the stack stopped:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml down      # never with -v
./scripts/migrate-docker-volumes.sh                                       # add --force if the new database was already created empty
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d     # migrations run on start; check your data
```

After upgrading, rebuild and start everything: the stack has a `redis` service and a `worker` service (next section).

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build   # or with docker-compose.prod.yml
docker compose ps                                                              # redis, worker: healthy
```

HTTPS with nginx on the instance: see `deploy/nginx/host/README.md`.

## 8. Background jobs (Celery + Redis)

Slow work runs off the request, so saving a product returns at once:

- **Photo search indexing:** DINOv2 vectors are written to Qdrant after a product is added or edited, a photo is added, or a request is approved.
- **Clean-up after a product is deleted:** its photo folder, barcode files and search vectors are removed.

The API queues a job in Redis and the `worker` service (Celery) runs it. The `worker` uses the API image, settings and data folders.

- **Retries:** a failed job is retried with growing pauses (up to `BACKGROUND_JOB_MAX_RETRIES`).
- **Lost jobs:** a job whose worker dies goes back to the queue.
- **Redis unreachable (or `BACKGROUND_JOBS_MODE=inline`):** jobs run inside the API process instead, so the work is never lost.

Every job is recorded in the `background_jobs` table: its name, status (`queued`, `running`, `retrying`, `succeeded` or `failed`), runner, attempts, result or error, the product it is about, who started it and the timestamps. The history is not shown in the dashboard. The worker deletes finished jobs older than `BACKGROUND_JOB_HISTORY_DAYS` (default 90) every night at 03:30.

```bash
docker compose logs -f worker
docker compose exec postgres psql -U aiw ai_warehouse -c \
  "select name, status, attempts, error, queued_at from background_jobs order by queued_at desc limit 20"
```

Settings (`backend/.env`, see `.env.production.example`):

- `CELERY_BROKER_URL`: Compose sets it to `redis://redis:6379/0`.
- `BACKGROUND_JOBS_MODE`: `celery` or `inline`.
- `BACKGROUND_JOB_MAX_RETRIES`
- `BACKGROUND_JOB_HISTORY_DAYS`
- `CELERY_CONCURRENCY` (root `.env`, default 2): the number of jobs the worker runs at once.

Run one `worker` container: it also runs the nightly schedule.

Locally, without Docker:

```bash
redis-server &
cd backend && celery -A app.jobs.celery_app:celery_app worker -B --loglevel=INFO
```

## Important notes

- `bun.lock` is intentionally not included. Generate it with `bun install` in the project root after extracting these files. This avoids supplying a lockfile that has not been generated by Bun against your exact registry/platform state.
- `node_modules` is intentionally not included. Reinstall it with Bun as shown above.
- `@types/node` remains in `package.json` because it supplies TypeScript declarations for Node-compatible APIs used by Nuxt and its tooling; it does not mean the production server is run by Node.
- The production Nuxt container now runs the Nitro output with Bun. FastAPI continues to run on Python.
- Full Nuxt build and browser tests were not run in this environment because Bun and the project dependency tree are not installed here. Validate them on your project machine before deploying.
