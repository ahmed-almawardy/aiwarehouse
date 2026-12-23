# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Accounting: templates, uploads, the sheet's rules and Calc (profit or loss per product).

Needs PostgreSQL (``TEST_DATABASE_URL``) except the value tests.
"""
import io
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from openpyxl import Workbook, load_workbook

from app.services.accounting_values import cell_problem, local_now, parse_date, parse_datetime, parse_decimal, parse_integer, suggest_column
from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)


# ---------------------------------------------------------------- values (no database)

def test_new_columns_get_their_type_from_the_name():
    assert suggest_column("Order Date") == ("date", "today")
    assert suggest_column("created_datetime") == ("datetime", "now")
    assert suggest_column("Delivery-Date") == ("date", "today")
    assert suggest_column("تاريخ البيع") == ("date", "today")
    assert suggest_column("SKU") == ("string", None)
    assert suggest_column("Update") == ("string", None)  # "date" must be the end of a word run, not just letters


def test_values_are_parsed_by_column_type():
    assert parse_decimal("EGP 1,599.50") == Decimal("1599.50")
    assert parse_decimal("١٥٩٩٫٥") == Decimal("1599.5")
    assert parse_decimal("(15.00)") == Decimal("-15.00")
    assert parse_decimal("15,5") == Decimal("15.5")
    assert parse_integer("1,200") == 1200 and parse_integer("3.0") == 3
    with pytest.raises(ValueError):
        parse_integer("2.5")
    assert parse_date("10/12/2026") == date(2026, 12, 10) == parse_date("2026-12-10 14:00:00")
    assert parse_datetime("10/12/2026 14:30") == datetime(2026, 12, 10, 14, 30)
    with pytest.raises(ValueError):
        parse_date("31/02/2026")


@pytest.mark.parametrize("required,nullable,cells,problem", [
    (True, True, {}, "missing_column"), (True, True, {"c": ""}, None),
    (True, False, {"c": ""}, "value_required"), (False, True, {}, None),
    (False, False, {}, None), (False, False, {"c": " "}, "value_required"),
    (True, True, {"c": "abc"}, "invalid_integer"), (True, True, {"c": "12"}, None),
])
def test_required_and_nullable_rules(required, nullable, cells, problem):
    column = SimpleNamespace(id="c", required=required, nullable=nullable, data_type="integer")
    assert cell_problem(column, cells) == problem


def test_the_update_word_is_not_a_date_column():
    assert suggest_column("Last update")[0] == "string"


# ---------------------------------------------------------------- helpers

COLUMNS = [
    {"key": "date", "name": "Order Date", "data_type": "date", "default_value": "today"},
    {"key": "sku", "name": "SKU", "nullable": False},
    {"key": "qty", "name": "Qty", "data_type": "integer", "nullable": False},
    {"key": "price", "name": "Unit Price", "data_type": "decimal"},
    {"key": "fees", "name": "Fees", "data_type": "decimal", "required": False},
]


def _template(world, **overrides):
    return {
        "name": "Amazon sales", "merchant_id": str(world.amazon.id), "columns": COLUMNS,
        "match_rules": [{"column": "sku", "attribute": "merchant_sku"}],
        "calc_settings": {"cost_source": "stock_in", "quantity": "qty", "revenue": "price", "fees": "fees", "date": "date"},
        **overrides,
    }


async def _create(world, **overrides):
    response = await world.client.post("/api/v1/accounting/templates", json=_template(world, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


async def _upload(world, template_id, text: str, name="sales.csv"):
    response = await world.client.post(f"/api/v1/accounting/templates/{template_id}/uploads",
                                       files={"file": (name, text.encode("utf-8") if isinstance(text, str) else text, "text/csv")})
    assert response.status_code == 201, response.text
    return response.json()


async def _rows(world, template_id, **params):
    response = await world.client.get(f"/api/v1/accounting/templates/{template_id}/rows", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _ids(template):
    return {column["name"]: column["id"] for column in template["columns"]}


# ---------------------------------------------------------------- templates

@needs_db
async def test_a_template_needs_an_active_merchant_and_unique_names(world):
    created = await _create(world)
    ids = _ids(created)
    assert created["merchant"]["name"] == "Amazon Egypt"
    assert [column["name"] for column in created["columns"]] == ["Order Date", "SKU", "Qty", "Unit Price", "Fees"]
    assert created["match_rules"] == [{"column": ids["SKU"], "attribute": "merchant_sku"}]
    assert created["calc_settings"]["quantity"] == ids["Qty"] and created["calc_settings"]["cost"] is None
    sku = next(column for column in created["columns"] if column["name"] == "SKU")
    assert (sku["data_type"], sku["required"], sku["nullable"]) == ("string", True, False)

    taken = await world.client.post("/api/v1/accounting/templates", json=_template(world, name="amazon SALES"))
    assert taken.status_code == 422 and taken.json()["detail"]["reason"] == "template_name_taken"
    closed = await world.client.post("/api/v1/accounting/templates", json=_template(world, name="Other", merchant_id=str(world.closed.id)))
    assert closed.status_code == 422 and closed.json()["detail"]["field"] == "merchant"
    no_merchant = await world.client.post("/api/v1/accounting/templates", json={k: v for k, v in _template(world, name="X").items() if k != "merchant_id"})
    assert no_merchant.status_code == 422
    twice = await world.client.post("/api/v1/accounting/templates", json=_template(world, name="Y", columns=[{"name": "SKU"}, {"name": "sku "}]))
    assert twice.status_code == 422 and twice.json()["detail"]["reason"] == "column_repeated"
    unknown = await world.client.post("/api/v1/accounting/templates", json=_template(world, name="Z", match_rules=[{"column": "nope", "attribute": "barcode"}]))
    assert unknown.status_code == 422 and unknown.json()["detail"]["reason"] == "unknown_column"


@needs_db
async def test_templates_are_listed_a_page_at_a_time(world):
    for number in range(5):
        await _create(world, name=f"Template {number}", merchant_id=str(world.noon.id if number % 2 else world.amazon.id))
    first = (await world.client.get("/api/v1/accounting/templates", params={"limit": 2})).json()
    assert first["total"] == 5 and len(first["items"]) == 2 and first["has_more"]
    assert first["items"][0]["name"] == "Template 4"  # most recently changed first
    by_merchant = (await world.client.get("/api/v1/accounting/templates", params={"search": "noon"})).json()
    assert by_merchant["total"] == 2


@needs_db
async def test_columns_can_be_read_from_a_sample_file(world):
    sample = "Order Date,SKU,created_datetime,Qty\n2026-12-01,A,2026-12-01 10:00,1\n"
    response = await world.client.post("/api/v1/accounting/columns/from-file", files={"file": ("sample.csv", sample.encode(), "text/csv")})
    assert response.status_code == 200
    assert [(c["name"], c["data_type"], c["default_value"]) for c in response.json()["columns"]] == [
        ("Order Date", "date", "today"), ("SKU", "string", None), ("created_datetime", "datetime", "now"), ("Qty", "integer", None)]
    bad = await world.client.post("/api/v1/accounting/columns/from-file", files={"file": ("sample.pdf", b"%PDF", "application/pdf")})
    assert bad.status_code == 422 and bad.json()["detail"]["reason"] == "file_type"


# ---------------------------------------------------------------- uploads and the sheet

@needs_db
async def test_an_upload_flags_rows_that_break_the_rules(world):
    template = await _create(world)
    ids = _ids(template)
    csv = "sku,Order Date,qty,unit price,Extra\nS26-BLK,,2,1999.5,x\nS26-BLK,2026-12-01,two,10,x\n,2026-12-01,1,10,x\n"
    summary = await _upload(world, template["id"], csv)
    assert (summary["imported"], summary["invalid_rows"]) == (3, 2)
    assert summary["missing_columns"] == ["Fees"] and summary["missing_required"] == [] and summary["extra_columns"] == ["Extra"]
    rows = await _rows(world, template["id"])
    assert rows["total"] == 3 and rows["invalid_total"] == 2
    first, second, third = rows["items"]
    assert first["cells"][ids["Order Date"]] == local_now().date().isoformat()  # empty date -> today
    assert ids["Fees"] not in first["cells"] and first["problems"] == {}  # optional column missing: fine
    assert second["problems"] == {ids["Qty"]: "invalid_integer"}
    assert third["problems"] == {ids["SKU"]: "value_required"}
    only_bad = await _rows(world, template["id"], only_invalid="true")
    assert [row["number"] for row in only_bad["items"]] == [2, 3]

    fixed = await world.client.patch(f"/api/v1/accounting/templates/{template['id']}/rows/{second['id']}", json={"cells": {ids["Qty"]: "2"}})
    assert fixed.status_code == 200 and fixed.json()["problems"] == {}

    # A required column missing from a file is reported on those rows.
    await world.client.patch(f"/api/v1/accounting/templates/{template['id']}/columns/{ids['Fees']}", json={"required": True})
    assert (await _rows(world, template["id"]))["items"][0]["problems"] == {ids["Fees"]: "missing_column"}


@needs_db
async def test_excel_uploads_keep_dates_and_numbers_as_text(world):
    template = await _create(world)
    ids = _ids(template)
    book = Workbook()
    sheet = book.active
    sheet.append(["Order Date", "SKU", "Qty", "Unit Price", "Fees"])
    sheet.append([datetime(2026, 12, 1), "S26-BLK", 3, 1999.99, None])
    sheet.append([datetime(2026, 12, 2, 9, 30), "S26-BLK", 1.0, 2000, 12.5])
    buffer = io.BytesIO()
    book.save(buffer)
    summary = await _upload(world, template["id"], buffer.getvalue(), name="sales.xlsx")
    assert summary["imported"] == 2 and summary["invalid_rows"] == 0
    first, second = (await _rows(world, template["id"]))["items"]
    assert [first["cells"][ids[name]] for name in ("Order Date", "Qty", "Unit Price", "Fees")] == ["2026-12-01", "3", "1999.99", ""]
    assert second["cells"][ids["Order Date"]] == "2026-12-02 09:30:00" and second["cells"][ids["Qty"]] == "1"


@needs_db
async def test_columns_can_be_added_changed_and_removed_from_the_sheet(world):
    template = await _create(world)
    ids = _ids(template)
    await _upload(world, template["id"], "Order Date,SKU,Qty,Unit Price\n2026-12-01,A,1,abc\n")
    assert (await _rows(world, template["id"]))["items"][0]["problems"] == {ids["Unit Price"]: "invalid_decimal"}
    changed = await world.client.patch(f"/api/v1/accounting/templates/{template['id']}/columns/{ids['Unit Price']}",
                                       json={"data_type": "string", "name": "Price", "position": 0})
    assert changed.status_code == 200 and changed.json()["columns"][0]["name"] == "Price"
    assert (await _rows(world, template["id"]))["items"][0]["problems"] == {}

    added = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/columns", json={"name": "Commission", "data_type": "decimal"})
    commission = _ids(added.json())["Commission"]
    assert (await _rows(world, template["id"]))["items"][0]["cells"][commission] == ""  # existing rows: an empty cell
    repeated = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/columns", json={"name": "commission"})
    assert repeated.status_code == 422

    removed = await world.client.delete(f"/api/v1/accounting/templates/{template['id']}/columns/{ids['SKU']}")
    assert removed.status_code == 200 and removed.json()["match_rules"] == []  # its matching rule went with it
    assert ids["SKU"] not in (await _rows(world, template["id"]))["items"][0]["cells"]

    row = (await world.client.post(f"/api/v1/accounting/templates/{template['id']}/rows")).json()
    assert row["number"] == 2 and row["cells"][ids["Order Date"]] == local_now().date().isoformat()
    deleted = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/rows/delete", json={"ids": [row["id"]]})
    assert deleted.json() == {"deleted": 1}


# ---------------------------------------------------------------- calc

async def _stock(world):
    """Galaxy S26 (Amazon SKU S26-BLK): 4 units opening stock at 1500, then 10 more at 1400."""
    product = (await _post(world, _payload(_variant(world.amazon.id, "S26-BLK", quantity=4, price="1500.00")))).json()["product"]
    prop = product["product_props"][0]["id"]
    response = await world.client.post(f"/api/v1/products/{product['id']}/props/{prop}/stock-in",
                                       json={"merchant_id": str(world.amazon.id), "quantity": 10, "unit_price": "1400.00"})
    assert response.status_code == 201, response.text
    return product


@needs_db
async def test_calc_takes_cost_from_stock_in_oldest_first(world):
    product = await _stock(world)
    await _post(world, _payload(_variant(world.noon.id, "MINI-1"), name="Galaxy Mini"))  # same brand, another product
    template = await _create(world)
    csv = (
        "Order Date,SKU,Qty,Unit Price,Fees\n"
        "2026-12-01,S26-BLK,3,2000,50\n"      # 2 left at 1500 after the row below, then 1 at 1400
        "2026-11-30,s26-blk ,2,2100,\n"        # earliest: 2 at 1500 (case and spaces ignored)
        "2026-12-02,UNKNOWN,1,10,\n"           # matches no product
        "2026-12-03,S26-BLK,many,10,\n"        # breaks the Qty rule
        "2026-12-05,S26-BLK,15,1800,\n"        # 9 left at 1400, 6 beyond our stock: estimated at 1400
        "2026-12-06,S26-BLK,-1,2000,\n"        # a return: at the average cost so far
    )
    await _upload(world, template["id"], csv)
    result = (await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc")).json()
    cost = Decimal(2 * 1500) + Decimal(2 * 1500 + 1400) + Decimal(15 * 1400)
    refund = -(cost / 20)
    revenue = Decimal(4200 + 6000 + 27000 - 2000)
    [item] = result["products"]
    assert item["product_id"] == product["id"] and item["variants"] == ["أسود"]
    assert (item["rows"], item["units"], item["estimated_units"]) == (4, 19, 6)
    assert Decimal(item["revenue"]) == revenue and Decimal(item["fees"]) == 50
    assert Decimal(item["cost"]) == (cost + refund).quantize(Decimal("0.01"))
    assert Decimal(item["profit"]) == (revenue - cost - refund - 50).quantize(Decimal("0.01"))
    assert result["totals"]["rows_used"] == 4 and result["totals"]["profit"] == item["profit"]
    assert result["excluded"] | {"rows": None} == {"invalid_rows": 1, "unmatched_rows": 1, "empty_rows": 0, "ambiguous_rows": 0, "undated_rows": 0,
                                                   "other_rows": 0, "total": 2, "rows": None}
    assert {(row["number"], row["reason"]) for row in result["excluded"]["rows"]} == {(3, "unmatched"), (4, "invalid_row")}

    # Calc never touches stock
    stock = (await world.client.get("/api/v1/admin/receipts", params={"product_prop_id": product["product_props"][0]["id"], "open_only": "true"})).json()
    assert sum(row["remaining_quantity"] for row in stock["items"]) == 14


@needs_db
async def test_calc_with_cost_from_the_file_and_several_matching_rules(world):
    await _stock(world)
    await _post(world, _payload(_variant(world.noon.id, "MINI-1"), name="Galaxy Mini"))
    columns = [{"key": "name", "name": "Item"}, {"key": "brand", "name": "Brand"}, {"key": "total", "name": "Total", "data_type": "decimal"},
               {"key": "cost", "name": "Cost", "data_type": "decimal"}, {"key": "qty", "name": "Qty", "data_type": "integer"}]
    template = await _create(world, name="By name", columns=columns,
                             match_rules=[{"column": "name", "attribute": "product_name"}, {"column": "brand", "attribute": "brand"}],
                             calc_settings={"cost_source": "file", "quantity": "qty", "revenue": "total", "revenue_mode": "total",
                                            "cost": "cost", "cost_mode": "unit"})
    await _upload(world, template["id"], "Item,Brand,Total,Cost,Qty\nGalaxy S26,SAMSUNG,5000,1000,2\nGalaxy S26,Apple,10,1,1\nGalaxy Mini,Samsung,900,,1\n")
    result = (await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc")).json()
    [item] = result["products"]
    assert (item["name"], item["revenue"], item["cost"], item["profit"], item["margin"]) == ("Galaxy S26", "5000.00", "2000.00", "3000.00", "60.00")
    assert result["excluded"]["unmatched_rows"] == 1 and result["excluded"]["other_rows"] == 1  # wrong brand; cost missing

    # A rule on the brand alone matches both products: those rows are ambiguous
    ids = _ids(template)
    await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={"match_rules": [{"column": ids["Brand"], "attribute": "brand"}]})
    result = (await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc")).json()
    assert result["products"] == [] and result["excluded"]["ambiguous_rows"] == 2


@needs_db
async def test_calc_explains_missing_settings(world):
    template = await _create(world, match_rules=[])
    response = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc")
    assert response.status_code == 422 and response.json()["detail"]["reason"] == "no_match_rules"
    ids = _ids(template)
    await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={
        "match_rules": [{"column": ids["SKU"], "attribute": "barcode"}], "calc_settings": {"cost_source": "file", "revenue": ids["Unit Price"]}})
    response = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc")
    assert response.json()["detail"]["reason"] == "no_cost_column"


# ---------------------------------------------------------------- downloads and access

@needs_db
async def test_downloads_are_excel_files_and_never_formulas(world):
    await _stock(world)
    template = await _create(world)
    await _upload(world, template["id"], "Order Date,SKU,Qty,Unit Price\n2026-12-01,S26-BLK,2,2000\n2026-12-01,=HYPERLINK(\"x\"),bad,1\n")
    sheet = await world.client.get(f"/api/v1/accounting/templates/{template['id']}/export.xlsx")
    assert sheet.status_code == 200 and sheet.headers["content-type"].startswith("application/vnd.openxmlformats")
    book = load_workbook(io.BytesIO(sheet.content))
    rows = list(book.active.iter_rows(values_only=True))
    assert rows[0] == ("Order Date", "SKU", "Qty", "Unit Price", "Fees")
    assert rows[1][:4] == (datetime(2026, 12, 1), "S26-BLK", 2, 2000)
    cell = book.active["B3"]
    assert cell.value == '=HYPERLINK("x")' and cell.data_type == "s"
    assert book.active["C3"].comment.text == "Not a whole number." and book.active["C3"].fill.fgColor.rgb.endswith("FDE2E1")

    calc = await world.client.get(f"/api/v1/accounting/templates/{template['id']}/calc.xlsx", params={"lang": "ar"})
    assert calc.status_code == 200
    names = load_workbook(io.BytesIO(calc.content)).sheetnames
    assert names == ["الملخص", "الربح لكل منتج", "لكل SKU", "صفوف متحسبتش"]


@needs_db
async def test_excel_uploads_and_arabic_download_go_through_the_compiled_kernel(world):
    """An .xlsx laid out as Excel saves it (shared strings, a date style, a number style) is read by the compiled
    scan; the sheet download comes back typed, frozen and with Arabic notes on the red cells."""
    from tests.test_speedups import _xlsx

    template = await _create(world)
    ids = _ids(template)
    shared = ["<si><t>Order Date</t></si>", "<si><t>SKU</t></si>", "<si><t>Qty</t></si>", "<si><t>Unit Price</t></si>", "<si><t>S26-BLK</t></si>"]
    rows = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c></row>'
            '<row r="2"><c r="A2" s="1"><v>46357</v></c><c r="B2" t="s"><v>4</v></c><c r="C2"><v>2</v></c><c r="D2" s="3"><v>1999.5</v></c></row>'
            '<row r="3"><c r="A3" s="1"/><c r="B3" t="s"><v>4</v></c><c r="C3"><v>1.5</v></c></row>')
    summary = await _upload(world, template["id"], _xlsx(rows, shared), name="sales.xlsx")
    assert (summary["imported"], summary["invalid_rows"], summary["missing_required"]) == (2, 1, [])
    first, second = (await _rows(world, template["id"]))["items"]
    assert first["cells"][ids["Order Date"]] == "2026-12-01" and first["cells"][ids["Unit Price"]] == "1999.5" and first["problems"] == {}
    assert second["cells"][ids["Order Date"]] == local_now().date().isoformat()  # an empty date cell gets today (the default)
    assert second["problems"] == {ids["Qty"]: "invalid_integer"}

    sheet = await world.client.get(f"/api/v1/accounting/templates/{template['id']}/export.xlsx", params={"lang": "ar"})
    book = load_workbook(io.BytesIO(sheet.content))
    page = book.active
    assert page.freeze_panes == "A2" and page.sheet_view.rightToLeft and page["A2"].value == datetime(2026, 12, 1)
    assert page["A2"].number_format == "yyyy-mm-dd"
    assert page["D2"].value == 1999.5 and page["C2"].value == 2 and page["C3"].value == "1.5"
    assert page["C3"].comment.text == "مش رقم صحيح." and page["C3"].fill.fgColor.rgb.endswith("FDE2E1")


@needs_db
async def test_only_admin_and_dev_use_accounting(world):
    world.user.role = "moderator"
    response = await world.client.get("/api/v1/accounting/templates")
    assert response.status_code == 403
    world.user.role = "admin"
    missing = await world.client.get(f"/api/v1/accounting/templates/{uuid4()}")
    assert missing.status_code == 404
