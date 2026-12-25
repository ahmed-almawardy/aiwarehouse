"""Batch withdrawals to merchants and batch editing from the product editor.

Needs a real PostgreSQL (``TEST_DATABASE_URL=postgresql+asyncpg://...``); skipped otherwise.
"""
import os
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models.entities import (
    Merchant, MerchantStockMovement, Product, ProductMerchantStock, ProductProp, ProductPropsMerchantsSku, StockMovement,
)
from app.schemas import BatchWithdrawRequest, ProductPropUpdate
from app.services.dashboard_stock_analytics import get_dashboard_stock_analytics
from app.services.inventory import update_product_prop_fields
from app.services.withdrawals import list_withdrawals, withdraw_batch

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")


def test_withdraw_request_requires_merchant_and_positive_quantity():
    assert BatchWithdrawRequest.model_validate({"merchant_id": str(uuid4())}).quantity is None
    with pytest.raises(ValidationError):
        BatchWithdrawRequest.model_validate({"quantity": 2})
    with pytest.raises(ValidationError):
        BatchWithdrawRequest.model_validate({"merchant_id": str(uuid4()), "quantity": 0})
    assert ProductPropUpdate.model_validate({"quantity": 0, "description_en": "x"}).quantity == 0


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    t0 = datetime.now(timezone.utc) - timedelta(days=2)
    async with factory() as db:
        noon = Merchant(id=uuid4(), name="Noon", slug="noon", merchant_type="marketplace")
        jumia = Merchant(id=uuid4(), name="Jumia", slug="jumia", merchant_type="marketplace")
        closed = Merchant(id=uuid4(), name="Closed Shop", slug="closed", merchant_type="dealer", is_active=False)
        product = Product(id=uuid4(), name="Galaxy S26", status="in_stock")
        other = Product(id=uuid4(), name="Pixel 11", name_ar="بكسل 11", status="in_stock")
        db.add_all([noon, jumia, closed, product, other])
        await db.flush()
        white = ProductProp(id=uuid4(), product_id=product.id, price=Decimal("100"), quantity=10, color_name="White",
                            color_hex="#FFFFFF", currency="EGP", description_en="Pearl white edition", created_at=t0)
        black = ProductProp(id=uuid4(), product_id=product.id, price=Decimal("110"), quantity=5, color_name="Black",
                            color_hex="#000000", currency="USD", created_at=t0 + timedelta(hours=1))
        pixel = ProductProp(id=uuid4(), product_id=other.id, price=Decimal("50"), quantity=3, color_name="Grey",
                            color_hex="#808080", currency="EGP", created_at=t0)
        db.add_all([white, black, pixel])
        await db.flush()
        # Merchant SKUs live per variant: Noon sells the white variant as GS26.
        db.add(ProductPropsMerchantsSku(prop_id=white.id, product_id=product.id, merchant_id=noon.id, sku="GS26"))
        # 2 black units are already held by Jumia's balance: they are not withdrawable.
        db.add(ProductMerchantStock(product_id=product.id, product_prop_id=black.id, merchant_id=jumia.id,
                                    quantity=2, sale_price=Decimal("110")))
        await db.commit()
    yield {"factory": factory, "product": product, "other": other, "white": white, "black": black, "pixel": pixel,
           "noon": noon, "jumia": jumia, "closed": closed}
    await engine.dispose()


async def _state(world):
    async with world["factory"]() as db:
        white = await db.get(ProductProp, world["white"].id, populate_existing=True)
        black = await db.get(ProductProp, world["black"].id, populate_existing=True)
        moves = (await db.scalars(select(StockMovement).order_by(StockMovement.created_at))).all()
        records = (await db.scalars(select(MerchantStockMovement).order_by(MerchantStockMovement.created_at))).all()
        stocks = (await db.scalars(select(ProductMerchantStock))).all()
        return white.quantity + black.quantity, white.quantity, black.quantity, moves, records, stocks


@needs_db
async def test_withdrawing_a_whole_batch_deducts_it_and_writes_both_ledgers(world):
    async with world["factory"]() as db:
        result = await withdraw_batch(db, world["product"].id, world["white"].id, merchant_id=world["noon"].id)
        await db.commit()
    assert result["quantity"] == 10 and result["merchant_name"] == "Noon"
    assert (result["unit_price"], result["total"], result["currency"]) == ("100.00", "1000.00", "EGP")
    total, white, black, moves, records, stocks = await _state(world)
    assert (total, white, black) == (5, 0, 5)
    [move] = moves
    assert (move.movement_type, move.quantity_delta, move.quantity_before, move.quantity_after) == ("withdrawal", -10, 10, 0)
    assert move.merchant_id == world["noon"].id
    [record] = records
    assert record.stock_movement_id == move.id and record.quantity == 10 and record.product_name == "Galaxy S26"
    assert (record.batch_quantity_before, record.batch_quantity_after) == (10, 0)
    assert (record.product_quantity_before, record.product_quantity_after) == (15, 5)
    assert [(s.merchant_id, s.quantity) for s in stocks] == [(world["jumia"].id, 2)]  # balances untouched


@needs_db
async def test_partial_withdrawal_and_units_held_by_a_merchant_are_protected(world):
    async with world["factory"]() as db:
        result = await withdraw_batch(db, world["product"].id, world["black"].id, merchant_id=world["noon"].id, quantity=3)
        await db.commit()
    assert result["quantity"] == 3
    async with world["factory"]() as db:
        with pytest.raises(ValueError, match="Only 0 unit"):
            await withdraw_batch(db, world["product"].id, world["black"].id, merchant_id=world["noon"].id, quantity=1)
        await db.rollback()
    async with world["factory"]() as db:
        with pytest.raises(ValueError, match="no units available"):
            await withdraw_batch(db, world["product"].id, world["black"].id, merchant_id=world["noon"].id)
        await db.rollback()
    total, white, black, moves, records, _ = await _state(world)
    assert (total, white, black, len(moves), len(records)) == (12, 10, 2, 1, 1)


