# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""The Products page: its columns, sorting by each of them over every page, and every merchant's SKU in the details windows.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
from decimal import Decimal
from uuid import UUID

import pytest

from app.core.config import settings
from app.models.entities import Product, ProductMerchantStock, ProductProp, Subcategory
from app.services.variants import stock_level
from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)

URL = "/api/v1/admin/variants"


async def _catalogue(world):
    """Four variants, oldest first: plenty; a few, with two merchants; all with a merchant; none."""
    ids = []
    for payload in (
        _payload(_variant(world.noon.id, "PLENTY", quantity=30, price="50.00"),
                 _variant(world.noon.id, "FEW-N", quantity=3, price="200.00", color_name="أبيض", color_hex="#ffffff",
                          merchant_skus=[{"merchant_id": str(world.noon.id), "sku": "FEW-N"}, {"merchant_id": str(world.amazon.id), "sku": "FEW-A"}]),
                 name="Banana box", name_ar="صندوق", category="Kitchen"),
        _payload(_variant(world.noon.id, "HELD", quantity=8, price="120.00"),
                 _variant(world.noon.id, "NONE", quantity=0, price="10.00", color_name="أبيض", color_hex="#ffffff"),
                 name="apple jar", name_ar="برطمان", category="bath"),
    ):
        created = await _post(world, payload)
        assert created.status_code == 201, created.text
        ids += [prop["id"] for prop in created.json()["product"]["product_props"]]
    plenty, few, held, none = ids
    async with world.factory() as db:
        row = await db.get(ProductProp, UUID(held))
        db.add(ProductMerchantStock(product_id=row.product_id, product_prop_id=row.id, merchant_id=world.amazon.id, quantity=8, sale_price=Decimal("1")))
        (await db.get(ProductProp, UUID(plenty))).photo_path = None
        boxes = Subcategory(category="Kitchen", name="Boxes")
        db.add(boxes)
        await db.flush()
        (await db.get(Product, (await db.get(ProductProp, UUID(plenty))).product_id)).subcategory_id = boxes.id
        await db.commit()
    return plenty, few, held, none


async def _rows(world, **params):
    response = await world.client.get(URL, params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]


@needs_db
async def test_each_row_has_the_columns_of_the_page(world):
    plenty, few, held, none = await _catalogue(world)
    rows = {row["id"]: row for row in await _rows(world)}
    assert (rows[plenty]["category"], rows[plenty]["subcategory_name"]) == ("Kitchen", "Boxes")
    assert (rows[held]["category"], rows[held]["subcategory_name"]) == ("bath", None)
    # Availability: can it go out now (units no merchant holds)? Stock status: is it in stock at all?
    assert {key: (row["quantity"], row["unassigned_quantity"], row["availability"], row["stock_status"]) for key, row in rows.items()} == {
        plenty: (30, 30, "in_stock", "in_stock"), few: (3, 3, "low_stock", "low_stock"),
        held: (8, 0, "out_of_stock", "in_stock"), none: (0, 0, "out_of_stock", "out_of_stock"),
    }


@needs_db
@pytest.mark.parametrize("sort, ascending", [
    # The names say which rows tie: those stay newest first, whichever way the column is sorted.
    ("created", ["plenty", "few", "held", "none"]),
    ("photo", ["plenty", "none held few"]),
    ("name", ["none held", "few plenty"]),  # "apple jar" before "Banana box"
    ("name_ar", ["none held", "few plenty"]),
    ("category", ["none held", "few plenty"]),
    ("price", ["none", "plenty", "held", "few"]),  # as shown: 0 without stock
    ("quantity", ["none held", "few", "plenty"]),
    ("availability", ["plenty", "few", "none held"]),
    ("stock_status", ["held plenty", "few", "none"]),
])
async def test_the_page_sorts_by_each_column_over_every_page(world, sort, ascending):
    names = dict(zip(await _catalogue(world), ("plenty", "few", "held", "none"), strict=True))
    for order, groups in (("asc", ascending), ("desc", ascending[::-1])):
        expected = " ".join(groups).split()
        assert [names[row["id"]] for row in await _rows(world, sort=sort, order=order)] == expected
        paged = [names[row["id"]] for offset in range(4) for row in await _rows(world, sort=sort, order=order, limit=1, offset=offset)]
        assert paged == expected  # page after page, nothing twice and nothing missing


