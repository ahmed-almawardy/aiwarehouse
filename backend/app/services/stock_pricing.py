"""Prices of the variants, always taken from their stock rows (never from the variant's list price).

* Average price of a variant: ``sum(unit_price x remaining_quantity) / sum(remaining_quantity)`` over its stock rows
  that still hold units, i.e. the average price of the units in stock now. Stock rows are the opening stock
  (``initial``) and the stock added later (``stock_in``); quantity corrections (``adjustment``) are not stock rows,
  and a row that was withdrawn or sold to 0 no longer counts. A product's average does the same over all the stock
  rows of all its variants. Currencies are never mixed: every average is per currency. A variant (or product) with
  nothing in stock has no average (``None`` / an empty list).
* Price of a variant (Stock In, Stock Out and Products pages): the unit price of its newest stock row, i.e. the row
  created last. A variant without any stock row has price 0.00 (its own list price is never shown).
* Total value of a variant (``batch_total_value``): ``sum(unit_price x remaining_quantity)`` over its stock rows that
  still hold units, e.g. 50x1 + 100x1 + 112x1 = 262. A product's total value is the sum of its variants', per currency.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import ProductProp, StockReceipt

STOCK_IN_TYPES = ("initial", "stock_in")
_CENT = Decimal("0.01")


def stock_in_conditions() -> list:
    """The stock rows an average is made of."""
    return [StockReceipt.receipt_type.in_(STOCK_IN_TYPES), StockReceipt.quantity > 0]


def average_conditions() -> list:
    """The stock rows an average is made of: stock rows that still hold units."""
    return [*stock_in_conditions(), StockReceipt.remaining_quantity > 0]


def on_hand_value():
    """SUM(unit_price x remaining_quantity), the numerator of an average (its denominator is SUM(remaining_quantity))."""
    return func.sum(StockReceipt.unit_price * StockReceipt.remaining_quantity)


def money(total: Decimal | int | float | str, units: Decimal | int | float | str) -> str | None:
    """``total / units`` with two decimals, or None when there are no units."""
    units = Decimal(str(units or 0))
    if units <= 0:
        return None
    return format((Decimal(str(total or 0)) / units).quantize(_CENT, rounding=ROUND_HALF_UP), ".2f")


def averages_by_currency(rows) -> list[dict[str, str]]:
    """(currency, SUM(unit_price x remaining), SUM(remaining)) rows -> [{currency, amount}] sorted by currency."""
    result = []
    for currency, total, units in sorted(rows, key=lambda row: str(row[0] or "")):
        amount = money(total, units)
        if amount is not None:
            result.append({"currency": str(currency or "EGP").upper(), "amount": amount})
    return result


async def stock_in_averages(db: AsyncSession, product_ids: list[UUID]) -> dict[str, dict]:
    """One query for a page of products: ``{product_id: {"by_currency": [...], "variants": {prop_id: {currency: amount}}}}``."""
    if not product_ids:
        return {}
    rows = (await db.execute(
        select(
            StockReceipt.product_id, StockReceipt.product_prop_id, StockReceipt.currency,
            on_hand_value(), func.sum(StockReceipt.remaining_quantity),
        )
        .where(StockReceipt.product_id.in_(product_ids), *average_conditions())
        .group_by(StockReceipt.product_id, StockReceipt.product_prop_id, StockReceipt.currency)
    )).all()
    per_product: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [Decimal(0), Decimal(0)]))
    result: dict[str, dict] = {}
    for product_id, prop_id, currency, total, units in rows:
        key, code = str(product_id), str(currency or "EGP").upper()
        bucket = per_product[key][code]
        bucket[0] += Decimal(str(total or 0))
        bucket[1] += Decimal(str(units or 0))
        entry = result.setdefault(key, {"by_currency": [], "variants": {}, "values": {}})
        if prop_id is not None:
            entry["values"].setdefault(str(prop_id), {})[code] = Decimal(str(total or 0))
            if (amount := money(total, units)) is not None:
                entry["variants"].setdefault(str(prop_id), {})[code] = amount
    for key, entry in result.items():
        entry["by_currency"] = averages_by_currency([(code, total, units) for code, (total, units) in per_product[key].items()])
        entry["value_by_currency"] = [
            {"currency": code, "amount": format(total.quantize(_CENT, rounding=ROUND_HALF_UP), ".2f")}
            for code, (total, _units) in sorted(per_product[key].items())
        ]
    # The price of each variant: the unit price of the stock row created last.
    newest = (await db.execute(
        select(StockReceipt.product_id, StockReceipt.product_prop_id, StockReceipt.unit_price)
        .where(StockReceipt.product_id.in_(product_ids), StockReceipt.product_prop_id.is_not(None), *stock_in_conditions())
        .order_by(StockReceipt.product_prop_id, StockReceipt.created_at.desc(), StockReceipt.id.desc())
        .distinct(StockReceipt.product_prop_id)
    )).all()
    for product_id, prop_id, unit_price in newest:
        result.setdefault(str(product_id), {"by_currency": [], "variants": {}, "values": {}}).setdefault("stock_prices", {})[str(prop_id)] = format(
            Decimal(str(unit_price or 0)), ".2f")
    return result


async def newest_stock_prices(db: AsyncSession, prop_ids: list[UUID]) -> dict[str, str]:
    """``{prop_id: unit price of the variant's newest stock row}``; variants without a stock row are left out."""
    if not prop_ids:
        return {}
    rows = (await db.execute(
        select(StockReceipt.product_prop_id, StockReceipt.unit_price)
        .where(StockReceipt.product_prop_id.in_(prop_ids), *stock_in_conditions())
        .order_by(StockReceipt.product_prop_id, StockReceipt.created_at.desc(), StockReceipt.id.desc())
        .distinct(StockReceipt.product_prop_id)
    )).all()
    return {str(prop_id): format(Decimal(str(unit_price or 0)), ".2f") for prop_id, unit_price in rows}


def newest_stock_price_sql():
    """The same price as a correlated SQL expression, to sort variants by it."""
    return (
        select(StockReceipt.unit_price)
        .where(StockReceipt.product_prop_id == ProductProp.id, *stock_in_conditions())
        .order_by(StockReceipt.created_at.desc(), StockReceipt.id.desc()).limit(1)
        .correlate(ProductProp).scalar_subquery()
    )


async def variant_averages(db: AsyncSession, prop_ids: list[UUID]) -> dict[str, dict[str, str]]:
    """``{prop_id: {currency: amount}}`` for a page of variants (the Products page)."""
    if not prop_ids:
        return {}
    rows = (await db.execute(
        select(
            StockReceipt.product_prop_id, StockReceipt.currency,
            on_hand_value(), func.sum(StockReceipt.remaining_quantity),
        )
        .where(StockReceipt.product_prop_id.in_(prop_ids), *average_conditions())
        .group_by(StockReceipt.product_prop_id, StockReceipt.currency)
    )).all()
    result: dict[str, dict[str, str]] = {}
    for prop_id, currency, total, units in rows:
        if (amount := money(total, units)) is not None:
            result.setdefault(str(prop_id), {})[str(currency or "EGP").upper()] = amount
    return result


def apply_averages(serialized: list[dict], averages: dict[str, dict]) -> None:
    """Add the prices taken from the stock rows to each serialized product and its variants.

    Product: ``avg_price_by_currency`` and the total value of its stock on hand (``inventory_value*``).
    Variant: ``avg_price``, ``stock_price`` (unit price of its newest stock row, 0.00 without one) and
    ``batch_total_value`` (sum of unit price x units left over its stock rows that still hold units).
    """
    for product in serialized:
        entry = averages.get(str(product.get("id")), {})
        product["avg_price_by_currency"] = entry.get("by_currency", [])
        for prop in product.get("product_props") or []:
            prop_id, code = str(prop.get("id")), str(prop.get("currency") or "").upper()
            prop["avg_price"] = entry.get("variants", {}).get(prop_id, {}).get(code)
            prop["stock_price"] = entry.get("stock_prices", {}).get(prop_id, "0.00")  # no stock row: 0
            prop["batch_total_value"] = format(entry.get("values", {}).get(prop_id, {}).get(code, Decimal(0)).quantize(_CENT, rounding=ROUND_HALF_UP), ".2f")
        rows = entry.get("value_by_currency", [])
        product["inventory_value_by_currency"] = rows
        single = rows[0] if len(rows) == 1 else None
        if not rows:  # nothing in stock: 0 in the product's currency
            single = {"amount": "0.00", "currency": product.get("currency")}
        product["inventory_value"] = single["amount"] if single else None
        product["inventory_value_currency"] = single["currency"] if single else None
