"""AI Warehouse load tests (Locust): HTTP reads, the dashboard's realtime WebSocket commands and, opt-in, product writes.

The run fails (exit code 1) when the 95th/99th percentile or the failure ratio exceeds its budget, overall or for any
endpoint with enough samples, so it can gate CI. See loadtests/README.md for setup, profiles and budgets.
"""
from __future__ import annotations

import io
import json
import os
import random
import struct
import time
import zlib
from datetime import date, timedelta
from itertools import count
from urllib.parse import urlsplit

import websocket
from locust import HttpUser, LoadTestShape, User, between, events, stats, task
from locust.exception import StopUser

# Report and chart the percentiles this suite is judged on.
stats.PERCENTILES_TO_REPORT = [0.50, 0.90, 0.95, 0.99, 0.999, 1.0]
stats.PERCENTILES_TO_STATISTICS = [0.95, 0.99]
stats.PERCENTILES_TO_CHART = [0.95, 0.99]


def env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


# One account, or a pool: LOAD_EMAIL="loadtest-{n:02d}@aiwarehouse-load.com" with LOAD_ACCOUNTS=20 (see seed_loadtest).
EMAIL = os.environ.get("LOAD_EMAIL", "")
ACCOUNTS = max(1, int(os.environ.get("LOAD_ACCOUNTS", "1")))
PASSWORD = os.environ.get("LOAD_PASSWORD", "")
PROFILE = os.environ.get("LOAD_PROFILE", "load").lower()
SCALE = env_float("LOAD_SCALE", 1.0)
WRITES = os.environ.get("LOAD_WRITES", "0") == "1"
SUMMARY_PATH = os.environ.get("LOAD_SUMMARY", "loadtest-summary.json")
# Budgets in milliseconds: reads (GET and WebSocket commands) and writes (every POST: login, product creation).
BUDGET = {
    "read": (env_float("LOAD_P95_MS", 500), env_float("LOAD_P99_MS", 1000)),
    "write": (env_float("LOAD_WRITE_P95_MS", 2000), env_float("LOAD_WRITE_P99_MS", 4000)),
}
MAX_FAIL_RATIO = env_float("LOAD_MAX_FAIL_RATIO", 0.01)
MIN_SAMPLES = int(env_float("LOAD_MIN_SAMPLES", 50))  # per-endpoint budgets apply from this many requests

# Shared catalogue sample (ids, barcodes, merchants) discovered by the first users, reused by all.
CATALOG: dict[str, list[str]] = {"products": [], "barcodes": [], "merchants": []}
SEARCHES = ["", "", "", "LT-0", "phone", "laptop", "سماعة", "LT-00012"]


