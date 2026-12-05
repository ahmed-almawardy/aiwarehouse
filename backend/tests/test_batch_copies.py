"""Restock: new batches copied from existing ones (new quantity + price, everything else kept).

Needs a real PostgreSQL (``TEST_DATABASE_URL=postgresql+asyncpg://...``); skipped otherwise.
"""
import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.batch_copies import copy_product_batches
from app.db.base import Base
from app.models.entities import Product, ProductProp
from app.schemas.auth import BatchCopyRequest

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")
ADMIN = SimpleNamespace(id=None, role="admin")


def test_request_validation():
    ok = BatchCopyRequest.model_validate({"items": [{"source_product_prop_id": str(uuid4()), "quantity": 3, "price": "12.50"}]})
    assert ok.items[0].price == Decimal("12.50")
    for bad in ({"items": []}, {"items": [{"source_product_prop_id": str(uuid4()), "quantity": 0, "price": "1"}]},
                {"items": [{"source_product_prop_id": str(uuid4()), "quantity": 1, "price": "-1"}]}):
        with pytest.raises(ValidationError):
            BatchCopyRequest.model_validate(bad)


@pytest_asyncio.fixture
async def world(tmp_path, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "data_dir", tmp_path)   # media_dir = data_dir / "media"
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    photo = tmp_path / "media" / "products" / "source.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"\xff\xd8 jpeg bytes")
    async with factory() as db:
        product = Product(id=uuid4(), name="Galaxy S26", price=Decimal("100"), quantity=12, status="active")
        other = Product(id=uuid4(), name="Pixel", price=Decimal("5"), quantity=1, status="active")
        db.add_all([product, other])
        await db.flush()
        white = ProductProp(id=uuid4(), product_id=product.id, price=Decimal("100"), quantity=10, color_name="Pearl White",
                            color_hex="#F5F5F0", currency="USD", description="512 GB, dual SIM", photo_path=str(photo))
        black = ProductProp(id=uuid4(), product_id=product.id, price=Decimal("90"), quantity=2, color_name="Black",
                            color_hex="#111111", currency="EGP")
        foreign = ProductProp(id=uuid4(), product_id=other.id, price=Decimal("5"), quantity=1, color_name="Grey", color_hex="#888888")
        db.add_all([white, black, foreign])
        await db.commit()
    yield SimpleNamespace(factory=factory, product=product, white=white, black=black, foreign=foreign, media=tmp_path / "media")
    await engine.dispose()


def _items(*rows):
    return BatchCopyRequest.model_validate({"items": [{"source_product_prop_id": str(s), "quantity": q, "price": p} for s, q, p in rows]})


@needs_db
async def test_restock_copies_everything_but_quantity_and_price(world):
    async with world.factory() as db:
        result = await copy_product_batches(world.product.id, _items((world.white.id, 5, "120.00"), (world.black.id, 3, "85.50")), db=db, user=ADMIN)
    assert len(result["created_batch_ids"]) == 2
    async with world.factory() as db:
        product = await db.get(Product, world.product.id)
        props = {str(p.id): p for p in (await db.scalars(select(ProductProp).where(ProductProp.product_id == world.product.id))).all()}
    new_white, new_black = (props[i] for i in result["created_batch_ids"])
    assert (new_white.quantity, new_white.price, new_white.color_name, new_white.color_hex, new_white.currency, new_white.description) == \
        (5, Decimal("120.00"), "Pearl White", "#F5F5F0", "USD", "512 GB, dual SIM")
    assert (new_black.quantity, new_black.price, new_black.color_name, new_black.currency, new_black.photo_path) == (3, Decimal("85.50"), "Black", "EGP", None)
    assert Path(new_white.photo_path).read_bytes() == b"\xff\xd8 jpeg bytes" and new_white.photo_path != world.white.photo_path
    assert props[str(world.white.id)].quantity == 10 and props[str(world.white.id)].price == Decimal("100")   # sources untouched
    assert product.quantity == 12 + 5 + 3
    assert len(result["product"]["product_props"]) == 4


@needs_db
async def test_restock_is_all_or_nothing(world):
    async with world.factory() as db:
        with pytest.raises(HTTPException) as exc:
            await copy_product_batches(world.product.id, _items((world.white.id, 5, "120"), (world.foreign.id, 1, "1")), db=db, user=ADMIN)
    assert exc.value.status_code == 404
    async with world.factory() as db:
        count = len((await db.scalars(select(ProductProp).where(ProductProp.product_id == world.product.id))).all())
        product = await db.get(Product, world.product.id)
    assert (count, product.quantity) == (2, 12)
    copies = [p for p in (world.media / "products").rglob("batch-*.jpg")]
    assert copies == []   # the photo copied for row 1 was removed again
    async with world.factory() as db:
        with pytest.raises(HTTPException) as missing:
            await copy_product_batches(uuid4(), _items((world.white.id, 1, "1")), db=db, user=ADMIN)
    assert missing.value.status_code == 404
