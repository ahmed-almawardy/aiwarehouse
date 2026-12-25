"""The Products page: one row per variant (not per stock row, unlike the withdrawals ledger), a product's variants together.

Each row shows the variant's photo, its product and color, barcode, category, price (its newest stock row's unit price; 0 without one or
when the quantity is 0), the units available, its availability and its stock status, and can be sorted by any of them. Its details
add when it was added and by whom, the average price (the mean unit price of the units in stock, services/stock_pricing.py) and
every merchant's SKU.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.entities import (
    Category,
    Product,
    ProductBarcode,
    ProductMerchantStock,
    ProductProp,
    ProductPropsMerchantsSku,
    Subcategory,
    User,
)
from app.services.catalog import media_url
from app.services.product_aggregates import serialize_merchant_skus
from app.services.stock_pricing import newest_stock_price_sql, newest_stock_prices, variant_averages


def stock_level(units: int) -> str:
    """``out_of_stock`` (none), ``low_stock`` (``LOW_STOCK_QUANTITY`` units or fewer) or ``in_stock``."""
    return "out_of_stock" if units <= 0 else "low_stock" if units <= settings.low_stock_quantity else "in_stock"


def _level_order(units):
    """``stock_level`` in SQL, as its place in the order in stock, low, out."""
    return case((units > settings.low_stock_quantity, 0), (units > 0, 1), else_=2)


def _available_units():
    """The units no merchant holds, in SQL: the ones that can go out now (services/withdrawals.py)."""
    held = select(func.coalesce(func.sum(ProductMerchantStock.quantity), 0)).where(
        ProductMerchantStock.product_prop_id == ProductProp.id).correlate(ProductProp).scalar_subquery()
    return func.greatest(ProductProp.quantity - held, 0)


#: What each column of the page sorts by, which is what it shows. ``name_ar``: the Arabic title, else the English one.
SORTS = {
    "created": lambda: [ProductProp.created_at],
    "photo": lambda: [case((func.coalesce(ProductProp.photo_path, "") != "", 1), else_=0)],  # the variants without a photo first
    "name": lambda: [func.lower(Product.name)],
    "name_ar": lambda: [func.lower(func.coalesce(func.nullif(Product.name_ar, ""), Product.name))],
    "barcode": lambda: [select(ProductBarcode.value).where(ProductBarcode.product_prop_id == ProductProp.id)
                        .correlate(ProductProp).scalar_subquery()],
    "category": lambda: [func.lower(Category.name), func.lower(Subcategory.name)],
    "price": lambda: [case((ProductProp.quantity > 0, func.coalesce(newest_stock_price_sql(), 0)), else_=0)],
    "quantity": lambda: [_available_units()],
    "availability": lambda: [_level_order(_available_units())],
    "stock_status": lambda: [_level_order(ProductProp.quantity)],
}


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
    db: AsyncSession, *, search: str | None = None, stock_status: str | None = None, sort: str = "created", order: str = "desc",
    limit: int = 25, offset: int = 0, with_total: bool = True, show_actor: bool = True, with_skus: bool = False, grouped: bool = False,
) -> dict:
    """Variants, newest first unless ``sort`` (one of ``SORTS``) and ``order`` say otherwise; rows that tie stay newest first.
    ``with_total=False`` fetches one extra row instead of counting (read-only accounts). ``with_skus``: each row also has its merchant SKUs.
    ``grouped``: a product's variants come together, and ``limit``, ``offset`` and ``total`` count products, so no product is cut
    by the end of a page. A product stands where the first of its variants would in that order; ``product_variants`` is how many
    it has in all, found by the search or not. Its variants follow the same order, or the order they were added in for ``created``."""
    conditions = search_conditions(search, stock_status)
    options = [selectinload(ProductProp.barcodes), selectinload(ProductProp.merchant_stocks)]
    if with_skus:
        options.append(selectinload(ProductProp.sku_rel).selectinload(ProductPropsMerchantsSku.merchant))
    base = select(ProductProp, Product, User.email, Category.name, Subcategory.name).join(Product, Product.id == ProductProp.product_id).join(
        Category, Category.id == Product.category_id).outerjoin(
        User, User.id == ProductProp.created_by_user_id,
    ).outerjoin(Subcategory, Subcategory.id == Product.subcategory_id).options(*options).where(*conditions)
    columns = SORTS.get(sort, SORTS["created"])()

    def ranked(values):
        return ((value.asc() if order == "asc" else value.desc()).nulls_last() for value in values)

    ordered = base.order_by(*ranked(columns), ProductProp.created_at.desc(), ProductProp.id.desc())
    total: int | None = None
    counts: dict = {}
    if grouped:
        keys = select(
            ProductProp.product_id.label("product_id"), ProductProp.created_at.label("added"),
            *(column.label(f"key_{index}") for index, column in enumerate(columns)),
        ).join(Product, Product.id == ProductProp.product_id).join(Category, Category.id == Product.category_id).outerjoin(
            Subcategory, Subcategory.id == Product.subcategory_id).where(*conditions).subquery()
        first = func.min if order == "asc" else func.max
        page = select(keys.c.product_id).group_by(keys.c.product_id).order_by(
            *ranked(first(keys.c[f"key_{index}"]) for index in range(len(columns))), func.max(keys.c.added).desc(), keys.c.product_id.desc(),
        ).offset(offset)
        if with_total:
            total = int(await db.scalar(select(func.count(keys.c.product_id.distinct()))) or 0)
            products = list((await db.scalars(page.limit(limit))).all())
            has_more = offset + len(products) < total
        else:
            products = list((await db.scalars(page.limit(limit + 1))).all())
            has_more = len(products) > limit
            products = products[:limit]
        place = {product_id: index for index, product_id in enumerate(products)}
        rows = (await db.execute(ordered.where(ProductProp.product_id.in_(products)))).all()
        if sort == "created":  # newest or oldest products first; a product's own variants stay as they were added, its main one first
            rows = sorted(rows, key=lambda row: (row[0].created_at, row[0].id))
        rows = sorted(rows, key=lambda row: place[row[1].id])
        counts = dict((await db.execute(select(ProductProp.product_id, func.count(ProductProp.id))
                                        .where(ProductProp.product_id.in_(products)).group_by(ProductProp.product_id))).all())
    elif with_total:
        total = int(await db.scalar(
            select(func.count(ProductProp.id)).join(Product, Product.id == ProductProp.product_id).where(*conditions)
        ) or 0)
        rows = (await db.execute(ordered.offset(offset).limit(limit))).all()
        has_more = offset + len(rows) < total
    else:
        rows = (await db.execute(ordered.offset(offset).limit(limit + 1))).all()
        has_more = len(rows) > limit
        rows = rows[:limit]
    averages = await variant_averages(db, [prop.id for prop, *_ in rows])
    prices = await newest_stock_prices(db, [prop.id for prop, *_ in rows])
    items = []
    for prop, product, email, category, subcategory in rows:
        quantity = max(int(prop.quantity or 0), 0)
        # Same rule as the catalogue (services/catalog.py): a merchant never holds less than 0.
        available = max(quantity - sum(max(int(row.quantity or 0), 0) for row in prop.merchant_stocks), 0)
        currency = str(prop.currency or settings.product_currency).upper()
        barcode = next(iter(prop.barcodes), None)
        has_photo = bool(prop.photo_path) and Path(prop.photo_path).is_file()
        items.append({
            "id": str(prop.id),
            "product_id": str(product.id),
            "product_name": product.name,
            "product_name_ar": product.name_ar,
            "brand": product.brand,
            "category": category,
            "subcategory_name": subcategory,
            "color_name": prop.color_name,
            "color_hex": prop.color_hex,
            "shape": prop.shape, "material": prop.material, "style": prop.style,
            "label": prop.label,
            "size": prop.size,
            "price": prices.get(str(prop.id), "0.00") if quantity > 0 else "0.00",  # newest stock row's unit price; 0 without stock
            "avg_price": averages.get(str(prop.id), {}).get(currency),
            "currency": currency,
            "quantity": quantity,
            "unassigned_quantity": available,  # not held by a merchant
            "availability": stock_level(available),  # can it go out now?
            "stock_status": stock_level(quantity),  # is it in stock at all?
            "photo_url": media_url(prop.photo_path) if has_photo else None,
            "barcode": barcode.value if barcode else None,
            "barcode_image": f"/api/v1/products/{product.id}/props/{prop.id}/barcode.svg" if barcode else None,
            "created_at": prop.created_at.isoformat() if prop.created_at else None,
            "added_by": email if show_actor else None,
            **({"product_variants": counts.get(product.id, 1)} if grouped else {}),
            **({"merchant_skus": serialize_merchant_skus(prop.sku_rel)} if with_skus else {}),
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": has_more}