def tiny_png() -> bytes:
    """A 2×2 PNG (the API accepts JPG/PNG/WebP), built without image libraries."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(random.randrange(256) for _ in range(6)) for _ in range(2))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


SESSIONS: dict[str, dict[str, str]] = {}  # account email -> session cookies, shared by its simulated users
_user_numbers = count()


class AIWarehouseUser(HttpUser):
    """A signed-in dashboard user. Real users stay signed in for days, so simulated users of the same account share
    its session (the first one signs in); sign-in itself is measured by an occasional `sign_in` task."""

    abstract = True

    def on_start(self) -> None:
        if not EMAIL or not PASSWORD:
            raise StopUser("Set LOAD_EMAIL and LOAD_PASSWORD (an active Admin/Dev account).")
        self.email = EMAIL.format(n=next(_user_numbers) % ACCOUNTS + 1) if "{n" in EMAIL else EMAIL
        if self.email in SESSIONS:
            self.client.cookies.update(SESSIONS[self.email])
        else:
            self.sign_in()
            SESSIONS[self.email] = dict(self.client.cookies)
        if not CATALOG["products"]:
            self.discover()

    def sign_in(self) -> None:
        with self.client.post("/api/v1/auth/login", json={"email": self.email, "password": PASSWORD},
                              name="POST /auth/login", catch_response=True) as response:
            if response.status_code != 200:
                response.failure(f"login failed: {response.status_code}")
                raise StopUser()

    def discover(self) -> None:
        response = self.client.get("/api/v1/admin/products", params={"limit": 100}, name="GET /admin/products")
        if response.ok:
            items = response.json().get("items", [])
            CATALOG["products"] = [item["id"] for item in items]
            CATALOG["barcodes"] = [item["barcode"] for item in items if item.get("barcode")]
        merchants = self.client.get("/api/v1/admin/merchants", name="GET /admin/merchants")
        if merchants.ok:
            CATALOG["merchants"] = [item["id"] for item in merchants.json().get("items", [])]


class DashboardReader(AIWarehouseUser):
    """The most common traffic: browsing the catalogue, product details, dashboard and notifications."""

    weight = 6
    wait_time = between(0.5, 2.5)

    @task(10)
    def browse_products(self) -> None:
        self.client.get("/api/v1/admin/products", name="GET /admin/products", params={
            "search": random.choice(SEARCHES) or None,
            "stock_status": random.choice([None, None, "in_stock", "sold_out"]),
            "limit": 20, "offset": random.choice([0, 0, 20, 40]),
        })

    @task(4)
    def product_inventory(self) -> None:
        if CATALOG["products"]:
            self.client.get(f"/api/v1/admin/products/{random.choice(CATALOG['products'])}/inventory",
                            name="GET /admin/products/{id}/inventory")

    @task(3)
    def scan_barcode(self) -> None:
        if CATALOG["barcodes"]:
            self.client.get(f"/api/v1/products/by-barcode/{random.choice(CATALOG['barcodes'])}",
                            name="GET /products/by-barcode/{barcode}")

    @task(3)
    def duplicate_check(self) -> None:
        # The Add inventory form asks this while the user types a name + brand.
        self.client.get("/api/v1/products/identity", name="GET /products/identity",
                        params={"name": f"Phone LT-{random.randrange(3000):06d}", "brand": "LOADTEST"})

    @task(2)
    def merchants(self) -> None:
        self.client.get("/api/v1/admin/merchants", name="GET /admin/merchants")

    @task(2)
    def dashboard(self) -> None:
        self.client.get("/api/v1/admin/dashboard", name="GET /admin/dashboard")

    @task(1)
    def stock_analytics(self) -> None:
        end = date.today()
        self.client.get("/api/v1/admin/dashboard/stock-analytics", name="GET /admin/dashboard/stock-analytics", params={
            "start_date": (end - timedelta(days=29)).isoformat(), "end_date": end.isoformat(),
            "group_by": random.choice(["day", "week", "month"]),
        })

    @task(2)
    def notifications(self) -> None:
        self.client.get("/api/v1/admin/notifications", params={"limit": 30}, name="GET /admin/notifications")

    @task(1)
    def sign_in_again(self) -> None:
        # Measures sign-in at a realistic rate (Argon2 makes it the most CPU-expensive endpoint).
        self.sign_in()

    @task(1)
    def withdrawals(self) -> None:
        self.client.get("/api/v1/admin/withdrawals", name="GET /admin/withdrawals")

    @task(1)
    def barcode_svg(self) -> None:
        if CATALOG["products"]:
            self.client.get(f"/api/v1/admin/products/{random.choice(CATALOG['products'])}/barcode/preview",
                            name="GET /admin/products/{id}/barcode/preview")


class RealtimeUser(AIWarehouseUser):
    """The dashboard's realtime socket: RPC commands over one WebSocket per signed-in user."""

    weight = 3
    wait_time = between(1, 3)
    _ids = count()

    def on_start(self) -> None:
        super().on_start()
        parts = urlsplit(self.host)
        url = f"{'wss' if parts.scheme == 'https' else 'ws'}://{parts.netloc}/api/v1/realtime/ws"
        cookie = "; ".join(f"{c.name}={c.value}" for c in self.client.cookies)
        started = time.perf_counter()
        try:
            self.socket = websocket.create_connection(url, cookie=cookie, origin=f"{parts.scheme}://{parts.netloc}", timeout=30)
            while json.loads(self.socket.recv()).get("type") != "ready":
                pass
            self._report("WS", "connect", started, None)
        except Exception as exc:  # noqa: BLE001 - reported to Locust, then the user stops
            self._report("WS", "connect", started, exc)
            raise StopUser() from exc

    def on_stop(self) -> None:
        if getattr(self, "socket", None):
            self.socket.close()

    def _report(self, kind: str, name: str, started: float, error: Exception | None, size: int = 0) -> None:
        events.request.fire(request_type=kind, name=name, response_time=(time.perf_counter() - started) * 1000,
                            response_length=size, exception=error, context={})

    def command(self, kind: str, **payload) -> None:
        command_id = f"load-{next(self._ids)}"
        started = time.perf_counter()
        try:
            self.socket.send(json.dumps({"type": kind, "command_id": command_id, **payload}))
            while True:  # broadcasts may arrive before the answer
                message = json.loads(self.socket.recv())
                if message.get("command_id") == command_id:
                    break
            error = RuntimeError(message.get("message")) if message.get("type") == "command_error" else None
            self._report("WS", kind, started, error, len(json.dumps(message)))
        except Exception as exc:  # noqa: BLE001
            self._report("WS", kind, started, exc)
            raise StopUser() from exc

    @task(6)
    def products_list(self) -> None:
        self.command("products.list", search=random.choice(SEARCHES), limit=20, offset=random.choice([0, 20]))

    @task(2)
    def dashboard_snapshot(self) -> None:
        self.command("dashboard.snapshot")

    @task(2)
    def merchants_list(self) -> None:
        self.command("merchants.list")

    @task(2)
    def notifications_list(self) -> None:
        self.command("notifications.list", limit=30)


