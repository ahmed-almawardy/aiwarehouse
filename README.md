# AI Warehouse product details

In **Product inventory**, open **Add product** or **Edit product** and expand **Product Details**.
The four fields are optional. Select an existing manufacturer or subcategory, or choose Add to create a reusable
option immediately. Cancelling the product leaves newly created options available. Subcategories are scoped to
the category. Each category includes General. Nothing is assigned automatically.

- Products store nullable `manufacturer_id` and `subcategory_id` UUIDs. The database checks that the subcategory belongs to the product category.
- `finish_type` accepts up to 160 characters. `country_of_origin` stores an ISO 3166-1 alpha-2 code.
  The picker includes 249 countries and territories. It searches Arabic and English names and codes and uses bundled SVG flags.
- Clearing a field on edit sends null. An omitted field on PATCH stays unchanged except that changing category clears any previous subcategory.
- `bullets_ar` and `bullets_en` are the numbered lists under the Arabic and English descriptions: ordered lists of texts, empty when there are
  none (up to 200 each, 1,000 characters a bullet). Sending one replaces that list and leaves the other alone. `GET` returns them with the product.
- **Features & Attributes** (its own section under Dimensions, all optional): `recommended_use`, `special_features`, `included_components` and
  `care_instructions` accept up to 100 characters each; `assembly_required` is true, false or null (nobody said).
- `attributes` is the product's own ordered list, sent as `[{"attribute_id": "…", "value": "220 V"}]` (up to 200, a value of 1 to 255 characters, each
  attribute once). Sending it replaces the whole list; null or `[]` clears it. `GET` returns each one with its `name`. An unknown id is refused
  with `invalid_field`, `field: attributes`, `reason: attribute_unknown`.
- The lookup lists are returned by `GET /api/v1/products/categories` (`manufacturers`, `subcategories`, `attributes`). Admins and developers can reuse or
  create an option through `POST /api/v1/products/detail-options` with `kind` (`manufacturer`, `subcategory` or `attribute`), `name` and, for a
  subcategory, `category`. The window adds a new attribute's name this way when the product is saved, so a cancelled product leaves none behind.

## Update an existing installation

Use the existing project environment. Back up PostgreSQL before upgrading.
From the project root, with the backend environment activated and the target database configured, run the following commands.

```sh
bun install --frozen-lockfile
(cd backend && alembic upgrade head)
bun run build
```

Restart the backend and frontend. The Compose startup command handles the Alembic upgrade when rebuilding the stack.
Revision `20261223_0032` keeps existing products and adds the lookup tables, fields and audit changes.
Downgrading to `20261222_0031` deletes the four new columns and lookup tables.
Revision `20261225_0034` adds the table of typed purchase prices (Accounting). Downgrading it deletes those prices only.
Revision `20261226_0035` adds the description bullets to products (none on the products you have) and records their edits in the
product history. Downgrading it deletes the bullets only.
Revision `20261227_0036` adds the features and attributes (empty on the products you have) and records their edits in the product
history. Downgrading it deletes the features, the attributes and the list of their names only.
Revision `20261228_0037` gives categories a table of their own. Every category in use becomes one row (spellings that differ only in capitals
become the one most products use), and products and subcategories keep its id instead of its name. Products keep their category and
subcategory, and nothing is added to their history. **Back up the database first**, and restart the backend right after: the older backend
cannot read the new tables. Downgrading writes the names back.

## Verification

Run `bun run check:frontend:regressions` and `bun run check:imports`. For the API tests, set `TEST_DATABASE_URL`
to a disposable PostgreSQL database using the asyncpg driver. The fixtures rebuild tables in that database.
Run `python -m pytest tests/test_product_details.py tests/test_product_categories.py` from the backend directory.
With the live stack, test admin credentials and a Jumia dealer configured as described in the test file,
run `bun run test:e2e tests/e2e/add-inventory.spec.ts -g "optional product details|features and attributes"`.

---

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

The supplied `scripts/dev.sh` starts PostgreSQL, Qdrant, Redis, FastAPI and the background-job **worker** (Celery:
store imports, photo indexing, media clean-up), then starts Nuxt using Bun. `scripts/dev-nofront.sh` starts the same
backend without Nuxt. Both take the same options:

```bash
./scripts/dev.sh                 # backend + worker + Nuxt HMR
./scripts/dev-nofront.sh         # backend + worker only (run the frontend yourself)
./scripts/dev.sh --rebuild-api   # rebuild the backend image (API and worker) first
./scripts/dev.sh --logs          # follow the API, worker, Redis, PostgreSQL and Qdrant logs
./scripts/dev.sh --stop          # stop them all (the data volumes are kept)
```

