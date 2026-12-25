"""Stock in: add stock to an existing variant, and the Received from merchants ledger.

Every unit that enters a variant is one ``StockReceipt`` row:

* ``initial``    - the quantity a variant was created with (logged by ``create_product_prop_batch``);
* ``stock_in``   - stock added from the Stock In page: the variant keeps its colour and price, the
                   quantity goes up, and the row keeps the unit price paid this time (defaults to the
                   variant price) and the merchant it came from (one of the variant's SKU merchants);
* ``adjustment`` - a quantity correction while editing the variant (signed).

Each positive row is also a *stock row*: ``remaining_quantity`` is what is still in stock from it. A withdrawal
made from a row (Stock Out) takes from that row; every other decrease of the variant (sales, negative corrections,
a withdrawal that names no row) takes from the oldest rows first (``take_oldest``). Rows with nothing left are
hidden on the Stock In and Stock Out pages (``open_only``); the Received from merchants ledger keeps them all.

The caller owns the transaction.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    Merchant, Product, ProductProp, ProductPropsMerchantsSku, StockMovement, StockReceipt, User,
)
from app.services.inventory import validate_price
from app.services.product_aggregates import check_quantity_range, product_total_quantity, variant_merchant_skus

INITIAL, STOCK_IN, ADJUSTMENT = "initial", "stock_in", "adjustment"
_MAX_INT = 2_147_483_647


def _uuid(value, label: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {label} identifier.") from exc


def _actor(value) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None  # an unknown actor is simply not recorded, as in the other inventory operations


async def record_receipt(
    db: AsyncSession, product: Product, prop: ProductProp, *, receipt_type: str, quantity: int, before: int,
    unit_price=None, merchant: Merchant | None = None, sku: str | None = None, actor_user_id=None, note: str | None = None,
    find_merchant: bool = True,
) -> StockReceipt | None:
    """Append one ledger row. Without an explicit merchant, the variant's first merchant SKU is used."""
    if not quantity:
        return None
    if merchant is None and find_merchant:
        first = (await db.execute(
            select(ProductPropsMerchantsSku.sku, Merchant).join(Merchant, Merchant.id == ProductPropsMerchantsSku.merchant_id)
            .where(ProductPropsMerchantsSku.prop_id == prop.id)
            .order_by(ProductPropsMerchantsSku.created_at, ProductPropsMerchantsSku.id).limit(1)
        )).first()
        if first:
            sku, merchant = first
    if quantity < 0:  # a negative correction removes units: from the oldest stock rows first
        await take_oldest(db, prop.id, -quantity)
    row = StockReceipt(
        product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id if merchant else None,
        receipt_type=receipt_type, quantity=quantity, remaining_quantity=max(quantity, 0),
        unit_price=Decimal(unit_price if unit_price is not None else prop.price or 0), currency=prop.currency,
        product_name=product.name, merchant_name=merchant.name if merchant else None, sku=sku,
        color_name=prop.color_name, color_hex=prop.color_hex,
        variant_quantity_before=before, variant_quantity_after=before + quantity,
        note=(note or "").strip()[:1000] or None, actor_user_id=_actor(actor_user_id),
    )
    db.add(row)
    await db.flush()
    return row


async def take_oldest(db: AsyncSession, prop_id, units: int) -> None:
    """``units`` left the variant without naming a stock row: take them from its oldest open rows.

    Units that no row accounts for (stock from before the ledger) are simply not tracked here.
    """
    if units <= 0 or prop_id is None:
        return
    rows = (await db.scalars(
        select(StockReceipt).where(StockReceipt.product_prop_id == prop_id, StockReceipt.remaining_quantity > 0)
        .order_by(StockReceipt.created_at, StockReceipt.id).with_for_update()
    )).all()
    for row in rows:
        if units <= 0:
            break
        taken = min(units, row.remaining_quantity)
        row.remaining_quantity -= taken
        units -= taken
    await db.flush()


async def take_from_row(db: AsyncSession, prop: ProductProp, receipt_id, units: int) -> StockReceipt:
    """Withdraw ``units`` from one stock row of this variant (Stock Out)."""
    row = await db.scalar(select(StockReceipt).where(
        StockReceipt.id == _uuid(receipt_id, "stock row"), StockReceipt.product_prop_id == prop.id,
    ).with_for_update())
    if row is None:
        raise LookupError("This stock row does not belong to the variant.")
    if units > row.remaining_quantity:
        raise ValueError(f"Only {row.remaining_quantity} unit(s) are left in this stock row; {units} were requested.")
    row.remaining_quantity -= units
    await db.flush()
    return row


