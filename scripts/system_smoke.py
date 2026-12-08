#!/usr/bin/env python3
"""Destructive-free API/database smoke test for a disposable Compose stack.

Creates one temporary catalog row, verifies it through the admin APIs and
barcode endpoints, and deletes it again. Requires DEV_AUTH_BYPASS=true in the
isolated development environment. Uses only the Python standard library.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from uuid import uuid4

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")


def request(path: str, *, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE_URL + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            body = response.read()
            content_type = response.headers.get("Content-Type", "")
            parsed = json.loads(body) if "json" in content_type else body
            return response.status, parsed, dict(response.headers)
    except urllib.error.HTTPError as exc:
        body = exc.read()
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = body.decode("utf-8", errors="replace")
        return exc.code, parsed, dict(exc.headers)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"PASS {message}")


def main() -> int:
    status, health, _ = request("/health")
    require(status == 200 and health.get("status") == "ok", "FastAPI health endpoint is ready")

    status, metrics, _ = request("/api/v1/admin/dashboard")
    require(status == 200, "development developer identity can access the admin dashboard")
    require(
        metrics["products"]["in_stock"] + metrics["products"]["sold_out"] == metrics["products"]["total"],
        "inventory counters reconcile",
    )
    require(
        metrics["users"]["admins"] + metrics["users"]["developers"] + metrics["users"]["moderators"] + metrics["users"]["normal"] == metrics["users"]["total"],
        "user role counters reconcile",
    )

    sku = f"SYSTEM-SMOKE-{uuid4().hex[:12].upper()}"
    invalid_status, invalid_body, _ = request(
        "/api/v1/products",
        method="POST",
        payload={"name": "System smoke missing values", "sku": sku + "-INVALID"},
    )
    require(
        invalid_status == 422,
        f"new-product API rejects missing price and quantity (HTTP {invalid_status})",
    )

    product_id = None
    try:
        status, created, _ = request(
            "/api/v1/products",
            method="POST",
            payload={
                "name": "AI Warehouse system smoke product",
                "sku": sku,
                "description": "Temporary record created by the system smoke test.",
                "price": "149.00",
                "quantity": 7,
            },
        )
        require(status == 201 and isinstance(created, dict), "product creation works with explicit price and quantity")
        product = created.get("product") or {}
        product_id = product.get("id")
        require(bool(product_id), "API returns the newly created product ID")
        require(product.get("price") == "149.00" and product.get("quantity") == 7, "stored price and quantity match supplied values")
        require(bool(product.get("created_at")) and bool(product.get("updated_at")), "product timestamps are populated")

        status, listing, _ = request(f"/api/v1/admin/products?search={sku}&limit=5")
        require(status == 200 and len(listing.get("items", [])) == 1, "admin listing can retrieve the created product")

        status, preview, headers = request(f"/api/v1/admin/products/{product_id}/barcode/preview")
        require(status == 200 and "image/svg+xml" in headers.get("Content-Type", "") and b"<svg" in preview, "barcode preview returns SVG")
        status, download, headers = request(f"/api/v1/admin/products/{product_id}/barcode/download")
        require(status == 200 and "image/svg+xml" in headers.get("Content-Type", "") and b"<svg" in download, "barcode download returns SVG")
    finally:
        if product_id:
            delete_status, _, _ = request(f"/api/v1/products/{product_id}", method="DELETE")
            require(delete_status == 204, "temporary smoke-test product is removed")

    print("SYSTEM_SMOKE=PASS")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"SYSTEM_SMOKE=FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
