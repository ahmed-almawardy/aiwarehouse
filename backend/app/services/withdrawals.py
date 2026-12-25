"""Withdraw a batch (variant) out of inventory to a merchant, and list past withdrawals.

A withdrawal permanently removes units from our stock and hands them to a merchant:

* ``ProductProp.quantity`` (and so the derived product total) goes down by the withdrawn units;
* one ``StockMovement`` (``withdrawal``, negative delta, batch before/after) is appended to the ledger;
* one ``MerchantStockMovement`` keeps a readable snapshot of what was sent, to whom and at what price.

Only *unassigned* units can be withdrawn (units already allocated to a merchant balance are not
touched), so the existing allocation arithmetic stays correct. With ``receipt_id`` the units come out of that
stock row (Stock Out page); without it, out of the variant's oldest stock rows. The caller owns the transaction.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    Merchant, MerchantStockMovement, Product, ProductMerchantStock, ProductProp, ProductPropsMerchantsSku, StockMovement,
    StockReceipt, User,
)
from app.services.inventory import resolve_active_merchant
from app.services.product_aggregates import product_total_quantity, variant_merchant_skus

WITHDRAWAL = "withdrawal"
_MAX_INT = 2_147_483_647


def _uuid(value, label: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {label} identifier.") from exc


async def withdraw_batch(
    db: AsyncSession,
    product_id,
    prop_id,
    *,
    merchant_id,
    quantity: int | None = None,
    receipt_id=None,
    note: str | None = None,
    actor_user_id=None,
    unit_price: Decimal | None = None,
) -> dict:
    """Send ``quantity`` units (default: every available unit) of one batch to a merchant.

    ``unit_price``: what the units cost (a stock-out order prices each stock row at its own price); default the variant's.
    """
    product = await db.scalar(select(Product).where(Product.id == _uuid(product_id, "product")).with_for_update())
    if product is None:
        raise LookupError("Product not found.")
    prop = await db.scalar(select(ProductProp).where(
        ProductProp.id == _uuid(prop_id, "batch"), ProductProp.product_id == product.id,
    ).with_for_update())
    if prop is None:
        raise LookupError("This batch does not belong to the product.")
    merchant = await resolve_active_merchant(db, merchant_id)
    if merchant is None:
        raise ValueError("Select an active merchant to withdraw to.")

    allocated = int(await db.scalar(
        select(func.coalesce(func.sum(ProductMerchantStock.quantity), 0))
        .where(ProductMerchantStock.product_prop_id == prop.id)
    ) or 0)
    batch_before = int(prop.quantity or 0)
    product_before = await product_total_quantity(db, product.id)
    available = max(batch_before - allocated, 0)
    if quantity is None:
        quantity = available
        if receipt_id:  # the whole row (as far as the available units go)
            row_left = await db.scalar(select(StockReceipt.remaining_quantity).where(StockReceipt.id == _uuid(receipt_id, "stock row")))
            quantity = min(available, int(row_left or 0)) or None
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 0 < quantity <= _MAX_INT:
        if available == 0:
            raise ValueError("This batch has no units available to withdraw.")
        raise ValueError("Withdrawal quantity must be a positive whole number.")
    if quantity > available:
        raise ValueError(f"Only {available} unit(s) of this batch are available to withdraw; {quantity} were requested.")
    if quantity > product_before:
        raise ValueError(f"The product total is {product_before}; {quantity} unit(s) cannot be withdrawn.")

    from app.services.receipts import take_from_row, take_oldest
    stock_row = await take_from_row(db, prop, receipt_id, quantity) if receipt_id else None
    if stock_row is None:
        await take_oldest(db, prop.id, quantity)
    prop.quantity = batch_before - quantity
    product_after = product_before - quantity
    # The merchant's own SKU for this variant (fallback: any SKU of the variant) for the readable snapshot.
    sku = await db.scalar(
        select(ProductPropsMerchantsSku.sku).where(ProductPropsMerchantsSku.prop_id == prop.id)
        .order_by((ProductPropsMerchantsSku.merchant_id != merchant.id), ProductPropsMerchantsSku.created_at).limit(1)
    )
    try:  # same tolerance as the other inventory operations: an unknown actor is simply not recorded
        actor = UUID(str(actor_user_id)) if actor_user_id else None
    except (TypeError, ValueError):
        actor = None
    text = (note or "").strip()[:1000] or None
    price = Decimal(prop.price or 0) if unit_price is None else Decimal(unit_price)
    ledger = StockMovement(
        product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id,
        quantity_delta=-quantity, quantity_before=batch_before, quantity_after=prop.quantity,
        movement_type=WITHDRAWAL, actor_user_id=actor,
        note=text or f"Withdrew {quantity} unit(s) to {merchant.name} at {price:.2f} {prop.currency} per unit.",
    )
    db.add(ledger)
    await db.flush()
    record = MerchantStockMovement(
        stock_movement_id=ledger.id, stock_receipt_id=stock_row.id if stock_row else None,
        product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id,
        movement_type=WITHDRAWAL, quantity=quantity, unit_price=price, currency=prop.currency,
        product_name=product.name, product_sku=sku, color_name=prop.color_name, color_hex=prop.color_hex,
        batch_quantity_before=batch_before, batch_quantity_after=prop.quantity,
        product_quantity_before=product_before, product_quantity_after=product_after,
        note=text, actor_user_id=actor,
    )
    db.add(record)
    await db.flush()
    return withdrawal_dict(record, merchant_name=merchant.name, photo_url=_photo_url(prop.photo_path), style=prop.style, size=prop.size, label=prop.label)


def _photo_url(path: str | None) -> str | None:
    from app.services.catalog import media_url
    return (media_url(path) or None) if path and Path(path).is_file() else None


def withdrawal_dict(row: MerchantStockMovement, *, merchant_name: str | None, photo_url: str | None = None,
                    actor_email: str | None = None, style: str | None = None, size: str | None = None,
                    label: str | None = None, merchant_skus: list[dict] | None = None) -> dict:
    """``style`` / ``size`` / ``label`` / ``merchant_skus``: the variant's now (the movement keeps its colour as it was)."""
    price = Decimal(row.unit_price or 0)
    return {
        "id": str(row.id),
        "stock_movement_id": str(row.stock_movement_id) if row.stock_movement_id else None,
        "stock_receipt_id": str(row.stock_receipt_id) if row.stock_receipt_id else None,
        "product_id": str(row.product_id) if row.product_id else None,
        "product_prop_id": str(row.product_prop_id) if row.product_prop_id else None,
        "product_name": row.product_name, "product_sku": row.product_sku, "merchant_skus": merchant_skus,
        "merchant_id": str(row.merchant_id), "merchant_name": merchant_name,
        "movement_type": row.movement_type, "quantity": int(row.quantity),
        "unit_price": format(price, ".2f"), "total": format(price * int(row.quantity), ".2f"), "currency": row.currency,
        "color_name": row.color_name, "color_hex": row.color_hex, "style": style, "size": size, "label": label,
        "batch_quantity_before": row.batch_quantity_before, "batch_quantity_after": row.batch_quantity_after,
        "product_quantity_before": row.product_quantity_before, "product_quantity_after": row.product_quantity_after,
        "note": row.note, "photo_url": photo_url, "actor_email": actor_email,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def list_withdrawals(
    db: AsyncSession, *, search: str | None = None, merchant_id=None, limit: int = 25, offset: int = 0,
) -> dict:
    """Newest first, with the grand total per currency for the same filter."""
    conditions = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(or_(MerchantStockMovement.product_name.ilike(term), MerchantStockMovement.product_sku.ilike(term),
                              MerchantStockMovement.color_name.ilike(term), Merchant.name.ilike(term),
                              MerchantStockMovement.product_id.in_(select(Product.id).where(Product.name_ar.ilike(term)))))
    if merchant_id:
        conditions.append(MerchantStockMovement.merchant_id == _uuid(merchant_id, "merchant"))

    base = (select(MerchantStockMovement, Merchant.name, ProductProp.photo_path, User.email, ProductProp.style, ProductProp.size, ProductProp.label)
            .join(Merchant, Merchant.id == MerchantStockMovement.merchant_id)
            .outerjoin(ProductProp, ProductProp.id == MerchantStockMovement.product_prop_id)
            .outerjoin(User, User.id == MerchantStockMovement.actor_user_id)
            .where(*conditions))
    rows = (await db.execute(
        base.order_by(MerchantStockMovement.created_at.desc(), MerchantStockMovement.id.desc()).offset(offset).limit(limit)
    )).all()
    filtered = select(MerchantStockMovement.id).join(Merchant, Merchant.id == MerchantStockMovement.merchant_id).where(*conditions)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    sums = (await db.execute(
        select(MerchantStockMovement.currency, func.sum(MerchantStockMovement.quantity),
               func.sum(MerchantStockMovement.unit_price * MerchantStockMovement.quantity))
        .join(Merchant, Merchant.id == MerchantStockMovement.merchant_id).where(*conditions)
        .group_by(MerchantStockMovement.currency).order_by(MerchantStockMovement.currency)
    )).all()
    skus = await variant_merchant_skus(db, [row.product_prop_id for row, *_ in rows])
    return {
        "items": [withdrawal_dict(row, merchant_name=name, photo_url=_photo_url(photo), actor_email=email, style=style, size=size, label=label,
                                  merchant_skus=skus.get(row.product_prop_id, []) if row.product_prop_id else None)
                  for row, name, photo, email, style, size, label in rows],
        "total": total, "limit": limit, "offset": offset, "has_more": offset + len(rows) < total,
        "totals": [{"currency": cur, "quantity": int(qty or 0), "amount": format(Decimal(amount or 0), ".2f")} for cur, qty, amount in sums],
    }