class InventoryWriter(AIWarehouseUser):
    """Opt-in (LOAD_WRITES=1): the Add inventory transaction, plus a duplicate submit that must be rejected (409)."""

    abstract = not WRITES  # not spawned unless writes are enabled
    weight = 1
    wait_time = between(3, 8)

    @task
    def add_product(self) -> None:
        if not CATALOG["merchants"]:
            return
        name = f"Writer LT-{time.time_ns()}-{random.randrange(10**6)}"
        variants = [{
            "price": f"{random.randrange(100, 9000)}.00", "quantity": random.randrange(0, 20),
            "color_name": "أسود", "color_hex": "#000000", "currency": "EGP", "description": "Load-test variant",
            "merchant_skus": [{"merchant_id": random.choice(CATALOG["merchants"]), "sku": f"LT-W-{time.time_ns()}-{index}"}],
        } for index in range(random.randint(1, 3))]
        payload = json.dumps({"name": name, "brand": "LOADTEST", "description": "Load-test product", "variants": variants})
        files = [("product_photo", ("p.png", io.BytesIO(tiny_png()), "image/png"))]
        files += [("variant_photos", (f"v{i}.png", io.BytesIO(tiny_png()), "image/png")) for i in range(len(variants))]
        response = self.client.post("/api/v1/products/inventory", data={"payload": payload}, files=files,
                                    name="POST /products/inventory")
        if response.status_code == 201:
            again = [("product_photo", ("p.png", io.BytesIO(tiny_png()), "image/png"))]
            again += [("variant_photos", (f"v{i}.png", io.BytesIO(tiny_png()), "image/png")) for i in range(len(variants))]
            with self.client.post("/api/v1/products/inventory", data={"payload": payload}, files=again,
                                  name="POST /products/inventory (duplicate)", catch_response=True) as duplicate:
                if duplicate.status_code == 409:
                    duplicate.success()  # a product can't be added twice
                else:
                    duplicate.failure(f"expected 409 for a duplicate, got {duplicate.status_code}")


# Traffic profiles: (seconds from start, users, spawn rate per second), scaled by LOAD_SCALE.
PROFILES = {
    "smoke": [(60, 5, 5)],
    "load": [(120, 50, 5), (600, 200, 10)],                                           # steady expected peak
    "stress": [(180, 100, 10), (360, 300, 20), (540, 600, 30), (720, 1000, 50)],      # heavy: find the breaking point
    "spike": [(120, 50, 10), (240, 800, 200), (360, 50, 50)],                         # sudden burst and recovery
    "soak": [(300, 200, 10), (3600, 200, 10)],                                        # leaks and slow degradation
}

