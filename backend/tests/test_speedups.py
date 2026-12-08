"""The Cython-compiled kernels must behave exactly like their pure-Python sources.

When the extensions are built, `app.speedups.<name>` is the compiled module; these tests load the
`.py` source separately and compare both on the same inputs. Without a build they still verify the
pure-Python code (compiled == source trivially) so the suite passes either way.
"""
from __future__ import annotations

import importlib.util
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from app.speedups import compiled_status, stock_aggregation, text

SPEEDUPS = Path(__file__).resolve().parents[1] / "app" / "speedups"


def _source(name: str):
    spec = importlib.util.spec_from_file_location(f"_pure_{name}", SPEEDUPS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_status_reports_every_kernel():
    assert set(compiled_status()) == {"stock_aggregation", "text"}


def test_text_kernel_matches_source_and_rules():
    pure = _source("text")
    rng = random.Random(7)
    alphabet = [chr(code) for code in range(0x0600, 0x0700)] + list("abc ABC123,.#ـ۰۱۲۳۴۵۶۷۸۹")
    for _ in range(20000):
        sample = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        assert text.normalize_command_text(sample) == pure.normalize_command_text(sample)
    assert text.normalize_command_text(None) == ""
    assert text.normalize_command_text("بيع ٣ قطع أُرسلت إلى ٢٬٥٠٠٫٥٠ ـــ") == "بيع 3 قطع ارسلت الي 2,500.50 "


def _rows(seed: int):
    rng = random.Random(seed)
    uid = lambda n: UUID(int=n)  # noqa: E731
    merchants = [(uid(900 + i), f"Merchant {i}") for i in range(4)] + [(None, None)]
    batches = [(uid(1 + p), f"Product {p}", uid(100 + p * 10 + b), b) for p in range(25) for b in range(3)]
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    # Same column order as the analytics queries (no SKU column since SKUs moved to prop_merchant_sku).
    def head(product_id, name, prop_id, b):
        merchant_id, merchant_name = rng.choice(merchants)
        period = start + timedelta(days=rng.randint(0, 60))
        created = None if b == 2 and rng.random() < .3 else start + timedelta(hours=b)
        return [period if rng.random() < .5 else period.date(), product_id, name, prop_id,
                ["Black", "Red", "أسود"][b], ["#000000", "#FF0000", "#111111"][b], created, merchant_id, merchant_name]

    initial = [tuple(head(*rng.choice(batches)) + [rng.choice([None, 0, -2, 1, 5, 40])]) for _ in range(300)]
    kinds = ["restock", "batch_received", "restock_new_batch", "sale", "marketplace_sale", "withdrawal", "stock_allocation", "other"]
    movements = [tuple(head(*rng.choice(batches)) + [rng.choice(kinds), rng.choice([None, 0, -7, -1, 1, 3, 12])]) for _ in range(3000)]
    return initial, movements


def test_stock_aggregation_matches_source_exactly():
    pure = _source("stock_aggregation")
    received = {"batch_received", "restock", "restock_new_batch"}
    sold = {"sale", "marketplace_sale", "withdrawal"}
    for seed in range(6):
        initial, movements = _rows(seed)
        fast = stock_aggregation.accumulate_stock_events(initial, movements, received, sold)
        slow = pure.accumulate_stock_events(initial, movements, received, sold)
        assert fast == slow
        # Insertion order decides sort ties downstream, so it must match too.
        for fast_part, slow_part in zip(fast, slow):
            assert list(fast_part) == list(slow_part)
        timeline = fast[0]
        assert all(isinstance(key, date) and not isinstance(key, datetime) for key in timeline)


def test_stock_aggregation_empty_input():
    assert stock_aggregation.accumulate_stock_events([], [], set(), set()) == ({}, {}, {}, {})


def test_fast_json_matches_standard_encoder():
    import json
    from decimal import Decimal
    from fastapi.encoders import jsonable_encoder
    from app.core.fast_json import dumps_text, json_response

    payload = jsonable_encoder({
        "type": "command_result", "command_id": "c1",
        "result": {"name": "شاشة سامسونج 55\"", "price": Decimal("18500.50"), "ids": {1, 2}, 7: "int key",
                   "nested": [{"emoji": "✓", "none": None, "flag": True, "ratio": 0.25}]},
    })
    standard = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)  # Starlette send_json
    assert json.loads(dumps_text(payload)) == json.loads(standard)
    assert "شاشة" in dumps_text(payload)  # UTF-8 kept, not \\u-escaped
    response = json_response({"a": [1, "ب", None]})
    assert response.media_type == "application/json" and json.loads(response.body) == {"a": [1, "ب", None]}
