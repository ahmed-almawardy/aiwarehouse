"""Repository helpers (app.db.repo) and product aggregates (app.services.product_aggregates) on PostgreSQL.

Needs ``TEST_DATABASE_URL=postgresql+asyncpg://...``; skipped otherwise.
"""
import os
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.repo import get_product, get_props, is_existed
from app.models.entities import Merchant, Product, ProductProp, ProductPropsMerchantsSku
from app.services import product_aggregates as agg

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False, autoflush=False)() as session:
        yield session
    await engine.dispose()


async def _product(db, name="Galaxy S26", quantities=(4, 6), skus=("S26-BLK", "S26-WHT")):
    merchant = Merchant(id=uuid4(), name=f"Noon {uuid4().hex[:6]}", slug=f"noon-{uuid4().hex[:6]}", merchant_type="marketplace")
    product = Product(id=uuid4(), name=name, brand="Samsung", status="in_stock")
    db.add_all([merchant, product])
    props = []
    for quantity, sku in zip(quantities, skus):
        prop = ProductProp(id=uuid4(), product_id=product.id, price=Decimal("100"), quantity=quantity, color_name="أسود", color_hex="#000000")
        db.add(prop)
        await db.flush()
        db.add(ProductPropsMerchantsSku(prop_id=prop.id, product_id=product.id, merchant_id=merchant.id, sku=sku))
        props.append(prop)
    await db.commit()
    return product, props, merchant


async def test_get_product_and_is_existed_match_any_given_field(db):
    product, _props, _merchant = await _product(db)
    assert (await get_product(db, [(Product.name, "Galaxy S26")])).id == product.id
    assert (await get_product(db, [(Product.name, "nope"), (Product.id, product.id)])).id == product.id
    assert await get_product(db, [(Product.name, "nope")]) is None
    assert await is_existed(db, [(Product.brand, "Samsung")]) is True
    assert await is_existed(db, [(Product.brand, "Apple"), (Product.name, "iPhone")]) is False


async def test_get_props_returns_variants_oldest_first(db):
    product, props, _merchant = await _product(db, quantities=(1, 2, 3), skus=("A", "B", "C"))
    assert [prop.id for prop in await get_props(db, product)] == [prop.id for prop in props]


async def test_total_quantity_includes_unflushed_changes_and_sql_expression_agrees(db):
    product, props, _merchant = await _product(db)
    assert await agg.product_total_quantity(db, product.id) == 10
    props[0].quantity = 1  # autoflush=False: the helper must flush before summing
    assert await agg.product_total_quantity(db, product.id) == 7
    assert await db.scalar(select(agg.product_quantity_sql()).select_from(Product).where(Product.id == product.id)) == 7
    empty = Product(id=uuid4(), name="Empty", status="draft")
    db.add(empty)
    assert await agg.product_total_quantity(db, empty.id) == 0


async def test_sku_lookups_find_the_product(db):
    product, _props, _merchant = await _product(db)
    assert (await db.scalar(agg.product_by_sku_statement("  S26-WHT "))).id == product.id
    assert (await db.scalars(select(Product.id).where(agg.sku_search_condition("%s26-b%")))).all() == [product.id]


async def test_validate_merchant_skus_rules(db):
    _product_row, props, merchant = await _product(db)
    resolved = await agg.validate_merchant_skus(db, [(merchant.id, "  NEW  SKU ")])
    assert [(row.id, sku) for row, sku in resolved] == [(merchant.id, "NEW SKU")]
    # the variant that already owns the code may keep it when its SKUs are replaced
    assert await agg.validate_merchant_skus(db, [(merchant.id, "s26-blk")], exclude_prop_id=props[0].id)
    for entries, message in (
        ([(merchant.id, "s26-blk")], "already assigned"),
        ([(merchant.id, "X1"), (merchant.id, "x1")], "more than once"),
        ([(uuid4(), "X2")], "not an active merchant"),
        ([("not-a-uuid", "X3")], "not an active merchant"),
        ([(merchant.id, "   ")], "1-100 characters"),
    ):
        with pytest.raises(ValueError, match=message):
            await agg.validate_merchant_skus(db, entries)
    merchant.is_active = False
    with pytest.raises(ValueError, match="not an active merchant"):
        await agg.validate_merchant_skus(db, [(merchant.id, "X4")])


def test_pure_helpers():
    assert agg.check_quantity_range(0) == 0
    for bad in (-1, agg.MAX_QUANTITY + 1):
        with pytest.raises(ValueError):
            agg.check_quantity_range(bad)
    assert agg.first_sku([]) is None
    assert agg.serialize_merchant_skus(None) == []
