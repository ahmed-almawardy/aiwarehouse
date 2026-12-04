"""Aggregated stock analytics for the Admin dashboard.

All analytics are attributed to Product.merchant_id: the supplier the product
was obtained from. StockMovement.merchant_id is a separate inventory destination
and is intentionally not used as the analytics merchant dimension.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Merchant, Product, ProductProp, StockMovement

REPORTING_TZ = ZoneInfo("Africa/Cairo")

# These movement types record new stock entering the catalog. stock_allocation
# only moves already-counted units from unassigned stock to a destination and
# must not inflate the received quantity a second time.
_RECEIVED_MOVEMENT_TYPES = {
    "batch_received",
    "restock",
    "restock_new_batch",
}
# Both operations represent a sale by the business. `marketplace_sale` is
# positive in the destination ledger because it records units sold to a buyer.
# `withdrawal` sends a batch out of inventory to a merchant (see services/withdrawals.py).
_SOLD_MOVEMENT_TYPES = {"sale", "marketplace_sale", "withdrawal"}
# These movements do not change ProductProp.quantity. Exclude them when
# reconstructing the quantity initially entered on a batch.
_ALLOCATION_ONLY_MOVEMENTS = {"stock_allocation", "marketplace_sale"}


def _local_bounds(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    start = datetime.combine(start_date, time.min, tzinfo=REPORTING_TZ)
    end_exclusive = datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=REPORTING_TZ)
    return start.astimezone(timezone.utc), end_exclusive.astimezone(timezone.utc)


def _bucket_start(value: date, group_by: str) -> date:
    if group_by == "week":
        return value - timedelta(days=value.weekday())
    if group_by == "month":
        return value.replace(day=1)
    return value


def _next_bucket(value: date, group_by: str) -> date:
    if group_by == "week":
        return value + timedelta(days=7)
    if group_by == "month":
        if value.month == 12:
            return date(value.year + 1, 1, 1)
        return date(value.year, value.month + 1, 1)
    return value + timedelta(days=1)


def _bucket_date(value: datetime | date) -> date:
    # The SQL period expression is already converted to Africa/Cairo local time.
    return value.date() if isinstance(value, datetime) else value


async def get_dashboard_stock_analytics(
    db: AsyncSession,
    *,
    start_date: date,
    end_date: date,
    group_by: str = "day",
    merchant_id: UUID | None = None,
    product_id: UUID | None = None,
) -> dict:
    """Return timeline, product, merchant, and batch aggregates for a date range."""
    if group_by not in {"day", "week", "month"}:
        raise ValueError("group_by must be day, week, or month")
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    if (end_date - start_date).days > 3660:
        raise ValueError("The selected date range cannot exceed 10 years")

    start_at, end_exclusive = _local_bounds(start_date, end_date)

    # Reconstruct the quantity initially entered on an unassigned ProductProp.
    # Inventory movements other than allocation-only movements adjust the
    # ProductProp total; removing those deltas from the current balance restores
    # its original batch quantity. This allows initial batches to appear under
    # the Product source merchant, or under `no-merchant` when it is unset.
    adjusted_by_batch = (
        select(
            StockMovement.product_prop_id.label("product_prop_id"),
            func.coalesce(func.sum(StockMovement.quantity_delta), 0).label("ledger_delta"),
        )
        .join(ProductProp, ProductProp.id == StockMovement.product_prop_id)
        .where(
            StockMovement.movement_type.not_in(tuple(_ALLOCATION_ONLY_MOVEMENTS)),
            ProductProp.created_at >= start_at,
            ProductProp.created_at < end_exclusive,
        )
        .group_by(StockMovement.product_prop_id)
        .subquery()
    )
    initial_quantity = func.greatest(
        ProductProp.quantity - func.coalesce(adjusted_by_batch.c.ledger_delta, 0),
        0,
    )
    initial_period = func.date_trunc(
        group_by, func.timezone("Africa/Cairo", ProductProp.created_at)
    ).label("period")

    initial_stmt = (
        select(
            initial_period,
            Product.id.label("product_id"),
            Product.name.label("product_name"),
            Product.sku.label("sku"),
            ProductProp.id.label("product_prop_id"),
            ProductProp.color_name.label("color_name"),
            ProductProp.color_hex.label("color_hex"),
            ProductProp.created_at.label("batch_created_at"),
            Product.merchant_id.label("merchant_id"),
            Merchant.name.label("merchant_name"),
            initial_quantity.label("initial_quantity"),
        )
        .join(Product, Product.id == ProductProp.product_id)
        .outerjoin(adjusted_by_batch, adjusted_by_batch.c.product_prop_id == ProductProp.id)
        .outerjoin(Merchant, Merchant.id == Product.merchant_id)
        .where(
            ProductProp.created_at >= start_at,
            ProductProp.created_at < end_exclusive,
            initial_quantity > 0,
        )
    )
    if merchant_id is not None:
        initial_stmt = initial_stmt.where(Product.merchant_id == merchant_id)
    if product_id is not None:
        initial_stmt = initial_stmt.where(Product.id == product_id)
    initial_rows = (await db.execute(initial_stmt)).all()

    movement_period = func.date_trunc(
        group_by, func.timezone("Africa/Cairo", StockMovement.created_at)
    ).label("period")
    # Aggregate the ledger on narrow id columns first, then attach names. Every
    # descriptive column depends only on (product, batch) — the merchant is the
    # Product source merchant — so the groups are identical to grouping by all of
    # them, while the sort/aggregate no longer carries wide text columns.
    movement_totals = (
        select(
            movement_period,
            StockMovement.product_id.label("product_id"),
            StockMovement.product_prop_id.label("product_prop_id"),
            StockMovement.movement_type.label("movement_type"),
            func.sum(StockMovement.quantity_delta).label("quantity_delta"),
        )
        .where(
            StockMovement.created_at >= start_at,
            StockMovement.created_at < end_exclusive,
            StockMovement.movement_type.in_(
                tuple(_RECEIVED_MOVEMENT_TYPES | _SOLD_MOVEMENT_TYPES)
            ),
        )
        .group_by(
            movement_period,
            StockMovement.product_id,
            StockMovement.product_prop_id,
            StockMovement.movement_type,
        )
    )
    if product_id is not None:
        movement_totals = movement_totals.where(StockMovement.product_id == product_id)
    movement_totals = movement_totals.subquery()
    movement_stmt = (
        select(
            movement_totals.c.period,
            Product.id.label("product_id"),
            Product.name.label("product_name"),
            Product.sku.label("sku"),
            ProductProp.id.label("product_prop_id"),
            ProductProp.color_name.label("color_name"),
            ProductProp.color_hex.label("color_hex"),
            ProductProp.created_at.label("batch_created_at"),
            Merchant.id.label("merchant_id"),
            Merchant.name.label("merchant_name"),
            movement_totals.c.movement_type,
            movement_totals.c.quantity_delta,
        )
        .select_from(movement_totals)
        .join(Product, Product.id == movement_totals.c.product_id)
        .join(ProductProp, ProductProp.id == movement_totals.c.product_prop_id)
        .outerjoin(Merchant, Merchant.id == Product.merchant_id)
    )
    if merchant_id is not None:
        movement_stmt = movement_stmt.where(Product.merchant_id == merchant_id)
    movement_rows = (await db.execute(movement_stmt)).all()

    timeline: dict[date, dict[str, int]] = defaultdict(lambda: {"received": 0, "sold": 0})
    merchants: dict[str, dict] = {}
    products: dict[str, dict] = {}
    product_merchants: dict[tuple[str, str], dict] = {}

    # Rows repeat the same few thousand ids; convert each UUID to text once.
    id_text: dict[UUID, str] = {}

    def as_text(value: UUID) -> str:
        text = id_text.get(value)
        if text is None:
            text = id_text[value] = str(value)
        return text

    def ensure_merchant(mid: UUID | None, name: str | None) -> tuple[str, dict]:
        key = as_text(mid) if mid is not None else "no-merchant"
        group = merchants.get(key)
        if group is None:
            group = merchants[key] = {
                "merchant_id": key if mid is not None else None,
                "merchant_name": name or "no-merchant",
                "received": 0,
                "sold": 0,
                "product_ids": set(),
                "batch_ids": set(),
            }
        return key, group

    def ensure_product(product_key: str, name: str, sku: str | None) -> dict:
        group = products.get(product_key)
        if group is None:
            group = products[product_key] = {
                "product_id": product_key,
                "product_name": name,
                "sku": sku,
                "received": 0,
                "sold": 0,
                "merchant_ids": set(),
                "batch_ids": set(),
            }
        return group

    def ensure_product_merchant(
        product_key: str,
        product_name: str,
        sku: str | None,
        merchant_key: str,
        mid: UUID | None,
        merchant_name: str | None,
    ) -> dict:
        key = (product_key, merchant_key)
        group = product_merchants.get(key)
        if group is None:
            group = product_merchants[key] = {
                "product_id": product_key,
                "product_name": product_name,
                "sku": sku,
                "merchant_id": merchant_key if mid is not None else None,
                "merchant_name": merchant_name or "no-merchant",
                "received": 0,
                "sold": 0,
                "batches": {},
            }
        return group

    def add_event(row, *, event_period: date, event_type: str, quantity: int, merchant_name: str | None, merchant_id_value: UUID | None) -> None:
        if quantity <= 0:
            return
        timeline[event_period][event_type] += quantity
        merchant_key, merchant_group = ensure_merchant(merchant_id_value, merchant_name)
        product_key = as_text(row.product_id)
        product_group = ensure_product(product_key, row.product_name, row.sku)
        product_merchant_group = ensure_product_merchant(
            product_key, row.product_name, row.sku, merchant_key, merchant_id_value, merchant_name
        )
        batch_key = as_text(row.product_prop_id)
        batches = product_merchant_group["batches"]
        batch = batches.get(batch_key)
        if batch is None:
            batch = batches[batch_key] = {
                "product_prop_id": batch_key,
                "color_name": row.color_name,
                "color_hex": row.color_hex,
                "batch_created_at": row.batch_created_at.isoformat() if row.batch_created_at else None,
                "received": 0,
                "sold": 0,
            }
        batch[event_type] += quantity
        merchant_group[event_type] += quantity
        merchant_group["product_ids"].add(product_key)
        merchant_group["batch_ids"].add(batch_key)
        product_group[event_type] += quantity
        product_group["merchant_ids"].add(merchant_key)
        product_group["batch_ids"].add(batch_key)
        product_merchant_group[event_type] += quantity

    # Attribute initial batches, receipts and sales to the Product source
    # merchant. A missing source merchant is explicitly `no-merchant`.
    for row in initial_rows:
        quantity = int(row.initial_quantity or 0)
        if quantity <= 0:
            continue
        add_event(
            row,
            event_period=_bucket_date(row.period),
            event_type="received",
            quantity=quantity,
            merchant_name=row.merchant_name or "no-merchant",
            merchant_id_value=row.merchant_id,
        )

    for row in movement_rows:
        movement_type = str(row.movement_type)
        delta = int(row.quantity_delta or 0)
        if movement_type in _RECEIVED_MOVEMENT_TYPES:
            event_type = "received"
            quantity = max(delta, 0)
        elif movement_type in _SOLD_MOVEMENT_TYPES:
            event_type = "sold"
            quantity = abs(delta)
        else:
            continue
        add_event(
            row,
            event_period=_bucket_date(row.period),
            event_type=event_type,
            quantity=quantity,
            merchant_name=row.merchant_name,
            merchant_id_value=row.merchant_id,
        )

    # Fill empty periods so the chart's x-axis stays continuous.
    cursor = _bucket_start(start_date, group_by)
    last_bucket = _bucket_start(end_date, group_by)
    timeline_rows: list[dict] = []
    while cursor <= last_bucket:
        values = timeline.get(cursor, {"received": 0, "sold": 0})
        timeline_rows.append({
            "period": cursor.isoformat(),
            "received": int(values["received"]),
            "sold": int(values["sold"]),
        })
        cursor = _next_bucket(cursor, group_by)

    merchant_rows: list[dict] = []
    for item in merchants.values():
        merchant_rows.append({
            "merchant_id": item["merchant_id"],
            "merchant_name": item["merchant_name"],
            "received": item["received"],
            "sold": item["sold"],
            "product_count": len(item["product_ids"]),
            "batch_count": len(item["batch_ids"]),
        })
    merchant_rows.sort(key=lambda item: (-(item["received"] + item["sold"]), item["merchant_name"].casefold()))

    product_rows: list[dict] = []
    for item in products.values():
        product_rows.append({
            "product_id": item["product_id"],
            "product_name": item["product_name"],
            "sku": item["sku"],
            "received": item["received"],
            "sold": item["sold"],
            "merchant_count": len(item["merchant_ids"]),
            "batch_count": len(item["batch_ids"]),
        })
    product_rows.sort(key=lambda item: (-(item["received"] + item["sold"]), item["product_name"].casefold()))

    product_merchant_rows: list[dict] = []
    for item in product_merchants.values():
        product_merchant_rows.append({
            **{key: value for key, value in item.items() if key != "batches"},
            "batches": sorted(
                item["batches"].values(),
                key=lambda batch: (batch["batch_created_at"] or "", batch["product_prop_id"]),
            ),
        })
    product_merchant_rows.sort(
        key=lambda item: (item["product_name"].casefold(), item["merchant_name"].casefold())
    )

    # The same product->merchant groups are also exposed merchant-first for the
    # merchant drill-down interaction in the dashboard.
    merchant_products: dict[str, dict] = {}
    for item in product_merchant_rows:
        merchant_key = item["merchant_id"] or "no-merchant"
        merchant_group = merchant_products.setdefault(merchant_key, {
            "merchant_id": item["merchant_id"],
            "merchant_name": item["merchant_name"],
            "received": 0,
            "sold": 0,
            "products": [],
        })
        merchant_group["received"] += item["received"]
        merchant_group["sold"] += item["sold"]
        merchant_group["products"].append(item)

    return {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "group_by": group_by,
        "timezone": "Africa/Cairo",
        "totals": {
            "received": sum(item["received"] for item in timeline_rows),
            "sold": sum(item["sold"] for item in timeline_rows),
        },
        "timeline": timeline_rows,
        "merchants": merchant_rows,
        "products": product_rows,
        "product_merchants": product_merchant_rows,
        "merchant_products": list(merchant_products.values()),
    }
