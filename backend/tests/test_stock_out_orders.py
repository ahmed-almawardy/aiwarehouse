# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Stock-out orders ("Prepare to stock-out"): several variants, oldest stock first, each stock row at its own price.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
import io
from urllib.parse import unquote
from uuid import uuid4

from openpyxl import load_workbook

from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)
from tests.test_stock_rows import _rows, _stock_in


async def _product(world):
    tag = uuid4().hex[:6]
    response = await _post(world, _payload(
        _variant(world.noon.id, f"ORD-A-{tag}", quantity=3, price="100.00"),
        _variant(world.noon.id, f"ORD-B-{tag}", quantity=5, price="80.00", color_name="أبيض", color_hex="#ffffff",
                 merchant_skus=[{"merchant_id": str(world.noon.id), "sku": f"NOON-B-{tag}"},
                                {"merchant_id": str(world.amazon.id), "sku": f"AMZ-B-{tag}"}]),
        name=f"Order {tag}"))
    assert response.status_code == 201, response.text
    product = response.json()["product"]
    return product["id"], [prop["id"] for prop in product["product_props"]], tag


@needs_db
async def test_the_plan_takes_the_oldest_stock_first_and_tells_where_it_splits(world):
    product_id, (first, second), tag = await _product(world)
    await _stock_in(world, product_id, first, 4, price="120.00")  # first: 3 at 100 (oldest), then 4 at 120
    body = {"items": [{"product_prop_id": first, "quantity": 5}, {"product_prop_id": second, "quantity": 2}],
            "merchant_id": str(world.amazon.id)}
    plan = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/plan", json=body)
    assert plan.status_code == 200, plan.text
    assert all("photo_path" not in line for line in plan.json()["lines"])  # file paths stay on the server
    lines = plan.json()["lines"]
    assert [(part["quantity"], part["unit_price"]) for part in lines[0]["parts"]] == [(3, "100.00"), (2, "120.00")]
    assert lines[0]["split"] is True and lines[0]["total"] == "540.00" and lines[0]["available"] == 7
    assert lines[1]["split"] is False and lines[1]["total"] == "160.00"
    assert lines[1]["sku"] == f"AMZ-B-{tag}"  # the chosen merchant's own code for the variant
    assert plan.json()["totals"] == [{"currency": "EGP", "quantity": 7, "amount": "700.00"}]
    assert [row["remaining_quantity"] for row in (await _rows(world, first))["items"]] == [4, 3]  # a plan takes nothing

    too_many = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/plan",
                                       json={"items": [{"product_prop_id": second, "quantity": 6}]})
    assert too_many.status_code == 422 and "Only 5 unit(s)" in too_many.json()["detail"]
    twice = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/plan",
                                    json={"items": [{"product_prop_id": second, "quantity": 1}] * 2})
    assert twice.status_code == 422


@needs_db
async def test_stock_out_withdraws_each_stock_row_at_its_price_in_one_go(world):
    product_id, (first, second), _ = await _product(world)
    await _stock_in(world, product_id, first, 4, price="120.00")
    body = {"items": [{"product_prop_id": first, "quantity": 5}, {"product_prop_id": second, "quantity": 2}],
            "merchant_id": str(world.amazon.id)}
    done = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order", json=body)
    assert done.status_code == 201, done.text
    result = done.json()
    assert [(item["quantity"], item["unit_price"]) for item in result["withdrawals"]] == [(3, "100.00"), (2, "120.00"), (2, "80.00")]
    assert {prop["id"]: prop["quantity"] for prop in result["product"]["product_props"]} == {first: 2, second: 3}
    assert [row["remaining_quantity"] for row in (await _rows(world, first))["items"]] == [2]

    # Nothing happens when one variant asks for more than it has: the whole order is refused.
    refused = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order", json={
        "items": [{"product_prop_id": second, "quantity": 1}, {"product_prop_id": first, "quantity": 3}],
        "merchant_id": str(world.amazon.id)})
    assert refused.status_code == 422
    plan = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/plan",
                                   json={"items": [{"product_prop_id": second, "quantity": 3}]})
    assert plan.json()["lines"][0]["available"] == 3
    no_merchant = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order",
                                          json={"items": [{"product_prop_id": second, "quantity": 1}]})
    assert no_merchant.status_code == 422


@needs_db
async def test_the_order_exports_as_excel_and_pdf_named_after_the_product(world):
    product_id, (first, second), tag = await _product(world)
    await _stock_in(world, product_id, first, 4, price="120.00")
    body = {"items": [{"product_prop_id": first, "quantity": 5}]}
    sheet = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/export",
                                    params={"format": "xlsx", "lang": "ar"}, json=body)
    assert sheet.status_code == 200, sheet.text
    assert unquote(sheet.headers["content-disposition"].split("''")[-1]) == "جالاكسي S26.xlsx"  # the product's Arabic name
    book = load_workbook(io.BytesIO(sheet.content)).active
    rows = [row for row in book.iter_rows(values_only=True)]
    assert rows[0][0] == "تحرير الطلبية (للصرف)"
    table = [row for row in rows if row and row[4] in (3, 2)]
    assert [(row[4], row[5]) for row in table] == [(3, 100.0), (2, 120.0)]
    # The variant's photo, once (not on the split's second row), small: at most 56 px.
    assert len(book._images) == 1 and max(book._images[0].width, book._images[0].height) <= 56
    assert any(row and row[0] and "الأقدم" in str(row[0]) for row in rows)  # the split is explained
    pdf = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/export",
                                  params={"format": "pdf", "lang": "en"}, json=body)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    assert b"/Subtype /Image" in pdf.content  # the variant's photo
    assert unquote(pdf.headers["content-disposition"].split("''")[-1]) == f"Order {tag}.pdf"