def _stock_in_price(value) -> Decimal:
    """A stock-in's unit price: the one price that may be negative (a credit); it must still fit NUMERIC(12,2)."""
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Batch price must be a valid money amount.") from exc
    if not amount.is_finite() or abs(amount) > Decimal("9999999999.99"):
        raise ValueError("Batch price must be a valid money amount.")
    return amount


async def receive_variant_stock(
    db: AsyncSession, product_id, prop_id, *, merchant_id, quantity, unit_price=None, note: str | None = None, actor_user_id=None,
) -> dict:
    """Add ``quantity`` units to one variant, received from one of the variant's merchants."""
    product = await db.scalar(select(Product).where(Product.id == _uuid(product_id, "product")).with_for_update())
    if product is None:
        raise LookupError("Product not found.")
    prop = await db.scalar(select(ProductProp).where(
        ProductProp.id == _uuid(prop_id, "variant"), ProductProp.product_id == product.id,
    ).with_for_update())
    if prop is None:
        raise LookupError("This variant does not belong to the product.")
    found = (await db.execute(
        select(ProductPropsMerchantsSku.sku, Merchant).join(Merchant, Merchant.id == ProductPropsMerchantsSku.merchant_id)
        .where(ProductPropsMerchantsSku.prop_id == prop.id, ProductPropsMerchantsSku.merchant_id == _uuid(merchant_id, "merchant"))
        .order_by(ProductPropsMerchantsSku.created_at).limit(1)
    )).first()
    if found is None or not found[1].is_active:
        raise ValueError("Select one of this variant's active merchants.")
    sku, merchant = found
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 0 < quantity <= _MAX_INT:
        raise ValueError("Stock-in quantity must be a positive whole number.")
    price = validate_price(prop.price) if unit_price is None else _stock_in_price(unit_price)
    check_quantity_range(await product_total_quantity(db, product.id) + quantity)

    before = int(prop.quantity or 0)
    prop.quantity = before + quantity
    # The general stock ledger (dashboard analytics count `restock` as received stock).
    db.add(StockMovement(
        product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id,
        quantity_delta=quantity, quantity_before=before, quantity_after=prop.quantity,
        movement_type="restock", actor_user_id=_actor(actor_user_id),
        note=f"Stock in: {quantity} unit(s) from {merchant.name} at {price:.2f} {prop.currency} per unit.",
    ))
    row = await record_receipt(
        db, product, prop, receipt_type=STOCK_IN, quantity=quantity, before=before, unit_price=price,
        merchant=merchant, sku=sku, actor_user_id=actor_user_id, note=note,
    )
    return receipt_dict(row, photo_url=None, actor_email=None)


def receipt_dict(row: StockReceipt, *, photo_url: str | None, actor_email: str | None, live: dict | None = None) -> dict:
    """API shape of one receipt. ``live`` holds the variant/product/merchant as they are now (edits show at once)."""
    live = live or {}
    price = Decimal(row.unit_price or 0)
    pick = lambda key, snapshot: live.get(key) if live.get(key) is not None else snapshot  # noqa: E731
    return {
        "id": str(row.id),
        "receipt_type": row.receipt_type,
        "product_id": str(row.product_id) if row.product_id else None,
        "product_prop_id": str(row.product_prop_id) if row.product_prop_id else None,
        "product_name": pick("product_name", row.product_name),
        "brand": live.get("brand"),
        "merchant_id": str(row.merchant_id) if row.merchant_id else None,
        "merchant_name": pick("merchant_name", row.merchant_name),
        "sku": row.sku,
        "merchant_skus": live.get("merchant_skus"),
        "quantity": int(row.quantity),
        "unit_price": format(price, ".2f"),
        "total": format(price * int(row.quantity), ".2f"),
        "currency": row.currency,
        "color_name": pick("color_name", row.color_name),
        "color_hex": pick("color_hex", row.color_hex),
        "style": live.get("style"), "size": live.get("size"), "label": live.get("label"),  # the variant's, beside its colour
        "description_ar": live.get("description_ar"),
        "description_en": live.get("description_en"),
        "remaining_quantity": int(row.remaining_quantity or 0),
        "variant_quantity_before": row.variant_quantity_before,
        "variant_quantity_after": row.variant_quantity_after,
        "variant_quantity": live.get("variant_quantity"),
        "note": row.note,
        "photo_url": photo_url,
        "received_by": actor_email,
        "received_at": row.created_at.isoformat() if row.created_at else None,
    }


