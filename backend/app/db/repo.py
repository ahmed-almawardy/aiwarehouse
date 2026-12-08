from typing import Any, Sequence

from sqlalchemy import select, exists, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped
from sqlalchemy.sql.operators import eq

from app.models import ProductProp, Product, ProductMerchantStock, Merchant


async def get_props(db: AsyncSession, product: Product) -> list[ProductProp]:
    """get ProductPros for a Product"""

    return list((await db.scalars(
        select(ProductProp).where(ProductProp.product_id == product.id)
        .order_by(ProductProp.created_at.asc(), ProductProp.id.asc()).with_for_update()
    )).all())


async def select_product_merchant_stock_forupdate(db: AsyncSession, product: Product ) -> Sequence[ProductMerchantStock]:
    return (
        await db.scalars(
            select(ProductMerchantStock)
            .where(ProductMerchantStock.product_id == product.id)
            .with_for_update())
    ).all()


async def get_product_merchant_stock_forupdate(db, prop: ProductProp, merchant: Merchant) -> ProductMerchantStock:
    return await db.scalar(
        select(ProductMerchantStock)
        .where(
            ProductMerchantStock.product_prop_id == prop.id,
            ProductMerchantStock.merchant_id == merchant.id,
        )
        .with_for_update()
    )


async def get_product(db: AsyncSession, fields_values: Sequence[tuple[Mapped[Any], Any]]):
    return await db.scalar(
        select(Product).where(or_(eq(field, value) for field, value in fields_values)).limit(1).order_by(Product.created_at.desc())
    )


async def is_existed(db: AsyncSession, fields_values: Sequence[tuple[Mapped[Any], Any]]) -> bool:
    return await db.scalar(
        exists().where(or_(eq(field, value) for field, value in fields_values)).select()
    )