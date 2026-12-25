"""Product-level values derived from variants (ProductProp) and merchant SKUs.

Since revision 0f1a5cedf60d a Product no longer stores price, quantity, colour or SKU:

* quantity  = SUM(ProductProp.quantity) of its variants;
* price     = the newest variant's price (display summary only);
* SKUs      = ProductPropsMerchantsSku rows, one code per (variant, merchant).

Every service reads these values through this module, so the rule lives in one place.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models.entities import Merchant, Product, ProductProp, ProductPropsMerchantsSku
from app.services.field_errors import FieldValueError

MAX_QUANTITY = 2_147_483_647


def product_quantity_sql():
    """Correlated SQL expression for a product's total units (filters and sorting)."""
    return (
        select(func.coalesce(func.sum(ProductProp.quantity), 0))
        .where(ProductProp.product_id == Product.id)
        .correlate(Product)
        .scalar_subquery()
    )


def sku_search_condition(term: str):
    """Products having a merchant SKU that matches an ILIKE pattern."""
    return Product.id.in_(
        select(ProductPropsMerchantsSku.product_id).where(ProductPropsMerchantsSku.sku.ilike(term))
    )


def product_by_sku_statement(sku: str):
    """SELECT Product by one of its merchant SKUs (exact match)."""
    return select(Product).join(ProductPropsMerchantsSku, ProductPropsMerchantsSku.product_id == Product.id).where(
        ProductPropsMerchantsSku.sku == sku.strip()
    )


async def product_total_quantity(db: AsyncSession, product_id: UUID) -> int:
    """Units across all variants, including changes pending in this session (sessions use autoflush=False)."""
    await db.flush()
    total = await db.scalar(
        select(func.coalesce(func.sum(ProductProp.quantity), 0)).where(ProductProp.product_id == product_id)
    )
    return int(total or 0)


def check_quantity_range(total: int) -> int:
    if not 0 <= total <= MAX_QUANTITY:
        raise ValueError("The resulting product quantity is outside the supported range.")
    return total


def first_sku(rows: Iterable[ProductPropsMerchantsSku] | None) -> str | None:
    ordered = sorted(rows or [], key=lambda row: (row.created_at is None, row.created_at, row.id))
    return ordered[0].sku if ordered else None


def normalize_sku(value: str) -> str:
    sku = " ".join((value or "").split())
    if not sku or len(sku) > 100:
        raise FieldValueError("Every SKU must be 1-100 characters.", field="skus", reason="sku_length", values=[sku or value or ""])
    return sku


async def validate_merchant_skus(
    db: AsyncSession, entries: Sequence[tuple[UUID | str, str]], *, exclude_prop_id: UUID | None = None,
) -> list[tuple[Merchant, str]]:
    """Resolve (merchant_id, sku) pairs: active merchants, SKUs unique in the request and in the database."""
    resolved: list[tuple[Merchant, str]] = []
    seen: set[str] = set()
    for merchant_id, raw_sku in entries:
        sku = normalize_sku(raw_sku)
        if sku.lower() in seen:
            raise FieldValueError(f"SKU '{sku}' is entered more than once.", field="skus", reason="sku_repeated", values=[sku])
        seen.add(sku.lower())
        try:
            merchant = await db.get(Merchant, UUID(str(merchant_id)))
        except (TypeError, ValueError):
            merchant = None
        if merchant is None or not merchant.is_active:
            raise FieldValueError(f"The merchant selected for SKU '{sku}' is not an active merchant.", field="merchant", reason="merchant_inactive", values=[sku])
        resolved.append((merchant, sku))
    if resolved:
        statement = select(ProductPropsMerchantsSku.sku).where(
            func.lower(ProductPropsMerchantsSku.sku).in_([sku.lower() for _merchant, sku in resolved])
        )
        if exclude_prop_id is not None:
            statement = statement.where(ProductPropsMerchantsSku.prop_id != exclude_prop_id)
        taken = (await db.scalars(statement)).all()
        if taken:
            raise FieldValueError(
                f"SKU already assigned to another variant: {', '.join(sorted(taken))}.", field="skus", reason="sku_taken", values=sorted(taken),
            )
    return resolved


def add_merchant_skus(db: AsyncSession, prop: ProductProp, entries: Sequence[tuple[Merchant, str]]) -> list[ProductPropsMerchantsSku]:
    if not entries:
        return []
    rows = [
        ProductPropsMerchantsSku(prop_id=prop.id, product_id=prop.product_id, merchant_id=merchant.id, sku=sku)
        for merchant, sku in entries
    ]
    db.add_all(rows)
    return rows


def serialize_merchant_skus(rows: Iterable[ProductPropsMerchantsSku] | None) -> list[dict]:
    ordered = sorted(rows or [], key=lambda row: (row.created_at is None, row.created_at, row.id))
    return [
        {
            "id": row.id,
            "sku": row.sku,
            "merchant_id": str(row.merchant_id),
            "merchant_name": row.merchant.name if "merchant" in row.__dict__ and row.merchant else None,
        }
        for row in ordered
    ]


async def variant_merchant_skus(db: AsyncSession, prop_ids: Iterable[UUID | None]) -> dict[UUID, list[dict]]:
    """``{variant id: every merchant's SKU of it}`` for a page of ledger rows (a row whose variant was deleted has no id)."""
    found = defaultdict(list)
    if wanted := {prop_id for prop_id in prop_ids if prop_id}:
        for row in await db.scalars(select(ProductPropsMerchantsSku).options(joinedload(ProductPropsMerchantsSku.merchant))
                                    .where(ProductPropsMerchantsSku.prop_id.in_(wanted))):
            found[row.prop_id].append(row)
    return {prop_id: serialize_merchant_skus(rows) for prop_id, rows in found.items()}
