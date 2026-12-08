"""Add Inventory: POST /api/v1/products/inventory creates a product, its variants, merchant SKUs and photos.

Runs the real FastAPI app over ASGI against PostgreSQL (``TEST_DATABASE_URL``); skipped otherwise.
"""
import io
import json
import os
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.db.base import Base
from app.models.entities import (
    Merchant, Product, ProductBarcode, ProductImage, ProductMerchantStock, ProductProp, ProductPropsMerchantsSku, StockMovement,
)
from app.schemas import InventoryProductIn

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")


def _variant(merchant_id, sku, **overrides):
    data = {"price": "1500.00", "quantity": 4, "color_name": "أسود", "color_hex": "#000000",
            "description": "128 GB", "merchant_skus": [{"merchant_id": str(merchant_id), "sku": sku}]}
    return {**data, **overrides}


def _payload(*variants, **overrides):
    return {"name": "Galaxy S26", "brand": "Samsung", "description": "Flagship phone", "variants": list(variants), **overrides}


def _jpeg(color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_schema_requires_every_field_and_a_merchant_sku():
    merchant = uuid4()
    assert InventoryProductIn.model_validate(_payload(_variant(merchant, "A-1"))).variants[0].price == Decimal("1500.00")
    for broken in (
        _payload(_variant(merchant, "A-1"), brand=""),
        _payload(_variant(merchant, "A-1", description="")),
        _payload(_variant(merchant, "A-1", merchant_skus=[])),
        _payload(_variant(merchant, "A-1", color_hex="black")),
        _payload(),                                                         # at least one variant
        _payload(_variant(merchant, "A-1"), _variant(merchant, "a-1")),      # SKUs unique (case-insensitive)
        {**_payload(_variant(merchant, "A-1")), "price": "1"},              # unknown fields are rejected
    ):
        with pytest.raises(ValidationError):
            InventoryProductIn.model_validate(broken)


@pytest_asyncio.fixture
async def world(tmp_path, monkeypatch):
    from app.api.dependencies import get_current_user
    from app.db.session import get_db
    from app.main import app

    monkeypatch.setattr(settings, "data_dir", tmp_path)
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with factory() as db:
        noon = Merchant(id=uuid4(), name="Noon", slug="noon", merchant_type="marketplace")
        amazon = Merchant(id=uuid4(), name="Amazon Egypt", slug="amazon-egypt", merchant_type="marketplace")
        closed = Merchant(id=uuid4(), name="Closed", slug="closed", merchant_type="dealer", is_active=False)
        db.add_all([noon, amazon, closed])
        await db.commit()
    user = SimpleNamespace(id=None, role="admin")

    async def override_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: user
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    yield SimpleNamespace(client=client, factory=factory, user=user, noon=noon, amazon=amazon, closed=closed, media=tmp_path / "media")
    await client.aclose()
    app.dependency_overrides.clear()
    await engine.dispose()


async def _post(world, payload, *, variant_photos=None, product_photo=None):
    photos = variant_photos if variant_photos is not None else [_jpeg() for _ in payload["variants"]]
    files = [("product_photo", ("product.jpg", product_photo or _jpeg((10, 10, 200)), "image/jpeg"))]
    files += [("variant_photos", (f"v{i}.jpg", data, "image/jpeg")) for i, data in enumerate(photos)]
    return await world.client.post("/api/v1/products/inventory", data={"payload": json.dumps(payload)}, files=files)


async def _counts(world):
    async with world.factory() as db:
        return tuple([
            await db.scalar(select(func.count()).select_from(model))
            for model in (Product, ProductProp, ProductPropsMerchantsSku, ProductImage)
        ])


def _media_files(world):
    return sorted(path.name for path in (world.media / "products").rglob("*.jpg")) if (world.media / "products").exists() else []


@needs_db
async def test_creates_product_variants_skus_and_photos_in_one_request(world):
    payload = _payload(
        _variant(world.noon.id, "NOON-S26-BLK", merchant_skus=[
            {"merchant_id": str(world.noon.id), "sku": "NOON-S26-BLK"},
            {"merchant_id": str(world.amazon.id), "sku": "AMZ-S26-BLK"},
        ]),
        _variant(world.amazon.id, "AMZ-S26-WHT", color_name="أبيض", color_hex="#FFFFFF", price="1600", quantity=6,
                 description="256 GB"),
    )
    response = await _post(world, payload)
    assert response.status_code == 201, response.text
    product = response.json()["product"]
    assert (product["name"], product["brand"], product["total_quantity"], product["allocated_quantity"]) == ("Galaxy S26", "Samsung", 10, 0)
    assert product["original_image"] and product["barcode"]
    black, white = product["product_props"]
    assert (black["color_name"], black["price"], black["quantity"], black["description"]) == ("أسود", "1500.00", 4, "128 GB")
    assert [(row["sku"], row["merchant_name"]) for row in black["merchant_skus"]] == [("NOON-S26-BLK", "Noon"), ("AMZ-S26-BLK", "Amazon Egypt")]
    assert white["merchant_skus"][0]["sku"] == "AMZ-S26-WHT" and white["photo_url"] and black["photo_url"]
    assert await _counts(world) == (1, 2, 3, 1)
    async with world.factory() as db:
        assert await db.scalar(select(func.count()).select_from(ProductMerchantStock)) == 0  # quantities stay unassigned
        assert await db.scalar(select(func.count()).select_from(ProductBarcode)) == 1
    assert len(_media_files(world)) == 3  # product photo + one per variant


@needs_db
async def test_sku_already_used_rolls_everything_back(world):
    assert (await _post(world, _payload(_variant(world.noon.id, "DUP-1")))).status_code == 201
    before, files_before = await _counts(world), _media_files(world)
    response = await _post(world, _payload(_variant(world.amazon.id, "dup-1"), name="Galaxy S26 Ultra"))  # SKU clash, case-insensitive
    detail = response.json()["detail"]
    assert response.status_code == 422 and "already assigned" in detail["message"]
    # The dashboard shows the message under the SKU input of the variant holding it.
    assert (detail["code"], detail["field"], detail["reason"], detail["values"]) == ("invalid_field", "skus", "sku_taken", ["DUP-1"])
    assert await _counts(world) == before and _media_files(world) == files_before


@needs_db
async def test_field_errors_name_the_input_they_are_about(world):
    created = (await _post(world, _payload(_variant(world.noon.id, "HOLD-1", quantity=5)))).json()["product"]
    prop_id = created["product_props"][0]["id"]
    async with world.factory() as db:  # merchants hold 3 units: the quantity cannot go below that
        db.add(ProductMerchantStock(product_id=UUID(created["id"]), product_prop_id=UUID(prop_id), merchant_id=world.noon.id, quantity=3, sale_price=Decimal("1500.00")))
        await db.commit()
    below = await world.client.patch(f"/api/v1/products/{created['id']}/props/{prop_id}", json={"quantity": 2})
    assert below.status_code == 422
    assert (below.json()["detail"]["field"], below.json()["detail"]["reason"]) == ("quantity", "quantity_below_allocated")

    closed = await _post(world, _payload(_variant(world.closed.id, "CLOSED-1"), name="Other phone"))
    assert closed.status_code == 422
    assert (closed.json()["detail"]["field"], closed.json()["detail"]["reason"], closed.json()["detail"]["values"]) == ("merchant", "merchant_inactive", ["CLOSED-1"])

    files = [("product_photo", ("product.jpg", _jpeg(), "image/jpeg")), ("variant_photos", ("anim.gif", b"GIF89a", "image/gif"))]
    payload = json.dumps(_payload(_variant(world.amazon.id, "GIF-1"), name="Third phone"))
    photo = await world.client.post("/api/v1/products/inventory", data={"payload": payload}, files=files)
    assert photo.status_code == 422
    assert (photo.json()["detail"]["field"], photo.json()["detail"]["reason"], photo.json()["detail"]["values"]) == ("photo", "photo_type", ["anim.gif"])


@needs_db
@pytest.mark.parametrize("case", ["inactive_merchant", "missing_photo", "not_an_image", "bad_payload"])
async def test_invalid_requests_change_nothing(world, case):
    payload = _payload(_variant(world.noon.id, "OK-1"), _variant(world.amazon.id, "OK-2"))
    kwargs = {}
    if case == "inactive_merchant":
        payload["variants"][1]["merchant_skus"][0]["merchant_id"] = str(world.closed.id)
    elif case == "missing_photo":
        kwargs["variant_photos"] = [_jpeg()]
    elif case == "not_an_image":
        kwargs["variant_photos"] = [_jpeg(), b"definitely not a jpeg"]
    else:
        payload["variants"][0].pop("description")
    response = await _post(world, payload, **kwargs)
    assert response.status_code in {400, 422}, response.text
    assert await _counts(world) == (0, 0, 0, 0) and _media_files(world) == []


@needs_db
async def test_only_admin_and_dev_can_add_inventory(world):
    world.user.role = "moderator"
    response = await _post(world, _payload(_variant(world.noon.id, "MOD-1")))
    assert response.status_code == 403
    assert await _counts(world) == (0, 0, 0, 0)


@needs_db
async def test_created_product_is_found_by_sku_and_stock_filter(world):
    from app.api.admin import admin_list_products

    assert (await _post(world, _payload(_variant(world.noon.id, "FIND-ME-77", quantity=0)))).status_code == 201
    async with world.factory() as db:
        found = await admin_list_products(search="FIND-ME", stock_status=None, limit=25, offset=0, db=db, actor=world.user)
        sold_out = await admin_list_products(search=None, stock_status="sold_out", limit=25, offset=0, db=db, actor=world.user)
        in_stock = await admin_list_products(search=None, stock_status="in_stock", limit=25, offset=0, db=db, actor=world.user)
    assert [item["name"] for item in found["items"]] == ["Galaxy S26"]
    assert len(sold_out["items"]) == 1 and in_stock["items"] == []


# "A product cannot be added twice": one product per name + brand -------------------------------------------

def test_identity_text_ignores_case_spacing_and_arabic_letter_forms():
    from app.services.product_identity import identity_text

    assert identity_text("  Galaxy   S26 ") == identity_text("galaxy s26") == "galaxy s26"
    assert identity_text("سماعة أبل") == identity_text("سماعه ابل")
    assert identity_text("مُوبَايل إل جى") == identity_text("موبايل ال جي")
    assert identity_text(None) == ""


@needs_db
async def test_sql_and_python_identity_forms_agree(world):
    from sqlalchemy import literal

    from app.services.product_identity import identity_sql, identity_text

    samples = ["  Galaxy   S26 ", "سماعة أبل", "مُوبَايل إل جى", "Ŀaptop\tPro", "ـــتابلت"]
    async with world.factory() as db:
        for sample in samples:
            assert await db.scalar(select(identity_sql(literal(sample)))) == identity_text(sample)


@needs_db
async def test_same_product_cannot_be_added_twice(world):
    first = await _post(world, _payload(_variant(world.noon.id, "TWICE-1")))
    assert first.status_code == 201
    existing_id = first.json()["product"]["id"]
    for name, brand in (("  galaxy   s26 ", "SAMSUNG"), ("Galaxy S26", "samsung ")):
        again = await _post(world, _payload(_variant(world.amazon.id, f"TWICE-{uuid4().hex[:6]}"), name=name, brand=brand))
        assert again.status_code == 409, again.text
        detail = again.json()["detail"]
        assert detail["code"] == "duplicate_product" and detail["product_id"] == existing_id
    assert await _counts(world) == (1, 1, 1, 1)

    arabic = await _post(world, _payload(_variant(world.noon.id, "AR-1"), name="سماعة أبل", brand="أبل"))
    assert arabic.status_code == 201
    assert (await _post(world, _payload(_variant(world.noon.id, "AR-2"), name="سماعه ابل", brand="ابل"))).status_code == 409


@needs_db
async def test_same_name_with_another_brand_is_another_product(world):
    assert (await _post(world, _payload(_variant(world.noon.id, "BRAND-1")))).status_code == 201
    assert (await _post(world, _payload(_variant(world.noon.id, "BRAND-2"), brand="Samsung Renewed"))).status_code == 201


@needs_db
async def test_two_simultaneous_submits_create_one_product(world):
    import asyncio

    responses = await asyncio.gather(
        _post(world, _payload(_variant(world.noon.id, "RACE-A"))),
        _post(world, _payload(_variant(world.amazon.id, "RACE-B"))),
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    assert (await _counts(world))[0] == 1


@needs_db
async def test_identity_lookup_and_rename_collision(world):
    created = (await _post(world, _payload(_variant(world.noon.id, "LOOK-1")))).json()["product"]
    other = (await _post(world, _payload(_variant(world.noon.id, "LOOK-2"), name="Galaxy S25"))).json()["product"]

    found = await world.client.get("/api/v1/products/identity", params={"name": "galaxy s26", "brand": "samsung"})
    assert found.status_code == 200 and found.json()["product"]["id"] == created["id"]
    missing = await world.client.get("/api/v1/products/identity", params={"name": "galaxy s26", "brand": "samsung", "exclude_id": created["id"]})
    assert missing.json()["product"] is None

    rename = await world.client.patch(f"/api/v1/products/{other['id']}", json={"name": "GALAXY S26"})
    assert rename.status_code == 409 and rename.json()["detail"]["product_id"] == created["id"]
    keep_own_name = await world.client.patch(f"/api/v1/products/{created['id']}", json={"name": "Galaxy  S26", "description": "Same product"})
    assert keep_own_name.status_code == 200, keep_own_name.text


@needs_db
async def test_dashboard_counts_products_not_units(world):
    """Regression: products were cross-joined with variants, multiplying every total and never counting sold-out products."""
    from app.api.admin import dashboard_metrics

    assert (await _post(world, _payload(_variant(world.noon.id, "DASH-1", quantity=4), _variant(world.noon.id, "DASH-2", quantity=6)))).status_code == 201
    assert (await _post(world, _payload(_variant(world.noon.id, "DASH-3", quantity=0), name="Galaxy S25"))).status_code == 201
    async with world.factory() as db:
        products = (await dashboard_metrics(db=db, actor=SimpleNamespace(role="moderator")))["products"]
    assert products == {"total": 2, "new_last_30_days": 2, "in_stock": 1, "sold_out": 1}


# Received from merchants: one row per variant × merchant, read live from the catalogue --------------------------

@needs_db
async def test_opening_stock_is_the_first_stock_in_and_edits_are_logged(world):
    payload = _payload(
        _variant(world.amazon.id, "RCV-A", quantity=40, price="2232", merchant_skus=[
            {"merchant_id": str(world.amazon.id), "sku": "RCV-AMZ-1"}, {"merchant_id": str(world.noon.id), "sku": "RCV-NOON-1"},
        ]),
        _variant(world.noon.id, "RCV-B", quantity=20, price="441", color_name="أبيض", color_hex="#FFFFFF", merchant_skus=[
            {"merchant_id": str(world.noon.id), "sku": "RCV-NOON-2"},
        ]),
    )
    created = (await _post(world, payload)).json()
    product_id, first_variant = created["product"]["id"], created["product"]["product_props"][0]["id"]

    listing = (await world.client.get("/api/v1/admin/receipts")).json()
    rows = {row["sku"]: row for row in listing["items"]}
    # one opening stock-in per variant, from its first merchant
    assert {sku: (row["receipt_type"], row["merchant_name"], row["quantity"], row["unit_price"]) for sku, row in rows.items()} == {
        "RCV-AMZ-1": ("initial", "Amazon Egypt", 40, "2232.00"), "RCV-NOON-2": ("initial", "Noon", 20, "441.00"),
    }
    assert listing["totals"] == [{"currency": "EGP", "receipts": 2, "quantity": 60, "amount": "98100.00", "remaining": 60}]

    # A quantity edit on Add inventory is logged as a signed correction; product/colour edits show on every row.
    edited = await world.client.patch(f"/api/v1/products/{product_id}/props/{first_variant}", json={"quantity": 35, "color_name": "رمادي"})
    assert edited.status_code == 200, edited.text
    items = (await world.client.get("/api/v1/admin/receipts")).json()["items"]
    assert (items[0]["receipt_type"], items[0]["quantity"], items[0]["variant_quantity_before"], items[0]["variant_quantity_after"]) == ("adjustment", -5, 40, 35)
    assert [row["color_name"] for row in items if row["product_prop_id"] == first_variant] == ["رمادي", "رمادي"]
    unchanged = await world.client.patch(f"/api/v1/products/{product_id}/props/{first_variant}", json={"description": "256 GB"})
    assert unchanged.status_code == 200 and (await world.client.get("/api/v1/admin/receipts")).json()["total"] == 3

    # A variant added later while editing the product (Add variant tab) gets its own opening stock-in too.
    added = await world.client.post(f"/api/v1/products/{product_id}/props", json={
        "price": "999.00", "quantity": 6, "color_name": "أزرق", "color_hex": "#0000FF", "currency": "EGP", "description": "512 GB",
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": "RCV-NOON-3"}, {"merchant_id": str(world.amazon.id), "sku": "RCV-AMZ-3"}],
    })
    assert added.status_code == 201, added.text
    newest = (await world.client.get("/api/v1/admin/receipts")).json()["items"][0]
    assert (newest["receipt_type"], newest["product_prop_id"], newest["merchant_name"], newest["sku"], newest["quantity"], newest["unit_price"]) == (
        "initial", added.json()["product_prop"]["id"], "Noon", "RCV-NOON-3", 6, "999.00")
    # A variant created with no stock has nothing to receive yet: no row until stock is added.
    empty = await world.client.post(f"/api/v1/products/{product_id}/props", json={
        "price": "10.00", "quantity": 0, "color_name": "أحمر", "color_hex": "#FF0000", "currency": "EGP", "description": "Demo",
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": "RCV-NOON-4"}],
    })
    assert empty.status_code == 201 and (await world.client.get("/api/v1/admin/receipts")).json()["total"] == 4


@needs_db
async def test_stock_in_adds_to_the_variant_from_one_of_its_merchants(world):
    created = (await _post(world, _payload(_variant(world.amazon.id, "IN-AMZ", quantity=40, price="2232", merchant_skus=[
        {"merchant_id": str(world.amazon.id), "sku": "IN-AMZ"}, {"merchant_id": str(world.noon.id), "sku": "IN-NOON"},
    ])))).json()
    product_id, variant = created["product"]["id"], created["product"]["product_props"][0]["id"]
    url = f"/api/v1/products/{product_id}/props/{variant}/stock-in"

    # price defaults to the variant price
    response = await world.client.post(url, json={"merchant_id": str(world.noon.id), "quantity": 10})
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["receipt"]["receipt_type"], body["receipt"]["sku"], body["receipt"]["unit_price"]) == ("stock_in", "IN-NOON", "2232.00")
    assert body["product"]["product_props"][0]["quantity"] == 50
    # a different price is kept on the receipt only: the variant keeps its price and colour
    response = await world.client.post(url, json={"merchant_id": str(world.amazon.id), "quantity": 5, "unit_price": "2100.50"})
    assert response.status_code == 201, response.text
    prop = response.json()["product"]["product_props"][0]
    assert (prop["quantity"], prop["price"], prop["color_hex"]) == (55, "2232.00", "#000000")

    listing = (await world.client.get("/api/v1/admin/receipts")).json()
    assert [(row["receipt_type"], row["merchant_name"], row["quantity"], row["total"]) for row in listing["items"]] == [
        ("stock_in", "Amazon Egypt", 5, "10502.50"), ("stock_in", "Noon", 10, "22320.00"), ("initial", "Amazon Egypt", 40, "89280.00"),
    ]
    assert listing["totals"][0]["quantity"] == 55
    noon = (await world.client.get("/api/v1/admin/receipts", params={"merchant_id": str(world.noon.id)})).json()
    assert noon["total"] == 1 and noon["items"][0]["variant_quantity_before"] == 40
    assert (await world.client.get("/api/v1/admin/receipts", params={"search": "in-noon"})).json()["total"] == 1
    async with world.factory() as db:  # the dashboard's stock ledger counts it as received stock
        deltas = (await db.scalars(select(StockMovement.quantity_delta).where(StockMovement.movement_type == "restock"))).all()
        assert sorted(deltas) == [5, 10]

    # only the variant's own active merchants; positive whole quantities; nothing changes on refusal
    for bad in ({"merchant_id": str(world.closed.id), "quantity": 1}, {"merchant_id": str(uuid4()), "quantity": 1},
                {"merchant_id": str(world.noon.id), "quantity": 0}, {"merchant_id": str(world.noon.id), "quantity": 1, "unit_price": "-1"}):
        assert (await world.client.post(url, json=bad)).status_code == 422, bad
    assert (await world.client.post(f"/api/v1/products/{product_id}/props/{uuid4()}/stock-in",
                                    json={"merchant_id": str(world.noon.id), "quantity": 1})).status_code == 404
    assert (await world.client.get("/api/v1/admin/receipts")).json()["total"] == 3

    world.user.role = "moderator"  # moderators read the ledger but cannot add stock
    assert (await world.client.post(url, json={"merchant_id": str(world.noon.id), "quantity": 1})).status_code == 403
    assert (await world.client.get("/api/v1/admin/receipts")).status_code == 200


@needs_db
async def test_received_from_merchants_is_staff_only(world):
    world.user.role = "normal"
    assert (await world.client.get("/api/v1/admin/receipts")).status_code == 403


@needs_db
async def test_dashboard_summary_follows_the_dashboard_filter(world):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    today = datetime.now(ZoneInfo("Africa/Cairo")).date()
    month_ago = today - timedelta(days=30)
    await _post(world, _payload(
        _variant(world.amazon.id, "SUM-A", quantity=4, price="100", merchant_skus=[{"merchant_id": str(world.amazon.id), "sku": "SUM-A"}]),
        _variant(world.noon.id, "SUM-B", quantity=2, price="50", color_name="أبيض", color_hex="#FFFFFF",
                 merchant_skus=[{"merchant_id": str(world.noon.id), "sku": "SUM-B"}]),
    ))
    url = "/api/v1/admin/dashboard/summary"
    summary = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat()})).json()
    assert summary["products"] == {"total": 1, "new_in_period": 1, "in_stock": 1, "sold_out": 0}
    assert summary["inventory_value_by_currency"] == [{"currency": "EGP", "amount": "500.00"}]
    assert summary["received_value_by_currency"] == [{"currency": "EGP", "amount": "500.00"}]
    assert {"total", "new_in_period", "admins"} <= set(summary["users"])

    # Before the product existed: nothing was there and nothing was received.
    before = (await world.client.get(url, params={"start_date": (month_ago - timedelta(days=60)).isoformat(), "end_date": month_ago.isoformat()})).json()
    assert before["products"]["total"] == 0 and before["received_value_by_currency"] == [] and before["inventory_value_by_currency"] == []
    # Merchant and product filters apply to every card.
    noon = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat(), "merchant_id": str(world.noon.id)})).json()
    assert noon["products"]["total"] == 1 and noon["received_value_by_currency"] == [{"currency": "EGP", "amount": "100.00"}]
    closed = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat(), "merchant_id": str(world.closed.id)})).json()
    assert closed["products"]["total"] == 0 and closed["received_value_by_currency"] == []
    other = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat(), "product_id": str(uuid4())})).json()
    assert other["products"]["total"] == 0

    assert (await world.client.get(url, params={"start_date": today.isoformat(), "end_date": month_ago.isoformat()})).status_code == 422
    world.user.role = "moderator"  # moderators see the catalogue cards, never account counts
    assert "users" not in (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat()})).json()


@needs_db
async def test_product_status_is_chosen_in_edit_product(world):
    created = (await _post(world, _payload(_variant(world.amazon.id, "ST-1", quantity=3)))).json()["product"]
    assert created["status"] == "in_stock"  # a new product with units starts In stock
    url = f"/api/v1/products/{created['id']}"
    for status in ("draft", "out_of_stock", "in_stock"):
        response = await world.client.patch(url, json={"status": status})
        assert response.status_code == 200, response.text
        assert response.json()["product"]["status"] == status
    for bad in ("active", "sold", ""):
        assert (await world.client.patch(url, json={"status": bad})).status_code == 422
