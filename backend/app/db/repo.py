from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ProductProp, Product, ProductMerchantStock, Merchant


async def get_props(db: AsyncSession, product: Product) -> list[ProductProp]:
    """get ProductPros for a Product"""

    return list((await db.scalars(
        select(ProductProp).where(ProductProp.product_id == product.id)
        .order_by(ProductProp.created_at.asc(), ProductProp.id.asc()).with_for_update()
    )).all())


async def select_product_merchant_stock_forupdate(db: AsyncSession, product: Product ) -> list[ProductMerchantStock]:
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