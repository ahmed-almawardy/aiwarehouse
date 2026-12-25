# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Stock-out orders ("Prepare to stock-out"): several variants, oldest stock first, each stock row at its own price.

Needs PostgreSQL (``TEST_DATABASE_URL``).
"""
import io
from urllib.parse import unquote
from uuid import UUID, uuid4

import zxingcpp
from openpyxl import load_workbook
from PIL import Image
from sqlalchemy import delete, select

from app.models.entities import ProductBarcode, ProductPropsMerchantsSku
from app.services.stock_out_orders import order_pdf, order_xlsx
from tests.test_add_inventory import _jpeg, _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)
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
    product_id, (first, _second), tag = await _product(world)
    await _stock_in(world, product_id, first, 4, price="120.00")
    body = {"items": [{"product_prop_id": first, "quantity": 5}]}
    sheet = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/export",
                                    params={"format": "xlsx", "lang": "ar"}, json=body)
    assert sheet.status_code == 200, sheet.text
    assert unquote(sheet.headers["content-disposition"].split("''")[-1]) == "جالاكسي S26.xlsx"  # the product's Arabic name
    book = load_workbook(io.BytesIO(sheet.content)).active
    rows = [row for row in book.iter_rows(values_only=True)]
    assert rows[0][0] == "تحرير الطلبية (للصرف)"
    header = next(row for row in rows if row and row[0] == "#")
    assert list(header) == ["#", "الصورة", "المنتج", "النوع", "الباركود", "كود التاجر", "SKUs", "الكمية", "تاريخ الاستلام"]  # no prices
    table = [row for row in rows if row and row[7] in (3, 2) and row[0] != "#"]
    assert [row[7] for row in table] == [3, 2] and table[0][2] == "جالاكسي S26" and table[1][3] == "(تكملة)"
    assert not any(isinstance(cell, float) for row in rows for cell in row)  # no unit price or total anywhere
    assert rows[-3][7] == 5 or any(row and row[2] == "الإجمالي" and row[7] == 5 for row in rows)  # the total quantity
    # The variant's photo and its barcode, once each (not on the split's second row); the photo is small: at most 56 px.
    photo, bars = book._images
    assert max(photo.width, photo.height) <= 56
    async with world.factory() as db:
        value = await db.scalar(select(ProductBarcode.value).where(ProductBarcode.product_prop_id == UUID(first)))
    assert [row[4] for row in table] == [value, None]
    assert [code.text for code in zxingcpp.read_barcodes(Image.open(io.BytesIO(bars._data())).convert("RGB"))] == [value]  # it scans
    assert any(row and row[0] and "الأقدم" in str(row[0]) for row in rows)  # the split is explained
    pdf = await world.client.post(f"/api/v1/products/{product_id}/stock-out-order/export",
                                  params={"format": "pdf", "lang": "en"}, json=body)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    assert b"/Subtype /Image" in pdf.content  # the variant's photo
    assert unquote(pdf.headers["content-disposition"].split("''")[-1]) == f"Order {tag}.pdf"


@needs_db
async def test_variants_of_several_products_make_one_order_and_one_stock_out(world):
    """Reports & tools: variants selected on Product inventory may come from several products."""
    first_product, (_first, second), tag = await _product(world)
    other = await _post(world, _payload(_variant(world.noon.id, f"ORD-C-{tag}", quantity=6, price="50.00", style="Slim",
                                                 size="XL", fn_sku=f"X00{tag}"), name=f"Other {tag}", fn_sku="X00PRODUCT"))
    assert other.status_code == 201, other.text
    other_product = other.json()["product"]
    third = other_product["product_props"][0]["id"]
    assert other_product["fn_sku"] == "X00PRODUCT"
    assert (other_product["product_props"][0]["style"], other_product["product_props"][0]["size"]) == ("Slim", "XL")
    body = {"items": [{"product_prop_id": second, "quantity": 2}, {"product_prop_id": third, "quantity": 4}],
            "merchant_id": str(world.amazon.id)}
    plan = (await world.client.post("/api/v1/stock-out-orders/plan", json=body)).json()
    assert plan["product_count"] == 2 and plan["product_name"] is None
    assert [line["product_name"] for line in plan["lines"]] == [f"Order {tag}", f"Other {tag}"]
    assert plan["lines"][1]["variant"] == "أسود · Slim · XL"
    assert not {"skus", "fn_sku"} & set(plan["lines"][0])  # the list of every merchant's SKU is for the files

    sheet = await world.client.post("/api/v1/stock-out-orders/export", params={"format": "xlsx", "lang": "en"}, json=body)
    assert sheet.status_code == 200, sheet.text
    assert unquote(sheet.headers["content-disposition"].split("''")[-1]).startswith("Stock-out order ")
    rows = [row for row in load_workbook(io.BytesIO(sheet.content)).active.iter_rows(values_only=True)]
    assert ("Products: 2",) == rows[1][:1]
    assert [(row[2], row[6], row[7]) for row in rows if row and row[0] in (1, 2)] == [
        (f"Order {tag}", f"• NOON-B-{tag} - Noon\n• AMZ-B-{tag} - Amazon Egypt", 2),  # every merchant's code, whichever merchant it goes to
        (f"Other {tag}", f"• ORD-C-{tag} - Noon", 4),
    ]
    pdf = await world.client.post("/api/v1/stock-out-orders/export", params={"format": "pdf", "lang": "ar"}, json=body)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    done = await world.client.post("/api/v1/stock-out-orders", json=body)
    assert done.status_code == 201, done.text
    result = done.json()
    assert {product["id"] for product in result["products"]} == {first_product, other_product["id"]}
    left = {prop["id"]: prop["unassigned_quantity"] for product in result["products"] for prop in product["product_props"]}
    assert (left[second], left[third]) == (3, 2)
    foreign = await world.client.post(f"/api/v1/products/{first_product}/stock-out-order/plan", json=body)
    assert foreign.status_code == 404  # the per-product address still refuses another product's variant


@needs_db
async def test_style_size_and_fn_sku_are_optional_and_editable(world):
    product_id, (first, _second), _tag = await _product(world)
    edited = await world.client.patch(f"/api/v1/products/{product_id}/props/{first}", json={"style": "  Round  neck ", "size": "M", "label": " 2 ", "fn_sku": "X001"})
    assert edited.status_code == 200, edited.text
    prop = edited.json()["product_prop"]
    assert (prop["style"], prop["size"], prop["label"], prop["fn_sku"]) == ("Round neck", "M", "2", "X001")
    cleared = (await world.client.patch(f"/api/v1/products/{product_id}/props/{first}", json={"style": "", "size": None, "label": ""})).json()["product_prop"]
    assert (cleared["style"], cleared["size"], cleared["label"], cleared["fn_sku"]) == (None, None, None, "X001")  # FN SKU left out: unchanged
    product = (await world.client.patch(f"/api/v1/products/{product_id}", json={"fn_sku": " X00P "})).json()["product"]
    assert product["fn_sku"] == "X00P"
    assert (await world.client.patch(f"/api/v1/products/{product_id}", json={"fn_sku": ""})).json()["product"]["fn_sku"] is None


@needs_db
async def test_barcode_labels_are_a_printable_pdf_with_each_variants_barcode_and_photo(world):
    tag = uuid4().hex[:6]
    created = await _post(world, _payload(_variant(world.noon.id, f"LBL-A-{tag}"), _variant(world.noon.id, f"LBL-B-{tag}", color_name="Red", color_hex="#ff0000"),
                                          name=f"Labels {tag}"), variant_photos=[_jpeg((20, 20, 20)), _jpeg((220, 30, 30))])
    assert created.status_code == 201, created.text
    first, second = (prop["id"] for prop in created.json()["product"]["product_props"])
    labels = await world.client.post("/api/v1/barcode-labels", params={"lang": "ar"}, json={"product_prop_ids": [first, second]})
    assert labels.status_code == 200, labels.text
    assert labels.headers["content-type"] == "application/pdf" and labels.content.startswith(b"%PDF")
    assert labels.content.count(b"/Subtype /Image") == 2  # each variant's main photo, beside its barcode
    assert unquote(labels.headers["content-disposition"].split("''")[-1]).startswith("باركود ")
    missing = await world.client.post("/api/v1/barcode-labels", json={"product_prop_ids": [str(uuid4())]})
    assert missing.status_code == 404
    assert (await world.client.post("/api/v1/barcode-labels", json={"product_prop_ids": []})).status_code == 422


@needs_db
async def test_style_and_size_name_the_variant_in_every_list_and_survive_a_restock(world):
    """With sizes, a colour alone no longer tells variants apart: the lists give the style and size too."""
    tag = uuid4().hex[:6]
    created = await _post(world, _payload(_variant(world.noon.id, f"STY-{tag}", quantity=4, price="50.00", style="Slim", size="XL", label="2", fn_sku=f"X0{tag}", set_of=2),
                                          name=f"Styled {tag}"))
    assert created.status_code == 201, created.text
    product = created.json()["product"]
    prop_id = product["product_props"][0]["id"]
    variants = (await world.client.get("/api/v1/admin/variants", params={"search": f"Styled {tag}"})).json()["items"]
    assert [(row["style"], row["size"], row["label"]) for row in variants] == [("Slim", "XL", "2")]
    receipts = (await world.client.get("/api/v1/admin/receipts", params={"product_prop_id": prop_id})).json()["items"]
    assert {(row["style"], row["size"], row["label"]) for row in receipts} == {("Slim", "XL", "2")}
    withdrawn = await world.client.post(f"/api/v1/products/{product['id']}/props/{prop_id}/withdraw", json={"merchant_id": str(world.noon.id), "quantity": 1})
    assert withdrawn.status_code == 201, withdrawn.text
    withdrawals = (await world.client.get("/api/v1/admin/withdrawals", params={"search": f"Styled {tag}"})).json()["items"]
    assert [(row["style"], row["size"], row["label"]) for row in withdrawals] == [("Slim", "XL", "2")]
    copied = await world.client.post(f"/api/v1/products/{product['id']}/props/copy", json={"items": [{"source_product_prop_id": prop_id, "quantity": 3, "price": "55.00"}]})
    assert copied.status_code == 201, copied.text
    copy = next(prop for prop in copied.json()["product"]["product_props"] if prop["id"] != prop_id)
    assert (copy["style"], copy["size"], copy["label"], copy["fn_sku"], copy["set_of"]) == ("Slim", "XL", "2", f"X0{tag}", 2)  # the same variant restocked


@needs_db
async def test_the_products_page_gives_reports_and_tools_what_they_need(world):
    """The Products page's rows carry each variant's units available and merchant SKUs."""
    _product_id, (first, _second), tag = await _product(world)
    await world.client.post(f"/api/v1/products/{_product_id}/props/{first}/withdraw", json={"merchant_id": str(world.noon.id), "quantity": 1})
    rows = {row["id"]: row for row in (await world.client.get("/api/v1/admin/variants", params={"search": f"Order {tag}"})).json()["items"]}
    assert (rows[first]["quantity"], rows[first]["unassigned_quantity"]) == (2, 2)
    assert [entry["sku"] for entry in rows[first]["merchant_skus"]] == [f"ORD-A-{tag}"]


@needs_db
async def test_an_exported_variant_from_before_barcodes_is_given_one_and_keeps_it(world):
    _product_id, (first, _second), _tag = await _product(world)
    async with world.factory() as db:
        await db.execute(delete(ProductBarcode).where(ProductBarcode.product_prop_id == UUID(first)))
        await db.commit()
    written = []
    for _again in range(2):
        sheet = await world.client.post("/api/v1/stock-out-orders/export", params={"format": "xlsx", "lang": "en"},
                                        json={"items": [{"product_prop_id": first, "quantity": 1}]})
        assert sheet.status_code == 200, sheet.text
        written.append(next(row[4] for row in load_workbook(io.BytesIO(sheet.content)).active.iter_rows(values_only=True) if row[0] == 1))
    async with world.factory() as db:
        assert written == [await db.scalar(select(ProductBarcode.value).where(ProductBarcode.product_prop_id == UUID(first)))] * 2


@needs_db
async def test_a_variant_without_merchant_skus_exports_a_dash(world):
    _product_id, (first, _second), _tag = await _product(world)
    async with world.factory() as db:
        await db.execute(delete(ProductPropsMerchantsSku).where(ProductPropsMerchantsSku.prop_id == UUID(first)))
        await db.commit()
    for file_format in ("xlsx", "pdf"):
        done = await world.client.post("/api/v1/stock-out-orders/export", params={"format": file_format, "lang": "en"},
                                       json={"items": [{"product_prop_id": first, "quantity": 1}]})
        assert done.status_code == 200, done.text
        if file_format == "xlsx":
            row = next(row for row in load_workbook(io.BytesIO(done.content)).active.iter_rows(values_only=True) if row[0] == 1)
            assert (row[5], row[6]) == ("—", "—")


def test_a_long_list_of_skus_stays_whole_in_both_files():
    """As many merchants' codes as a variant can have, each as long as it can be: more than a page of the PDF holds."""
    skus = [f"{index:02d}-{'9' * 97} - متجر البيت السعيد للأدوات المنزلية" for index in range(50)]
    line = {"product_name": "Box", "product_name_ar": "صندوق", "variant": "Red", "sku": "00", "skus": skus, "photo_path": None, "barcode": "622300",
            "quantity": 1, "parts": [{"received_at": None, "quantity": 1}], "split": False}
    plan = {"product_name": "Box", "product_name_ar": "صندوق", "merchant_name": None, "lines": [line]}
    for lang in ("en", "ar"):
        sheet = load_workbook(io.BytesIO(order_xlsx(plan, lang))).active
        row = next(row for row in sheet.iter_rows() if row[0].value == 1)
        assert row[6].value.split("\n") == [f"• {sku}" for sku in skus]
        assert row[6].alignment.wrap_text and sheet.row_dimensions[row[0].row].height == 409  # Excel's tallest row
        assert order_pdf(plan, lang).startswith(b"%PDF")


def test_a_barcode_code_128_cannot_hold_is_written_not_drawn_wrong():
    part = {"received_at": None, "quantity": 1}
    line = {"product_name": "Old", "product_name_ar": "منتج باسم عربي طويل بيلف على أكتر من سطر في الملف", "variant": "Red", "sku": None,
            "photo_path": None, "barcode": "كود-٩", "quantity": 1, "parts": [part], "split": False}
    plan = {"product_name": None, "product_count": 1, "merchant_name": None, "lines": [line]}
    book = load_workbook(io.BytesIO(order_xlsx(plan, "ar"))).active
    assert book._images == [] and any(row[4] == "كود-٩" for row in book.iter_rows(values_only=True))
    assert order_pdf(plan, "ar").startswith(b"%PDF")