@needs_db
async def test_sorting_goes_with_the_search_and_an_unknown_column_is_refused(world):
    plenty, few, _held, _none = await _catalogue(world)
    assert [row["id"] for row in await _rows(world, search="banana", sort="quantity", order="asc")] == [few, plenty]
    barcodes = [row["barcode"] for row in await _rows(world, search="apple", sort="barcode", order="asc")]  # searched and sorted by barcode too
    assert len(barcodes) == 2 and barcodes == sorted(barcodes)
    assert [row["barcode"] for row in await _rows(world, search=barcodes[1], sort="barcode")] == [barcodes[1]]
    assert (await world.client.get(URL, params={"sort": "password"})).status_code == 422
    assert (await world.client.get(URL, params={"order": "up"})).status_code == 422


def test_low_stock_is_a_setting(monkeypatch):
    assert [stock_level(units) for units in (0, 1, 5, 6)] == ["out_of_stock", "low_stock", "low_stock", "in_stock"]
    monkeypatch.setattr(settings, "low_stock_quantity", 0)  # no such level
    assert [stock_level(units) for units in (0, 1)] == ["out_of_stock", "in_stock"]


@needs_db
async def test_sorting_by_stock_follows_the_low_stock_setting(world, monkeypatch):
    plenty, few, held, none = await _catalogue(world)
    monkeypatch.setattr(settings, "low_stock_quantity", 8)
    assert [(row["id"], row["stock_status"]) for row in await _rows(world, sort="stock_status", order="asc")] == [
        (plenty, "in_stock"), (held, "low_stock"), (few, "low_stock"), (none, "out_of_stock")]
    monkeypatch.setattr(settings, "low_stock_quantity", 0)
    assert [(row["id"], row["stock_status"]) for row in await _rows(world, sort="stock_status", order="desc")] == [
        (none, "out_of_stock"), (held, "in_stock"), (few, "in_stock"), (plenty, "in_stock")]


@needs_db
async def test_the_details_windows_get_every_merchants_sku(world):
    """Products, Received from merchants and Withdrawals: the variant's SKUs as they are now, whichever merchant the row is about."""
    plenty, few, _held, _none = await _catalogue(world)
    both = [("Noon", "FEW-N"), ("Amazon Egypt", "FEW-A")]
    labels = lambda row: [(entry["merchant_name"], entry["sku"]) for entry in row["merchant_skus"]]  # noqa: E731
    rows = {row["id"]: row for row in await _rows(world)}
    assert labels(rows[few]) == both and labels(rows[plenty]) == [("Noon", "PLENTY")]

    product_id = rows[few]["product_id"]
    out = await world.client.post(f"/api/v1/products/{product_id}/props/{few}/withdraw", json={"merchant_id": str(world.amazon.id), "quantity": 1})
    assert out.status_code == 201, out.text
    received = [row for row in (await world.client.get("/api/v1/admin/receipts")).json()["items"] if row["product_prop_id"] == few]
    withdrawn = (await world.client.get("/api/v1/admin/withdrawals")).json()["items"]
    assert [labels(row) for row in received] == [both] and [labels(row) for row in withdrawn] == [both]
    # The stock rows of one variant (Stock In, Stock Out) do not repeat them.
    stock_rows = (await world.client.get("/api/v1/admin/receipts", params={"product_prop_id": few, "open_only": True})).json()["items"]
    assert len(stock_rows) == 1 and stock_rows[0]["merchant_skus"] is None

    assert (await world.client.delete(f"/api/v1/products/{product_id}")).status_code in (200, 204)
    for path in ("receipts", "withdrawals"):  # the variant is gone: its rows stay, without labels
        kept = [row for row in (await world.client.get(f"/api/v1/admin/{path}")).json()["items"] if row["product_name"] == "Banana box"]
        assert kept and all(row["merchant_skus"] is None for row in kept), path


@needs_db
async def test_read_only_accounts_see_the_stock_but_not_the_merchants_codes(world):
    _plenty, few, held, _none = await _catalogue(world)
    for role, sees_codes in (("dev", True), ("moderator", True), ("normal", False)):
        world.user.role = role
        rows = {row["id"]: row for row in await _rows(world, sort="price", order="asc")}
        assert ("merchant_skus" in rows[few]) is sees_codes, role
        assert (rows[held]["unassigned_quantity"], rows[held]["availability"]) == (0, "out_of_stock"), role
