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
    Merchant, Product, ProductBarcode, ProductImage, ProductMedia, ProductMerchantStock, ProductProp, ProductPropsMerchantsSku, StockMovement,
    User,
)
from app.schemas import InventoryProductIn

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")


def _variant(merchant_id, sku, **overrides):
    english = overrides.pop("description", "128 GB")  # description=... sets the English one
    data = {"price": "1500.00", "quantity": 4, "color_name": "أسود", "color_hex": "#000000",
            "description_ar": f"{english} عربي" if english else "", "description_en": english,
            "merchant_skus": [{"merchant_id": str(merchant_id), "sku": sku}], "photo_count": 1}
    return {**data, **overrides}


def _payload(*variants, **overrides):
    return {"name": "Galaxy S26", "name_ar": "جالاكسي S26", "brand": "Samsung", "category": "Phones", "description_ar": "موبايل فلاجشيب",
            "description_en": "Flagship phone", "variants": list(variants), "photo_count": 1, **overrides}


def _jpeg(color=(200, 30, 30)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buffer, format="JPEG")
    return buffer.getvalue()


def test_schema_requires_every_field_and_a_merchant_sku():
    merchant = uuid4()
    assert InventoryProductIn.model_validate(_payload(_variant(merchant, "A-1"))).variants[0].price == Decimal("1500.00")
    assert InventoryProductIn.model_validate(_payload(_variant(merchant, "A-1"), brand=" ")).brand is None  # brand is optional
    for broken in (
        _payload(_variant(merchant, "A-1"), name_ar=" "),
        _payload(_variant(merchant, "A-1"), description_en=""),
        _payload(_variant(merchant, "A-1", description_ar=" ")),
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
    """``variant_photos`` is the flat list of every variant's photos, in order (one each unless a variant says more)."""
    photos = variant_photos if variant_photos is not None else [
        _jpeg() for variant in payload["variants"] for _ in range(variant.get("photo_count", 1))]
    files = [("product_photos", ("product.jpg", product_photo or _jpeg((10, 10, 200)), "image/jpeg"))]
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
    # The product's photo is the first variant's first photo (the same file); it has none of its own.
    assert product["cover_url"] == black["photos"][0]["url"] == product["original_image"]["url"] == product["image"]
    assert (black["color_name"], black["price"], black["quantity"], black["description_ar"], black["description_en"]) == (
        "أسود", "1500.00", 4, "128 GB عربي", "128 GB")
    assert (product["name_ar"], product["description_ar"], product["description_en"]) == ("جالاكسي S26", "موبايل فلاجشيب", "Flagship phone")
    assert [(row["sku"], row["merchant_name"]) for row in black["merchant_skus"]] == [("NOON-S26-BLK", "Noon"), ("AMZ-S26-BLK", "Amazon Egypt")]
    assert white["merchant_skus"][0]["sku"] == "AMZ-S26-WHT" and white["photo_url"] and black["photo_url"]
    assert await _counts(world) == (1, 2, 3, 1)
    async with world.factory() as db:
        assert await db.scalar(select(func.count()).select_from(ProductMerchantStock)) == 0  # quantities stay unassigned
        # the product's barcode plus one barcode for each of its two variants
        assert await db.scalar(select(func.count()).select_from(ProductBarcode)) == 3
        assert await db.scalar(select(func.count()).select_from(ProductMedia).where(ProductMedia.kind == "photo")) == 2
    assert black["barcode"] and white["barcode"] and black["barcode"] != white["barcode"]
    assert len(_media_files(world)) == 2  # one per variant: product photos sent are not stored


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

    files = [("product_photos", ("product.jpg", _jpeg(), "image/jpeg")), ("variant_photos", ("anim.gif", b"GIF89a", "image/gif"))]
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
        payload["variants"][0].pop("description_en")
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
    keep_own_name = await world.client.patch(f"/api/v1/products/{created['id']}", json={"name": "Galaxy  S26", "description_en": "Same product"})
    assert keep_own_name.status_code == 200, keep_own_name.text


@needs_db
async def test_dashboard_counts_variants_not_units(world):
    """The dashboard counts variants (not products, not units); a product with two colours counts twice."""
    from app.api.admin import dashboard_metrics

    assert (await _post(world, _payload(_variant(world.noon.id, "DASH-1", quantity=4), _variant(world.noon.id, "DASH-2", quantity=6)))).status_code == 201
    assert (await _post(world, _payload(_variant(world.noon.id, "DASH-3", quantity=0), name="Galaxy S25"))).status_code == 201
    async with world.factory() as db:
        variants = (await dashboard_metrics(db=db, actor=SimpleNamespace(role="moderator")))["variants"]
    assert variants == {"total": 3, "new_last_30_days": 3, "in_stock": 2, "sold_out": 1}


@needs_db
async def test_dashboard_sold_out_variants_are_counted_per_variant(world):
    """One product, three colours: two in stock, one sold out. The old per-product count said "1 in stock, 0 sold out"."""
    from app.api.admin import dashboard_metrics

    assert (await _post(world, _payload(
        _variant(world.noon.id, "VAR-1", quantity=4),
        _variant(world.noon.id, "VAR-2", quantity=0, color_name="أبيض", color_hex="#FFFFFF"),
        _variant(world.noon.id, "VAR-3", quantity=9, color_name="أحمر", color_hex="#FF0000"),
    ))).status_code == 201
    async with world.factory() as db:
        variants = (await dashboard_metrics(db=db, actor=SimpleNamespace(role="moderator")))["variants"]
    assert variants == {"total": 3, "new_last_30_days": 3, "in_stock": 2, "sold_out": 1}


# Stock Out: everything by created_at, oldest first (the Stock In page keeps newest first) ------------------------

@needs_db
async def test_stock_out_lists_can_be_ordered_oldest_first(world):
    from app.api.admin import admin_list_products

    assert (await _post(world, _payload(_variant(world.noon.id, "ORD-1")))).status_code == 201
    assert (await _post(world, _payload(_variant(world.noon.id, "ORD-2"), name="Galaxy S25"))).status_code == 201
    async with world.factory() as db:
        default = await admin_list_products(search=None, stock_status=None, limit=25, offset=0, db=db, actor=world.user)
        newest = await admin_list_products(search=None, stock_status=None, order="desc", limit=25, offset=0, db=db, actor=world.user)
        oldest = await admin_list_products(search=None, stock_status=None, order="asc", limit=25, offset=0, db=db, actor=world.user)
    assert [item["name"] for item in default["items"]] == [item["name"] for item in newest["items"]] == ["Galaxy S25", "Galaxy S26"]
    assert [item["name"] for item in oldest["items"]] == ["Galaxy S26", "Galaxy S25"]

    skus = lambda listing: [row["sku"] for row in listing["items"]]
    assert skus((await world.client.get("/api/v1/admin/receipts", params={"open_only": True})).json()) == ["ORD-2", "ORD-1"]
    assert skus((await world.client.get("/api/v1/admin/receipts", params={"open_only": True, "order": "asc"})).json()) == ["ORD-1", "ORD-2"]
    assert (await world.client.get("/api/v1/admin/receipts", params={"order": "sideways"})).status_code == 422


@needs_db
async def test_stock_search_finds_a_stock_row_and_its_product(world):
    """Stock In / Out search: a stock row is found by its SKU, and its product is loaded by id for the row's action."""
    from app.api.admin import admin_list_products

    first = (await _post(world, _payload(_variant(world.noon.id, "HIT-ONE-1")))).json()["product"]
    assert (await _post(world, _payload(_variant(world.noon.id, "HIT-TWO-2"), name="Galaxy S25"))).status_code == 201
    listing = (await world.client.get("/api/v1/admin/receipts", params={"search": "HIT-TWO", "open_only": True})).json()
    assert [row["sku"] for row in listing["items"]] == ["HIT-TWO-2"] and listing["items"][0]["product_id"] != first["id"]

    async with world.factory() as db:
        both = await admin_list_products(search=None, stock_status=None, limit=25, offset=0, db=db, actor=world.user)
        only = await admin_list_products(
            search=None, stock_status=None, product_ids=[UUID(listing["items"][0]["product_id"])], limit=25, offset=0, db=db, actor=world.user,
        )
    assert len(both["items"]) == 2
    assert [item["id"] for item in only["items"]] == [listing["items"][0]["product_id"]]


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
    unchanged = await world.client.patch(f"/api/v1/products/{product_id}/props/{first_variant}", json={"description_en": "256 GB"})
    assert unchanged.status_code == 200 and (await world.client.get("/api/v1/admin/receipts")).json()["total"] == 3

    # A variant added later while editing the product (Add variant tab) gets its own opening stock-in too.
    added = await world.client.post(f"/api/v1/products/{product_id}/props", json={
        "price": "999.00", "quantity": 6, "color_name": "أزرق", "color_hex": "#0000FF", "currency": "EGP", "description_en": "512 GB",
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": "RCV-NOON-3"}, {"merchant_id": str(world.amazon.id), "sku": "RCV-AMZ-3"}],
    })
    assert added.status_code == 201, added.text
    newest = (await world.client.get("/api/v1/admin/receipts")).json()["items"][0]
    assert (newest["receipt_type"], newest["product_prop_id"], newest["merchant_name"], newest["sku"], newest["quantity"], newest["unit_price"]) == (
        "initial", added.json()["product_prop"]["id"], "Noon", "RCV-NOON-3", 6, "999.00")
    # A variant created with no stock has nothing to receive yet: no row until stock is added.
    empty = await world.client.post(f"/api/v1/products/{product_id}/props", json={
        "price": "10.00", "quantity": 0, "color_name": "أحمر", "color_hex": "#FF0000", "currency": "EGP", "description_en": "Demo",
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

    # only the variant's own active merchants; positive whole quantities; a valid price (it may be negative: a credit,
    # see test_stock_rows); nothing changes on refusal
    for bad in ({"merchant_id": str(world.closed.id), "quantity": 1}, {"merchant_id": str(uuid4()), "quantity": 1},
                {"merchant_id": str(world.noon.id), "quantity": 0}, {"merchant_id": str(world.noon.id), "quantity": 1, "unit_price": "abc"}):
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
    assert summary["variants"] == {"total": 2, "new_in_period": 2, "in_stock": 2, "sold_out": 0}
    assert summary["inventory_value_by_currency"] == [{"currency": "EGP", "amount": "500.00"}]
    assert summary["received_value_by_currency"] == [{"currency": "EGP", "amount": "500.00"}]
    assert {"total", "new_in_period", "admins"} <= set(summary["users"])

    # Before the product existed: nothing was there and nothing was received.
    before = (await world.client.get(url, params={"start_date": (month_ago - timedelta(days=60)).isoformat(), "end_date": month_ago.isoformat()})).json()
    assert before["variants"]["total"] == 0 and before["received_value_by_currency"] == [] and before["inventory_value_by_currency"] == []
    # Merchant and product filters apply to every card.
    noon = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat(), "merchant_id": str(world.noon.id)})).json()
    assert noon["variants"]["total"] == 1 and noon["received_value_by_currency"] == [{"currency": "EGP", "amount": "100.00"}]
    closed = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat(), "merchant_id": str(world.closed.id)})).json()
    assert closed["variants"]["total"] == 0 and closed["received_value_by_currency"] == []
    other = (await world.client.get(url, params={"start_date": month_ago.isoformat(), "end_date": today.isoformat(), "product_id": str(uuid4())})).json()
    assert other["variants"]["total"] == 0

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


