"""Row aggregation for the dashboard stock analytics (Cython-compiled when built).

Rows come from the two queries in services/dashboard_stock_analytics.py and are read by position.
Both queries share these leading columns:

    0 period  1 product_id  2 product_name  3 sku  4 product_prop_id  5 color_name
    6 color_hex  7 batch_created_at  8 merchant_id  9 merchant_name

then the initial-batch query has 10 initial_quantity, and the movement query has
10 movement_type, 11 quantity_delta. C types for this module live in stock_aggregation.pxd.

Speed: a (product, batch, merchant) combination always lands in the same four groups, so the
groups and their id sets are resolved once per combination and cached; every further row costs
one cache lookup plus four additions. Results are identical to grouping row by row, including
dict insertion order (which decides sort ties downstream).
"""
from __future__ import annotations

from datetime import datetime

_EVENT_KEYS = ("received", "sold")
_NO_MERCHANT = "no-merchant"


def _text(value, id_text):
    # Rows repeat the same few thousand ids; convert each UUID to text once.
    text = id_text.get(value)
    if text is None:
        text = id_text[value] = str(value)
    return text


def _timeline_bucket(period, timeline):
    day = period.date() if isinstance(period, datetime) else period  # SQL period is Cairo local time
    bucket = timeline.get(day)
    if bucket is None:
        bucket = timeline[day] = {"received": 0, "sold": 0}
    return bucket


def _groups(row, merchant_name, merchants, products, product_merchants, id_text):
    """Create (or find) the batch, merchant, product and product-merchant groups of a row."""
    merchant_id = row[8]
    merchant_key = _text(merchant_id, id_text) if merchant_id is not None else _NO_MERCHANT
    merchant_group = merchants.get(merchant_key)
    if merchant_group is None:
        merchant_group = merchants[merchant_key] = {
            "merchant_id": merchant_key if merchant_id is not None else None,
            "merchant_name": merchant_name or _NO_MERCHANT,
            "received": 0,
            "sold": 0,
            "product_ids": set(),
            "batch_ids": set(),
        }

    product_key = _text(row[1], id_text)
    product_group = products.get(product_key)
    if product_group is None:
        product_group = products[product_key] = {
            "product_id": product_key,
            "product_name": row[2],
            "sku": row[3],
            "received": 0,
            "sold": 0,
            "merchant_ids": set(),
            "batch_ids": set(),
        }

    pair_key = (product_key, merchant_key)
    pair_group = product_merchants.get(pair_key)
    if pair_group is None:
        pair_group = product_merchants[pair_key] = {
            "product_id": product_key,
            "product_name": row[2],
            "sku": row[3],
            "merchant_id": merchant_key if merchant_id is not None else None,
            "merchant_name": merchant_name or _NO_MERCHANT,
            "received": 0,
            "sold": 0,
            "batches": {},
        }

    batch_key = _text(row[4], id_text)
    batches = pair_group["batches"]
    batch = batches.get(batch_key)
    if batch is None:
        created_at = row[7]
        batch = batches[batch_key] = {
            "product_prop_id": batch_key,
            "color_name": row[5],
            "color_hex": row[6],
            "batch_created_at": created_at.isoformat() if created_at else None,
            "received": 0,
            "sold": 0,
        }
    merchant_group["product_ids"].add(product_key)
    merchant_group["batch_ids"].add(batch_key)
    product_group["merchant_ids"].add(merchant_key)
    product_group["batch_ids"].add(batch_key)
    return (batch, merchant_group, product_group, pair_group)


def _count(row, kind, quantity, merchant_name, timeline, periods, combos, merchants, products, product_merchants, id_text):
    event_key = _EVENT_KEYS[kind]
    period = row[0]
    bucket = periods.get(period)
    if bucket is None:
        bucket = periods[period] = _timeline_bucket(period, timeline)
    bucket[event_key] += quantity

    combo = (row[1], row[4], row[8])
    groups = combos.get(combo)
    if groups is None:
        groups = combos[combo] = _groups(row, merchant_name, merchants, products, product_merchants, id_text)
    for group in groups:
        group[event_key] += quantity


def accumulate_stock_events(initial_rows, movement_rows, received_types, sold_types):
    """Group initial batches and ledger movements by period, merchant, product and batch.

    Returns (timeline, merchants, products, product_merchants).
    """
    timeline = {}
    merchants = {}
    products = {}
    product_merchants = {}
    id_text = {}
    periods = {}
    combos = {}

    # Initial batches are attributed to the product's source merchant (or no-merchant).
    for row in initial_rows:
        quantity = int(row[10] or 0)
        if quantity <= 0:
            continue
        _count(row, 0, quantity, row[9] or _NO_MERCHANT, timeline, periods, combos, merchants, products, product_merchants, id_text)

    for row in movement_rows:
        movement_type = row[10]
        if movement_type in received_types:
            kind = 0
        elif movement_type in sold_types:
            kind = 1
        else:
            continue
        delta = int(row[11] or 0)
        if kind == 0:
            quantity = delta if delta > 0 else 0
        else:
            quantity = -delta if delta < 0 else delta
        if quantity <= 0:
            continue
        _count(row, kind, quantity, row[9], timeline, periods, combos, merchants, products, product_merchants, id_text)

    return timeline, merchants, products, product_merchants