async def list_receipts(
    db: AsyncSession, *, search: str | None = None, merchant_id=None, product_id=None, product_prop_id=None,
    open_only: bool = False, limit: int = 25, offset: int = 0, oldest_first: bool = False,
) -> dict:
    """Newest stock-ins first (oldest first with ``oldest_first``), with totals per currency for the same filter.

    ``product_prop_id`` + ``open_only``: one variant's stock rows that still hold units (Stock In / Stock Out pages).
    The ledger (no ``product_prop_id``) also gives every merchant's SKU of each row's variant.
    """
    from app.services.withdrawals import _photo_url

    conditions = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(or_(
            func.coalesce(Product.name, StockReceipt.product_name).ilike(term), Product.name_ar.ilike(term), Product.brand.ilike(term),
            StockReceipt.sku.ilike(term), func.coalesce(Merchant.name, StockReceipt.merchant_name).ilike(term),
            func.coalesce(ProductProp.color_name, StockReceipt.color_name).ilike(term),
        ))
    if merchant_id:
        conditions.append(StockReceipt.merchant_id == _uuid(merchant_id, "merchant"))
    if product_id:  # the stock rows of one product
        conditions.append(StockReceipt.product_id == _uuid(product_id, "product"))
    if product_prop_id:  # the stock rows of one variant
        conditions.append(StockReceipt.product_prop_id == _uuid(product_prop_id, "variant"))
    if open_only:  # withdrawn or sold rows are not shown on the Stock In / Stock Out pages
        conditions.append(StockReceipt.remaining_quantity > 0)

    joined = (
        select(StockReceipt.id)
        .outerjoin(Product, Product.id == StockReceipt.product_id)
        .outerjoin(ProductProp, ProductProp.id == StockReceipt.product_prop_id)
        .outerjoin(Merchant, Merchant.id == StockReceipt.merchant_id)
        .where(*conditions)
    )
    rows = (await db.execute(
        joined.with_only_columns(StockReceipt, Product, ProductProp, Merchant.name, User.email)
        .outerjoin(User, User.id == StockReceipt.actor_user_id)
        .order_by(*((StockReceipt.created_at.asc(), StockReceipt.id.asc()) if oldest_first else (StockReceipt.created_at.desc(), StockReceipt.id.desc())))
        .offset(offset).limit(limit)
    )).all()
    total = int(await db.scalar(select(func.count()).select_from(joined.subquery())) or 0)
    sums = (await db.execute(
        joined.with_only_columns(StockReceipt.currency, func.count(), func.sum(StockReceipt.quantity),
                                 func.sum(StockReceipt.unit_price * StockReceipt.quantity), func.sum(StockReceipt.remaining_quantity))
        .group_by(StockReceipt.currency).order_by(StockReceipt.currency)
    )).all()

    skus = {} if product_prop_id else await variant_merchant_skus(db, [row.product_prop_id for row, *_ in rows])

    def live(product: Product | None, prop: ProductProp | None, merchant_name: str | None) -> dict:
        return {
            "merchant_skus": skus.get(prop.id, []) if prop and not product_prop_id else None,
            "product_name": product.name if product else None, "brand": product.brand if product else None,
            "merchant_name": merchant_name, "color_name": prop.color_name if prop else None,
            "color_hex": prop.color_hex if prop else None,
            "style": prop.style if prop else None, "size": prop.size if prop else None, "label": prop.label if prop else None,
            "description_ar": prop.description_ar if prop else None, "description_en": prop.description_en if prop else None,
            "variant_quantity": int(prop.quantity or 0) if prop else None,
        }

    return {
        "items": [
            receipt_dict(row, photo_url=_photo_url(prop.photo_path) if prop else None, actor_email=email,
                         live=live(product, prop, merchant_name))
            for row, product, prop, merchant_name, email in rows
        ],
        "total": total, "limit": limit, "offset": offset, "has_more": offset + len(rows) < total,
        "totals": [
            {"currency": currency, "receipts": int(count), "quantity": int(quantity or 0), "amount": format(Decimal(amount or 0), ".2f"),
             "remaining": int(remaining or 0)}
            for currency, count, quantity, amount, remaining in sums
        ],
    }