@needs_db
async def test_titles_and_descriptions_in_two_languages_and_an_optional_brand(world):
    """Add/Edit product: an English and an Arabic title, Arabic and English descriptions for the product and each
    variant (stored together, edited one language at a time), and no brand needed."""
    created = (await _post(world, _payload(_variant(world.noon.id, "TWO-1"), brand=""))).json()["product"]
    assert created["brand"] is None and created["name_ar"] == "جالاكسي S26"
    product_id, variant_id = created["id"], created["product_props"][0]["id"]

    edited = await world.client.patch(f"/api/v1/products/{product_id}", json={"name_ar": "جالاكسي إس 26", "description_en": "A new phone"})
    assert edited.status_code == 200, edited.text
    product = edited.json()["product"]
    assert (product["name_ar"], product["description_ar"], product["description_en"]) == ("جالاكسي إس 26", "موبايل فلاجشيب", "A new phone")

    variant = await world.client.patch(f"/api/v1/products/{product_id}/props/{variant_id}", json={"description_ar": "١٢٨ جيجا"})
    assert variant.status_code == 200, variant.text
    data = variant.json()["product_prop"]
    assert (data["description_ar"], data["description_en"]) == ("١٢٨ جيجا", "128 GB")
    added = await world.client.post(f"/api/v1/products/{product_id}/props", json={
        "price": "10.00", "quantity": 0, "color_name": "أحمر", "color_hex": "#FF0000", "description_ar": "أحمر", "description_en": "Red",
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": "TWO-2"}]})
    assert added.status_code == 201 and added.json()["product_prop"]["description_en"] == "Red"


def _mp4(extra: int = 0) -> bytes:
    """The first bytes of an MP4 (an ``ftyp`` box): all the server checks before storing a video."""
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * (64 + extra)


async def _identity(world, name="Galaxy S26", brand="Samsung"):
    return (await world.client.get("/api/v1/products/identity", params={"name": name, "brand": brand})).json()["product"]


@needs_db
async def test_every_new_variant_gets_its_own_barcode(world):
    created = (await _post(world, _payload(
        _variant(world.noon.id, "BC-1"), _variant(world.amazon.id, "BC-2", color_name="أبيض", color_hex="#FFFFFF"),
    ))).json()["product"]
    codes = [prop["barcode"] for prop in created["product_props"]]
    assert all(codes) and len(set(codes)) == 2 and created["barcode"] not in codes
    assert all(prop["barcode_image"] for prop in created["product_props"])
    # a variant added later (Add variant tab) gets one as well, and its image can be fetched
    added = await world.client.post(f"/api/v1/products/{created['id']}/props", json={
        "price": "10.00", "quantity": 0, "color_name": "أحمر", "color_hex": "#FF0000", "currency": "EGP", "description_en": "Demo",
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": "BC-3"}],
    })
    assert added.status_code == 201, added.text
    prop = added.json()["product_prop"]
    assert prop["barcode"] and prop["barcode"] not in codes
    image = await world.client.get(prop["barcode_image"])
    assert image.status_code == 200 and image.headers["content-type"].startswith("image/svg+xml") and prop["barcode"] in image.text
    assert image.headers["content-disposition"].startswith("inline;")
    download = await world.client.get(prop["barcode_image"], params={"download": "true"})
    assert download.status_code == 200 and download.content == image.content
    assert download.headers["content-disposition"] == f'attachment; filename="{prop["barcode"]}.svg"'
    # scanning a variant's barcode finds its product
    async with world.factory() as db:
        assert await db.scalar(select(func.count()).select_from(ProductBarcode).where(ProductBarcode.product_prop_id.is_not(None))) == 3


@needs_db
async def test_photos_and_videos_are_many_each_and_can_be_removed(world):
    payload = _payload(_variant(world.noon.id, "MM-1", photo_count=3), photo_count=2)
    files = [("product_photos", (f"p{i}.jpg", _jpeg((i * 60, 10, 10)), "image/jpeg")) for i in range(2)]
    files += [("variant_photos", (f"v{i}.jpg", _jpeg((10, i * 60, 10)), "image/jpeg")) for i in range(3)]
    response = await world.client.post("/api/v1/products/inventory", data={"payload": json.dumps(payload)}, files=files)
    assert response.status_code == 201, response.text
    product = response.json()["product"]
    prop = product["product_props"][0]
    originals = [image for image in product["images"] if image["image_type"] == "original"]
    assert len(originals) == 1 and originals[0]["url"] == prop["photos"][0]["url"]  # the product's photo: the variant's first
    assert len(prop["photos"]) == 3 and prop["photo_url"] == prop["photos"][0]["url"] and prop["videos"] == []
    pid, vid = product["id"], prop["id"]

    # Videos are optional and many: one request each, on the product and on a variant.
    first = await world.client.post(f"/api/v1/products/{pid}/videos", files={"file": ("a.mp4", _mp4(), "video/mp4")})
    second = await world.client.post(f"/api/v1/products/{pid}/videos", files={"file": ("b.webm", b"\x1a\x45\xdf\xa3" + b"\x00" * 40, "video/webm")})
    on_variant = await world.client.post(f"/api/v1/products/{pid}/props/{vid}/videos", files={"file": ("c.mp4", _mp4(5), "video/mp4")})
    assert (first.status_code, second.status_code, on_variant.status_code) == (201, 201, 201)
    assert len(on_variant.json()["product"]["videos"]) == 2
    assert len(on_variant.json()["product"]["product_props"][0]["videos"]) == 1
    assert (await _identity(world))["videos"][0]["url"].endswith(".mp4")
    # A photo can be added to a variant without replacing the others.
    extra = await world.client.post(f"/api/v1/products/{pid}/props/{vid}/image", files={"file": ("x.jpg", _jpeg((1, 2, 3)), "image/jpeg")})
    assert extra.status_code == 201 and len(extra.json()["product"]["product_props"][0]["photos"]) == 4

    # Wrong type, or a file that only claims to be a video: refused, nothing stored.
    stored = len(list((world.media / "products").rglob("video-*")))
    for name, data, kind in (("n.txt", b"hello", "text/plain"), ("fake.mp4", b"this is not a video at all", "video/mp4")):
        bad = await world.client.post(f"/api/v1/products/{pid}/videos", files={"file": (name, data, kind)})
        assert bad.status_code == 422 and (bad.json()["detail"]["field"], bad.json()["detail"]["reason"]) == ("video", "video_type")
    assert len(list((world.media / "products").rglob("video-*"))) == stored

    # Deleting: a video goes (file included); a photo goes unless it is the last one of its product / variant.
    video_id = first.json()["media"]["id"]
    assert (await world.client.delete(f"/api/v1/products/{pid}/media/{video_id}")).status_code == 204
    assert len((await _identity(world))["videos"]) == 1
    photo_ids = [item["id"] for item in (await _identity(world))["product_props"][0]["photos"]]
    for photo_id in photo_ids[:-1]:
        assert (await world.client.delete(f"/api/v1/products/{pid}/media/{photo_id}")).status_code == 204
    last = await world.client.delete(f"/api/v1/products/{pid}/media/{photo_ids[-1]}")
    assert last.status_code == 422 and last.json()["detail"]["reason"] == "photo_required"
    identity = await _identity(world)
    left = identity["product_props"][0]
    assert len(left["photos"]) == 1 and left["photo_url"] == left["photos"][0]["url"]   # the cover moved to a remaining photo
    assert identity["cover_url"] == left["photos"][0]["url"]  # and so did the product's photo
    image_ids = [image["id"] for image in identity["images"] if image["image_type"] == "original"]
    assert len(image_ids) == 1
    only = await world.client.delete(f"/api/v1/products/{pid}/images/{image_ids[0]}")
    assert only.status_code == 422 and only.json()["detail"]["reason"] == "photo_required"


@needs_db
async def test_average_price_comes_from_the_stock_ins_of_the_variants(world):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    created = (await _post(world, _payload(_variant(world.noon.id, "AVG-1", quantity=10, price="100.00")))).json()["product"]
    prop = created["product_props"][0]
    assert prop["avg_price"] == "100.00" and created["avg_price_by_currency"] == [{"currency": "EGP", "amount": "100.00"}]
    # 30 more units received at 120: (10 x 100 + 30 x 120) / 40 = 115, whatever the variant's own price says
    stocked = await world.client.post(f"/api/v1/products/{created['id']}/props/{prop['id']}/stock-in",
                                      json={"merchant_id": str(world.noon.id), "quantity": 30, "unit_price": "120"})
    assert stocked.status_code == 201, stocked.text
    after = stocked.json()["product"]
    assert after["product_props"][0]["price"] == "100.00" and after["product_props"][0]["avg_price"] == "115.00"
    assert after["avg_price_by_currency"] == [{"currency": "EGP", "amount": "115.00"}]
    # a quantity correction is not a purchase (no stock row of its own), but the 5 units it removes leave the oldest stock
    # first: 5 x 100 + 30 x 120 are left, an average of 4100 / 35 = 117.14 (DESIGN.md: the average of the units in stock)
    assert (await world.client.patch(f"/api/v1/products/{created['id']}/props/{prop['id']}", json={"quantity": 35})).status_code == 200
    assert (await _identity(world))["avg_price_by_currency"] == [{"currency": "EGP", "amount": "117.14"}]
    # a variant with no stock-in has no average; the statistics use the same rows
    empty = await world.client.post(f"/api/v1/products/{created['id']}/props", json={
        "price": "10.00", "quantity": 0, "color_name": "أحمر", "color_hex": "#FF0000", "currency": "EGP", "description_en": "Demo",
        "merchant_skus": [{"merchant_id": str(world.noon.id), "sku": "AVG-2"}],
    })
    assert empty.json()["product_prop"]["avg_price"] is None
    today = datetime.now(ZoneInfo("Africa/Cairo")).date()
    summary = (await world.client.get("/api/v1/admin/dashboard/summary", params={
        "start_date": (today - timedelta(days=30)).isoformat(), "end_date": today.isoformat()})).json()
    assert summary["avg_price_by_currency"] == [{"currency": "EGP", "amount": "117.14"}]  # the same stock rows


@needs_db
async def test_products_page_lists_variants_with_who_added_them(world):
    async with world.factory() as db:
        author = User(id=uuid4(), email="author@example.com", role="admin", is_active=True)
        db.add(author)
        await db.commit()
    world.user.id = author.id
    created = (await _post(world, _payload(
        _variant(world.noon.id, "VL-1", quantity=7, price="250.00"),
        _variant(world.amazon.id, "VL-2", color_name="أبيض", color_hex="#FFFFFF", quantity=0),
    ))).json()["product"]
    page = (await world.client.get("/api/v1/admin/variants")).json()
    assert page["total"] == 2 and len(page["items"]) == 2 and page["has_more"] is False
    newest, oldest = page["items"]            # newest first: one row per variant, not per stock row
    assert (newest["color_name"], newest["quantity"]) == ("أبيض", 0) and (oldest["color_name"], oldest["quantity"]) == ("أسود", 7)
    assert oldest["product_name"] == "Galaxy S26" and oldest["price"] == "250.00" and oldest["avg_price"] == "250.00" and newest["avg_price"] is None
    assert oldest["added_by"] == "author@example.com" and oldest["photo_url"] and oldest["barcode"] and oldest["created_at"]
    searched = (await world.client.get("/api/v1/admin/variants", params={"search": oldest["barcode"]})).json()
    assert [item["id"] for item in searched["items"]] == [oldest["id"]]
    assert (await world.client.get("/api/v1/admin/variants", params={"search": "VL-2"})).json()["total"] == 1
    assert (await world.client.get("/api/v1/admin/variants", params={"stock_status": "sold_out"})).json()["total"] == 1
    # read-only accounts see the rows but neither the total nor who added them
    world.user.role = "normal"
    redacted = (await world.client.get("/api/v1/admin/variants")).json()
    assert redacted["total"] is None and all(item["added_by"] is None for item in redacted["items"]) and len(redacted["items"]) == 2


@needs_db
async def test_descriptions_are_two_stored_fields_and_there_is_no_single_description(world):
    created = (await _post(world, _payload(_variant(world.noon.id, "DS-1", description="256 GB")))).json()["product"]
    prop = created["product_props"][0]
    assert "description" not in created and "description" not in prop
    assert (created["description_ar"], created["description_en"]) == ("موبايل فلاجشيب", "Flagship phone")
    assert (prop["description_ar"], prop["description_en"]) == ("256 GB عربي", "256 GB")
    async with world.factory() as db:
        product = await db.get(Product, UUID(created["id"]))
        variant = await db.get(ProductProp, UUID(prop["id"]))
        assert (product.description_ar, product.description_en) == ("موبايل فلاجشيب", "Flagship phone")
        assert (variant.description_ar, variant.description_en) == ("256 GB عربي", "256 GB")
        assert not hasattr(product, "description") and not hasattr(variant, "description")
    # Editing one language leaves the other alone, for the product and for a variant.
    edited = await world.client.patch(f"/api/v1/products/{created['id']}", json={"description_en": "New phone"})
    assert (edited.json()["product"]["description_ar"], edited.json()["product"]["description_en"]) == ("موبايل فلاجشيب", "New phone")
    changed = await world.client.patch(f"/api/v1/products/{created['id']}/props/{prop['id']}", json={"description_ar": "٢٥٦ جيجا"})
    assert (changed.json()["product_prop"]["description_ar"], changed.json()["product_prop"]["description_en"]) == ("٢٥٦ جيجا", "256 GB")