Each run starts a fresh worker on the current code and waits until it answers. In dev it also restarts itself whenever
backend code changes. Without a worker, background jobs would wait in Redis.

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

**Variant media and barcodes (revision `20261211_0022`).** The migration runs on start. It adds `product_media` (variant photos and all
videos; each variant's current photo becomes its first photo), gives every existing variant its own barcode (the image is drawn the
first time it is requested), and fills in who added each variant from its first stock row. Videos are limited by `MAX_VIDEO_MB`
(default 100) and are stored next to the product's photos, so they are included in your `backend/data/` backup.

**Separate descriptions (revision `20261212_0023`).** Products and variants get `description_ar` and `description_en`; every existing
description is split into them (the stored Arabic/English sections are cut at their headers, an older one-language text goes to the
language it is written in) and the old `description` column is dropped. The product audit trigger is rebuilt to compare the two new
columns. The API no longer returns or accepts `description` for products and variants. Take a database backup before upgrading: the
downgrade rebuilds the combined text, but only from what the two columns hold.

HTTPS with nginx on the instance: see `deploy/nginx/host/README.md`.

**Stock-out order files.** No migration. The PDF (A4 on its side) and the Excel file have each variant's own barcode, drawn so that it scans from
paper, with its number under it. A variant from before every variant got a barcode is given one when it is first exported.

**Products page (sortable columns).** No migration. `LOW_STOCK_QUANTITY` (default 5) in `backend/.env` is the number of units at or
below which a variant shows as "Limited quantity" and "Low stock"; 0 turns that level off.

## 8. Background jobs (Celery + Redis)

Slow work runs off the request, so saving a product returns at once:

- **Photo search indexing:** DINOv2 vectors are written to Qdrant after a product is added or edited, a photo is added, or a request is approved.
- **Clean-up after a product is deleted:** its photo and video folder, barcode files (product and variants) and search vectors are removed.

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

**After updating the code, restart the worker too** (`docker compose restart worker`, or stop and start the command above).
A worker still running the old code does not know new jobs (such as `store_imports.run`) and drops them. A store
import the worker does not start within 20 seconds is then read by the API instead, but restarting the worker is the
normal way.

## 9. Accounting (profit or loss per product)

**Accounting** in the side menu (Admin and Dev) takes the transaction files your merchants send (.xlsx, .csv, .txt or .tsv) and works out what each product made: sales, fees, net sales, purchase, commission, tax and profit, for one month or for all.

**With Amazon's transactions report, every month:** upload the report as you downloaded it, press **Calc**, choose the month, type the purchase prices that changed, and download the result. The first time also needs a template and the SKUs linked, once:

1. **New template**: name it, then add its columns by hand or with **Read columns from a file**.
   - **Read columns from a file** lists the file's columns with some of their values. The ones worth calculating with are ticked (in Amazon's report not the marketplace, the fulfillment, the order's city, state and postal code, the transaction status and the release date). Notes above the header are skipped. The file's rows can come along: they are added when the template is saved.
   - **Type**: guessed from the name and the values. A column named "…date" (or "تاريخ …") is a date with today as its default, "…datetime" or "date/time" a date and time with now. Whole numbers in a quantity column are a whole number, amounts a number; codes (SKU, order id, barcode, postal code) stay text. You can change any type.
   - **Required / optional**: whether the column must be in the uploaded file.
   - **Nullable / not nullable**: whether its cells may be empty. New columns are required and nullable.
   - **Default**: filled into empty cells on upload (today, now, or a fixed text).
   - **Matching**: each rule pairs a file column with a product detail (a SKU of any merchant, this merchant's SKU, Amazon ASIN, barcode, product name, brand, description, variant colour…). A row counts for the product that matches every rule; upper/lower case and spaces don't matter.
   - **Calculation**: guessed from the columns, and yours to change:
     - the quantity, and the selling price (per unit) or sales (line total);
     - **Fees and credits**: any number of columns, either **with their sign in the file** (−29.64 is taken, 6.67 is given back, as in Amazon's report) or **always deducted**;
     - where the purchase price comes from: **us** or a column in the file;
     - **Commission %** of the net sales, and **Tax %** of the sales less the purchase, before the fees (0 when there is none; on a loss the tax is negative, as the formula in a sheet gives);
     - the transaction date (needed for months), the transaction type and the **total in the file**.
   - **Save template** checks every field first, then asks for the **merchant** the template belongs to. A merchant is required.
2. **Sheet**: the template's rows in a spreadsheet grid, 100 rows per page.
   - **Upload file** adds a file's rows. Columns are matched by name, and file columns the template doesn't have are ignored. Times written with their zone ("31 Oct 2026 10:02:03 PM UTC") are kept in local time (`REPORT_TIMEZONE`, Cairo by default), so a sale lands in the month you count it in.
   - Rows the sheet has already are asked about before anything is saved: add only the new rows, add every row, or nothing. A changed status or release date does not make a row new, and a line the file itself has twice stays two lines.
   - Cells that break a rule are red, with the reason on hover, and their rows are left out of Calc until fixed.
   - Edit a cell by typing, Enter, F2 or double-click. A column header opens its settings, and "+" adds a column.
   - **Download** gives the sheet or the Calc result as .xlsx.
3. **Calc**: the sum from the sales to the profit, then a row per product that opens into its SKUs.
   - **Months** are buttons at the top. Sales of other months still use the oldest stock first, so no unit is costed twice.
   - **Link SKUs**: Amazon's report has your own SKUs and no ASIN, while an imported product is saved with its ASIN. Say which product each SKU is (the closest names are offered first, or search), or link them all at once from Amazon's **All Listings** or **Inventory** report, which has each SKU with its ASIN. The SKU is added to the variant for the template's merchant, so this is done once.
   - **Purchase price**: type it in the table (Enter goes to the next one) and the profit follows. Typed while a month is open, it counts from that month on and the months before it keep theirs (a product that had no real purchase price takes it for them too); typed under "All months", it counts always. The arrow in the field goes back to the Stock In price.
   - A price that is probably not what you paid is marked: the variant has no stock row, its stock came with a store import (that is the store's selling price), or it is not below the selling price.
   - Without a typed price, our Stock In prices are used: the oldest stock rows first, in date order. Units sold beyond the recorded stock are costed at the last known price and flagged as estimated.
   - **Refunds** (by the transaction type, a negative quantity or a line total below zero) give the units and the price back. A returned unit is costed at the typed price, else at the average cost so far.
   - **Account charges** with no product (advertising, storage, subscription) are listed under the table with the profit after them. **Transfers** to the bank are shown and never counted.
   - The net sales are checked against the file's own total: a difference means a fees column is missing.
   - Every amount is rounded to piasters once per product, halves up; its SKUs, the products and the totals add up exactly.
   - **Calc result (.xlsx)**: a summary, the products in the order of a monthly sheet (month, product, category, SKUs, units, sales, purchase price, total purchase, fees, net sales, commission, tax, net after them, profit, profit %), the same per SKU, the SKUs no product has, and the rows left out.

**Speed:** reading the file, checking every cell, building the rows, Calc and both downloads run in the compiled accounting kernel (`backend/app/speedups/accounting.py`, built with Cython in the Docker image; the same code runs as plain Python without a build). .xlsx sheets are read by a direct scan of their XML, rows are written with PostgreSQL `COPY`, and downloads are written as Excel XML directly. A 40,000-row Amazon report (8 MB) uploads in about 2 seconds, and Calc takes about as long. Arabic downloads open right to left.

Limits: 10 MB and 50,000 rows per file, and 200 columns. Only the first sheet of an .xlsx file is read, and old .xls files must be saved as .xlsx first. Dates are read as 2026-12-10, 10/12/2026 (day first) or 10 Dec 2026. Calc never changes stock.

The tables are created by the migrations `20261210_0020` and `20261225_0034` (purchase prices), which run when the API starts. Templates saved before `20261225_0034` keep working: their one fees column is still always deducted.

## 10. Import a product from a link (Amazon, Noon, Jumia)

On **Product inventory**, **Import from link** takes an Amazon Egypt (`amazon.eg`, `amzn.eu`/`amzn.to` short links), Noon
(`noon.com`) or Jumia Egypt (`jumia.com.eg`) product link. Add product then opens filled in with the product and its variants:
titles and descriptions (Arabic when the store has an Arabic page), the category (the store's breadcrumb, its most specific
step), MP4 videos, and each variant's colour, price, quantity ("Only 3 left" → 3), SKU and every photo of its own gallery (each
variant's page is read, up to 20 photos per variant). Long page scans run in the Cython kernel `app/speedups/store_pages`.
Store pages, colour swatches and photos load at the same time: the server starts downloading every photo as it answers, so
the photos are usually ready by the time Add product asks for them. Nothing is created until the user presses **Add product** or **Send to website**.

- The API server fetches the store pages, so it needs outbound HTTPS to `www.amazon.eg`, `www.noon.com`, `www.jumia.com.eg`
  and their media hosts (`m.media-amazon.com`, `f.nooncdn.com`, `eg.jumia.is`). No other host can be reached through the
  importer, including on redirects.
- Stores change their pages and sometimes refuse server requests. Anything the importer cannot read is left empty for the user
  to fill in.
- Store pages are fetched with Chrome's fingerprint (`curl_cffi`, in `backend/requirements.txt`). Rebuild the API image after
  updating (`docker compose build api`). Without it the import falls back to a plain client, which Amazon and Noon block or
  stall, and the API log says so ("curl_cffi is not installed"). `docker-compose.dev.yml` (code mounted into an older image)
  installs it when the API container starts.
- **Works on your computer, not on the server?** The stores treat cloud servers (AWS, Google Cloud, …) as robots: Amazon shows
  a robot check and Noon does not answer, while the same link works from a home or office connection. It is the server's
  address, not the domain, origin or headers. Check the server with
  `docker compose exec api python scripts/check_store_access.py` (add a product link to try it too).
  When a store refuses the server, the dialog offers **Import from your browser**: drag **Send to AI Warehouse** to the
  bookmarks bar once, open the product page, and click it there. Your browser reads the page and sends it to AI Warehouse
  (`POST /api/v1/product-import/pages`); the same readers run on it. Nothing is bypassed: a robot check on the store page is
  done by you.
- The merchant is a dealer named after the store (**Amazon**, **Noon**, **Jumia**). If a merchant with that name already exists,
  it is used and made an active dealer.
- Code: `backend/app/services/product_import/` (one reader per store), `backend/app/api/product_import.py`,
  `app/components/ProductImportDialog.vue`, `app/utils/productImport.ts`, `app/utils/browserImport.ts`. Tests: `backend/tests/test_product_import.py`
  (sample pages, no network), `tests/e2e/import-from-link.spec.ts` and `tests/e2e/import-from-browser.spec.ts`.

## Important notes

- `bun.lock` is intentionally not included. Generate it with `bun install` in the project root after extracting these files. This avoids supplying a lockfile that has not been generated by Bun against your exact registry/platform state.
- `node_modules` is intentionally not included. Reinstall it with Bun as shown above.
- `@types/node` remains in `package.json` because it supplies TypeScript declarations for Node-compatible APIs used by Nuxt and its tooling; it does not mean the production server is run by Node.
- The production Nuxt container now runs the Nitro output with Bun. FastAPI continues to run on Python.
- Full Nuxt build and browser tests were not run in this environment because Bun and the project dependency tree are not installed here. Validate them on your project machine before deploying.

## User management in v62

Open **Users** at `/admin/users`. The directory remains visible to Admin and Dev accounts.
A superadmin is an Admin with `is_superadmin` enabled. Only superadmins and Devs can add, edit
or delete accounts. Only Devs can assign the Dev role or manage other Dev accounts.
The controls block changes to your own account and preserve the last active superadmin.

**Add user** requires a unique email, a unique phone number and a password of 10–128 characters.
New managed accounts default to active standard users. Public registration still starts inactive.
**Edit user** leaves the password unchanged when both password fields are blank. Changing a password,
email or role, changing superadmin access, or deactivating an account ends its current session on all devices.

**Delete user** permanently deletes the account and its dependent records after confirmation. This
includes direct conversations, messages sent by the account and its product creation requests.
To retain these records, edit the account and set its status to **Inactive**.

Deploy the frontend and backend together. This change requires no additional database migration on v61.
The WebSocket commands are `users.create`, `users.update` and `users.delete`. The corresponding HTTP
routes are `POST /api/v1/admin/users`, `PATCH /api/v1/admin/users/{user_id}` and `DELETE /api/v1/admin/users/{user_id}`.
The update accepts changed fields only. New and changed passwords are never returned in account views.

Run `python -m pytest -q tests/test_user_management.py` from `backend/` with `TEST_DATABASE_URL` pointing
to a disposable PostgreSQL database using the asyncpg driver. These tests use a separate temporary schema.

## Phone numbers of accounts

The sign-up page and the Users page take Egyptian mobiles. Egypt's flag and `+2` are fixed beside the field; the person writes the 11 digits (`010…`, `011…`, `012…` or `015…`) and the page sends `+2010…`. The server refuses a number without that `+2`. No migration: existing numbers stay as they are until someone writes a new one (a saved number that is not an Egyptian mobile is shown under the field), and a number that is already saved without `+2` is still refused as a duplicate.