@needs_db
@pytest.mark.parametrize("case", ["too_many", "inactive", "foreign_batch", "unknown_product"])
async def test_rejected_withdrawals_change_nothing(world, case):
    kwargs = {"merchant_id": world["noon"].id, "quantity": 11}
    product_id, prop_id = world["product"].id, world["white"].id
    expected = ValueError
    if case == "inactive":
        kwargs = {"merchant_id": world["closed"].id}
    elif case == "foreign_batch":
        kwargs, prop_id, expected = {"merchant_id": world["noon"].id}, world["pixel"].id, LookupError
    elif case == "unknown_product":
        kwargs, product_id, expected = {"merchant_id": world["noon"].id}, uuid4(), LookupError
    async with world["factory"]() as db:
        with pytest.raises(expected):
            await withdraw_batch(db, product_id, prop_id, **kwargs)
        await db.rollback()
    total, white, black, moves, records, _ = await _state(world)
    assert (total, white, black, moves, records) == (15, 10, 5, [], [])


@needs_db
async def test_withdrawal_list_filters_and_totals_per_currency(world):
    async with world["factory"]() as db:
        await withdraw_batch(db, world["product"].id, world["white"].id, merchant_id=world["noon"].id, quantity=4)
        await withdraw_batch(db, world["product"].id, world["black"].id, merchant_id=world["jumia"].id, quantity=1)
        await withdraw_batch(db, world["other"].id, world["pixel"].id, merchant_id=world["noon"].id, note="urgent")
        await db.commit()
    async with world["factory"]() as db:
        everything = await list_withdrawals(db)
        noon_only = await list_withdrawals(db, merchant_id=world["noon"].id)
        searched = await list_withdrawals(db, search="pixel")
        in_arabic = await list_withdrawals(db, search="بكسل")
        paged = await list_withdrawals(db, limit=2)
    assert everything["total"] == 3 and [i["product_name"] for i in everything["items"]] == ["Pixel 11", "Galaxy S26", "Galaxy S26"]
    assert everything["totals"] == [{"currency": "EGP", "quantity": 7, "amount": "550.00"},
                                    {"currency": "USD", "quantity": 1, "amount": "110.00"}]
    assert noon_only["total"] == 2 and {i["merchant_name"] for i in noon_only["items"]} == {"Noon"}
    assert searched["total"] == 1 and searched["items"][0]["note"] == "urgent"
    assert in_arabic["items"] == searched["items"]
    assert paged["has_more"] is True and len(paged["items"]) == 2


@needs_db
async def test_withdrawals_count_as_sold_on_the_dashboard(world):
    async with world["factory"]() as db:
        await withdraw_batch(db, world["product"].id, world["white"].id, merchant_id=world["noon"].id, quantity=4)
        await db.commit()
    today = date.today()
    async with world["factory"]() as db:
        analytics = await get_dashboard_stock_analytics(db, start_date=today - timedelta(days=7), end_date=today + timedelta(days=1))
    assert analytics["totals"]["sold"] == 4


@needs_db
async def test_editing_batch_quantity_moves_the_product_total_and_respects_allocations(world):
    async with world["factory"]() as db:
        product = await db.get(Product, world["product"].id)
        await update_product_prop_fields(db, product, world["white"].id, quantity=12, description_en="  New text  ")
        await db.commit()
    total, white, black, *_ = await _state(world)
    assert (total, white, black) == (17, 12, 5)
    async with world["factory"]() as db:
        prop = await db.get(ProductProp, world["white"].id)
        assert prop.description_en == "New text"
        product = await db.get(Product, world["product"].id)
        with pytest.raises(ValueError, match="allocated to merchants"):
            await update_product_prop_fields(db, product, world["black"].id, quantity=1)
        await db.rollback()
    total, white, black, *_ = await _state(world)
    assert (total, white, black) == (17, 12, 5)


@needs_db
async def test_withdraw_endpoint_returns_the_refreshed_product_and_maps_errors(world):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.withdrawals import admin_list_withdrawals, withdraw_product_batch

    actor = SimpleNamespace(id=None, role="admin")
    async with world["factory"]() as db:
        body = await withdraw_product_batch(world["product"].id, world["white"].id,
                                            BatchWithdrawRequest(merchant_id=world["noon"].id, quantity=6), db=db, user=actor)
    white = next(p for p in body["product"]["product_props"] if p["id"] == str(world["white"].id))
    assert body["withdrawal"]["quantity"] == 6 and white["quantity"] == 4
    # quantity = units still in the warehouse; the 2 black units Jumia holds count in total_quantity only.
    assert (body["product"]["total_quantity"], body["product"]["quantity"]) == (9, 7)
    async with world["factory"]() as db:
        with pytest.raises(HTTPException) as too_many:
            await withdraw_product_batch(world["product"].id, world["white"].id,
                                         BatchWithdrawRequest(merchant_id=world["noon"].id, quantity=5), db=db, user=actor)
        with pytest.raises(HTTPException) as missing:
            await withdraw_product_batch(uuid4(), world["white"].id,
                                         BatchWithdrawRequest(merchant_id=world["noon"].id), db=db, user=actor)
    assert (too_many.value.status_code, missing.value.status_code) == (422, 404)
    async with world["factory"]() as db:
        listed = await admin_list_withdrawals(search=None, merchant_id=None, limit=25, offset=0, db=db, actor=actor)
    assert listed["total"] == 1