if PROFILE != "manual":
    if PROFILE not in PROFILES:
        raise SystemExit(f"LOAD_PROFILE must be one of {', '.join([*PROFILES, 'manual'])}")

    class StagedLoad(LoadTestShape):
        """Runs the LOAD_PROFILE stages; LOAD_PROFILE=manual uses -u/-r/--run-time instead."""

        stages = [(int(end), max(1, round(users * SCALE)), max(1.0, rate * SCALE)) for end, users, rate in PROFILES[PROFILE]]

        def tick(self):
            elapsed = self.get_run_time()
            for end, users, rate in self.stages:
                if elapsed < end:
                    return users, rate
            return None


def judge(entry, budget: tuple[float, float]) -> list[str]:
    p95, p99 = entry.get_response_time_percentile(0.95), entry.get_response_time_percentile(0.99)
    problems = []
    if p95 > budget[0]:
        problems.append(f"p95 {p95:.0f} ms > {budget[0]:.0f} ms")
    if p99 > budget[1]:
        problems.append(f"p99 {p99:.0f} ms > {budget[1]:.0f} ms")
    if entry.num_requests and entry.num_failures / entry.num_requests > MAX_FAIL_RATIO:
        problems.append(f"failures {entry.num_failures / entry.num_requests:.2%} > {MAX_FAIL_RATIO:.2%}")
    return problems


@events.quitting.add_listener
def enforce_budgets(environment, **_kwargs) -> None:
    """Print p95/p99 per endpoint, write a JSON summary and fail the run when a budget is exceeded."""
    rows, breaches = [], []
    for entry in sorted(environment.stats.entries.values(), key=lambda e: -e.get_response_time_percentile(0.99)):
        kind = "write" if entry.method == "POST" else "read"
        problems = judge(entry, BUDGET[kind]) if entry.num_requests >= MIN_SAMPLES else []
        rows.append({
            "endpoint": f"{entry.method} {entry.name}" if entry.method in {"WS"} else entry.name,
            "requests": entry.num_requests, "failures": entry.num_failures,
            "median_ms": entry.median_response_time, "p95_ms": entry.get_response_time_percentile(0.95),
            "p99_ms": entry.get_response_time_percentile(0.99), "max_ms": round(entry.max_response_time or 0),
            "rps": round(entry.total_rps, 2), "budget": kind, "problems": problems,
        })
        breaches += [f"{rows[-1]['endpoint']}: {problem}" for problem in problems]

    total = environment.stats.total
    overall = judge(total, BUDGET["read"])
    summary = {
        "profile": PROFILE, "scale": SCALE, "requests": total.num_requests, "failures": total.num_failures,
        "rps": round(total.total_rps, 2), "p95_ms": total.get_response_time_percentile(0.95),
        "p99_ms": total.get_response_time_percentile(0.99), "budgets": BUDGET, "max_fail_ratio": MAX_FAIL_RATIO,
        "endpoints": rows, "breaches": [f"overall: {p}" for p in overall] + breaches,
    }
    with open(SUMMARY_PATH, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)

    print(f"\n{'endpoint':<48}{'reqs':>8}{'fail':>6}{'p50':>8}{'p95':>8}{'p99':>8}{'max':>8}  budget")
    for row in rows:
        mark = "  ✗ " + "; ".join(row["problems"]) if row["problems"] else ""
        print(f"{row['endpoint'][:47]:<48}{row['requests']:>8}{row['failures']:>6}{row['median_ms']:>8.0f}"
              f"{row['p95_ms']:>8.0f}{row['p99_ms']:>8.0f}{row['max_ms']:>8}  {row['budget']}{mark}")
    print(f"{'TOTAL':<48}{total.num_requests:>8}{total.num_failures:>6}{total.median_response_time:>8.0f}"
          f"{summary['p95_ms']:>8.0f}{summary['p99_ms']:>8.0f}{round(total.max_response_time or 0):>8}  "
          f"{total.total_rps:.1f} req/s")
    if summary["breaches"]:
        print("\nLOAD BUDGET EXCEEDED:\n  " + "\n  ".join(summary["breaches"]))
        environment.process_exit_code = 1
    else:
        print(f"\nAll p95/p99 and failure budgets met (summary: {SUMMARY_PATH}).")
