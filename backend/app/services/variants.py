"""The Products page: one row per variant (not per stock row, unlike the withdrawals ledger).

Each row shows the variant's photo, its product and color, price (its newest stock row's unit price; 0 without one or when the quantity is 0), quantity, when it was added and who added it.
The average price is the mean unit price of the units in stock (services/stock_pricing.py).
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.entities import (
    Product,
    ProductBarcode,
    ProductProp,
    ProductPropsMerchantsSku,
    User,
)
from app.services.catalog import media_url
from app.services.product_aggregates import serialize_merchant_skus
from app.services.stock_pricing import newest_stock_prices, variant_averages


def search_conditions(search: str | None, stock_status: str | None = None) -> list:
    """What a variant search looks in: names, brand, colour, SKUs and barcodes; stock_status: in_stock or sold_out."""
    conditions = []
    if search and search.strip():
        term = f"%{search.strip()}%"
        conditions.append(or_(
            Product.name.ilike(term), Product.name_ar.ilike(term), Product.brand.ilike(term),
            ProductProp.color_name.ilike(term),
            exists().where(ProductPropsMerchantsSku.prop_id == ProductProp.id, ProductPropsMerchantsSku.sku.ilike(term)),
            exists().where(ProductBarcode.product_prop_id == ProductProp.id, ProductBarcode.value.ilike(term)),
        ))
    if stock_status == "in_stock":
        conditions.append(ProductProp.quantity > 0)
    elif stock_status == "sold_out":
        conditions.append(ProductProp.quantity <= 0)
    return conditions


async def list_variants(
    db: AsyncSession, *, search: str | None = None, stock_status: str | None = None,
    limit: int = 25, offset: int = 0, with_total: bool = True, show_actor: bool = True, with_stock: bool = False,
) -> dict:
    """Variants newest first. ``with_total=False`` fetches one extra row instead of counting (read-only accounts).
    ``with_stock`` (Admin / Dev, for Reports & tools): each row also has its units not held by a merchant
    (``unassigned_quantity``) and its merchant SKUs."""
    conditions = search_conditions(search, stock_status)
    options = [selectinload(ProductProp.barcodes)]
    if with_stock:
        options += [selectinload(ProductProp.merchant_stocks),
                    selectinload(ProductProp.sku_rel).selectinload(ProductPropsMerchantsSku.merchant)]
    base = select(ProductProp, Product, User.email).join(Product, Product.id == ProductProp.product_id).outerjoin(
        User, User.id == ProductProp.created_by_user_id,
    ).options(*options).where(*conditions)
    ordered = base.order_by(ProductProp.created_at.desc(), ProductProp.id.desc()).offset(offset)
    total: int | None = None
    if with_total:
        total = int(await db.scalar(
            select(func.count(ProductProp.id)).join(Product, Product.id == ProductProp.product_id).where(*conditions)
        ) or 0)
        rows = (await db.execute(ordered.limit(limit))).all()
        has_more = offset + len(rows) < total
    else:
        rows = (await db.execute(ordered.limit(limit + 1))).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
    averages = await variant_averages(db, [prop.id for prop, _, _ in rows])
    prices = await newest_stock_prices(db, [prop.id for prop, _, _ in rows])
    items = []
    for prop, product, email in rows:
        currency = str(prop.currency or settings.product_currency).upper()
        barcode = next(iter(prop.barcodes), None)
        has_photo = bool(prop.photo_path) and Path(prop.photo_path).is_file()
        items.append({
            "id": str(prop.id),
            "product_id": str(product.id),
            "product_name": product.name,
            "product_name_ar": product.name_ar,
            "brand": product.brand,
            "color_name": prop.color_name,
            "color_hex": prop.color_hex,
            "shape": prop.shape, "material": prop.material, "style": prop.style,
            "label": prop.label,
            "size": prop.size,
            "price": prices.get(str(prop.id), "0.00") if int(prop.quantity or 0) > 0 else "0.00",  # newest stock row's unit price; 0 without stock
            "avg_price": averages.get(str(prop.id), {}).get(currency),
            "currency": currency,
            "quantity": max(int(prop.quantity or 0), 0),
            "photo_url": media_url(prop.photo_path) if has_photo else None,
            "barcode": barcode.value if barcode else None,
            "barcode_image": f"/api/v1/products/{product.id}/props/{prop.id}/barcode.svg" if barcode else None,
            "created_at": prop.created_at.isoformat() if prop.created_at else None,
            "added_by": email if show_actor else None,
            **({
                # Same rule as the catalogue (services/catalog.py): a merchant never holds less than 0.
                "unassigned_quantity": max(max(int(prop.quantity or 0), 0) - sum(max(int(row.quantity or 0), 0) for row in prop.merchant_stocks), 0),
                "merchant_skus": serialize_merchant_skus(prop.sku_rel),
            } if with_stock else {}),
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": has_more}
