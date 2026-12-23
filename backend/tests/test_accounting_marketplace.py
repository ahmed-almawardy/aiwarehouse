# ruff: noqa: F811  (the imported `world` fixture is used as a parameter)
"""Accounting with a marketplace's own report: Amazon's transactions file as it is downloaded (notes above the header,
UTC times, one signed column per fee), calculated like the monthly sheet it replaces: sales, fees, net sales, purchase,
commission, tax and profit per product. Also refunds, charges and transfers, one month, typed purchase prices, linking
the file's SKUs to variants, and uploading a report twice.

Needs PostgreSQL (``TEST_DATABASE_URL``) except the first tests. Order numbers, SKUs and titles are made up.
"""
import io
import random
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, update

from app.models.accounting import AccountingPurchasePrice, AccountingTemplate
from app.models.entities import ProductProp, ProductPropsMerchantsSku
from app.services import accounting_calc as calc_service
from app.services.accounting_files import read_table
from app.services.accounting_values import (
    local_now,
    parse_date,
    parse_datetime,
    suggest_column,
    suggest_from_values,
)
from tests.test_accounting import _ids, _rows, _upload
from tests.test_add_inventory import _payload, _post, _variant, needs_db, world  # noqa: F401  (fixture)

NOTES = [
    "Includes Amazon Marketplace, Fulfillment by Amazon (FBA), and Amazon Webstore transactions",
    "All amounts in local currency, unless specified", "Definitions:", "date/time: posted date/time of the transaction",
    "Selling fees: Includes variable closing fees and referral fees.",
    'Other: Includes non-order transaction amounts. For more details, see the "Type" and "Description" columns for each order ID.',
]
HEADER = ["date/time", "settlement id", "type", "order id", "sku", "description", "quantity", "marketplace", "fulfillment", "order city",
          "order state", "order postal", "product sales", "shipping credits", "promotional rebates", "selling fees", "fba fees",
          "other transaction fees", "other", "total", "Transaction Status", "Transaction Release Date"]
FEES = ["shipping credits", "promotional rebates", "selling fees", "fba fees", "other transaction fees", "other"]
# (when, sku, title, product sales, shipping credits, rebates, selling fees, fba fees, other transaction fees, other, total)
SALES = [
    ("31 Oct 2026 10:02:03 PM UTC", "AA-RED-01", 'Phone Stand 12" Foldable', "200", "6.67", "-6.67", "-29.64", "-23.37", "0", "0", "146.99"),
    ("31 Oct 2026 10:15:59 PM UTC", "AA-MUG-01", "Mug Shelf, Under Cabinet", "88", "0", "0", "-13.04", "-23.37", "0", "0", "51.59"),
    ("31 Oct 2026 10:22:47 PM UTC", "Grey: AA-DRAWER", "Drawer Organizer", "320", "0", "0", "-47.42", "-28.5", "0", "0", "244.08"),
    ("31 Oct 2026 10:28:33 PM UTC", "AA-RED-02", 'Phone Stand 12" Foldable', "180", "4", "-4", "-30.78", "-26.34", "0", "2.4", "125.28"),
    ("31 Oct 2026 11:21:38 PM UTC", "AA-BOX-01", "Tissue Box", "280", "8.75", "-8.75", "-41.5", "-28.23", "0", "6", "216.27"),
    ("31 Oct 2026 11:34:45 PM UTC", "AA-RED-02", 'Phone Stand 12" Foldable', "200", "6.67", "-6.67", "-34.2", "-27.94", "0", "4", "141.86"),
]


def _line(when, kind, sku, title, quantity, amounts, *, order="1", status="Released"):
    return [when, "281", kind, order, sku, title, quantity, "amazon.eg", "Amazon", "Cairo", "القاهره", "", *amounts, status, ""]


def _report(lines) -> str:
    def quoted(value):
        return '"' + str(value).replace('"', '""') + '"'
    return "\ufeff" + "\r\n".join([*(quoted(note) for note in NOTES), *(",".join(quoted(value) for value in line) for line in [HEADER, *lines])]) + "\r\n"


REPORT = _report([_line(when, "Order", sku, title, "1", amounts, order=str(number)) for number, (when, sku, title, *amounts) in enumerate(SALES)])


# ---------------------------------------------------------------- values and files (no database)

def test_times_of_a_report_are_kept_in_local_time():
    assert parse_datetime("31 Oct 2026 10:02:03 PM UTC") == datetime(2026, 11, 1, 0, 2, 3)  # Cairo: UTC+2 in winter
    assert parse_datetime("31 Oct 2026 9:59:59 PM UTC") == datetime(2026, 10, 31, 23, 59, 59)
    assert parse_datetime("1 Aug 2026 10:00:00 PM UTC") == datetime(2026, 8, 2, 1)  # and UTC+3 in summer
    assert parse_datetime("2026-10-31T22:02:03Z") == parse_datetime("Oct 31, 2026 3:02:03 PM PDT") == datetime(2026, 11, 1, 0, 2, 3)
    assert parse_datetime("31 أكتوبر 2026 10:02:03 م UTC") == datetime(2026, 11, 1, 0, 2, 3)
    assert parse_date("31 Oct 2026 10:02:03 PM UTC") == date(2026, 11, 1) and parse_date("1 Nov 2026") == date(2026, 11, 1)
    assert parse_datetime("2026-10-31 22:02:03") == datetime(2026, 10, 31, 22, 2, 3)  # no zone: as it is
    for wrong in ("31 Feb 2026", "1 Nov 2026 13:05 PM", "1 Nov 2026 10:02 XYZ", "1 Nov 26", "may 2026"):
        with pytest.raises(ValueError):
            parse_datetime(wrong)


def test_the_header_of_a_report_is_found_under_its_notes():
    headers, body = read_table("report.csv", REPORT.encode())
    assert headers == HEADER and len(body) == 6
    assert body[0][5] == 'Phone Stand 12" Foldable' and body[1][5] == "Mug Shelf, Under Cabinet"  # quotes and commas inside a title
    # The names of the sheet's columns find it whatever stands above.
    title = "January\nSKU,Qty,Price\nA,1,5\n"
    assert read_table("x.csv", title.encode(), ["SKU", "Qty", "Price"]) == (["SKU", "Qty", "Price"], [["A", "1", "5"]])
    # A plain file starts with its header, even when one cell of it is empty or rows are wider.
    assert read_table("x.csv", b"SKU,,Qty\nA,b,1\n")[0] == ["SKU", "Column 2", "Qty"]
    assert read_table("x.csv", b"SKU,Qty\nA,1,extra\n") == (["SKU", "Qty", "Column 3"], [["A", "1", "extra"]])


@pytest.mark.parametrize("data", [
    'SKU;Title;Price\nA;"Cable; 1,5 m";1,5\nB;Mug;2,5\n', 'SKU\tTitle\tPrice\nA\t"Cable; 1,5 m"\t1,5\nB\tMug\t2,5\n',
    'SKU|Title|Price\nA|"Cable; 1,5 m"|1,5\nB|Mug|2,5\n', 'SKU,Title,Price\nA,"Cable; 1,5 m","1,5"\nB,Mug,"2,5"\n',
])
def test_csv_separators_are_recognised(data):
    assert read_table("x.csv", data.encode()) == (["SKU", "Title", "Price"], [["A", "Cable; 1,5 m", "1,5"], ["B", "Mug", "2,5"]])


def test_column_types_come_from_the_name_then_the_values():
    assert suggest_column("date/time") == ("datetime", "now") and suggest_column("Purchase date") == ("date", "today")
    assert suggest_column("OrderDate") == ("date", "today") and suggest_column("LastUpdate") == ("string", None)
    assert suggest_from_values("quantity", ["1", "2"]) == ("integer", None) and suggest_from_values("Qty", ["1.5"]) == ("decimal", None)
    assert suggest_from_values("product sales", ["200", "1,599.50"]) == ("decimal", None)
    # Whole numbers so far, but a price: 15.5 may come next. And a total of units is a quantity.
    assert suggest_from_values("Unit Price", ["10"]) == suggest_from_values("سعر الوحدة", ["10"]) == ("decimal", None)
    assert suggest_from_values("Total units", ["10"]) == ("integer", None)
    assert suggest_from_values("المبيعات", ["٢٠٠"]) == ("decimal", None) and suggest_from_values("الكمية", ["٣"]) == ("integer", None)
    for code in ("order id", "SKU", "settlement-id", "postal code", "Order Number", "رقم الطلب"):
        assert suggest_from_values(code, ["12345678901"]) == ("string", None), code
    assert suggest_from_values("Rating", ["5", "4"]) == ("string", None)  # plain numbers under no known name stay text
    assert suggest_from_values("Release Date", ["2026 4:52 PM", "soon"]) == ("string", None)  # called a date, holds none
    assert suggest_from_values("Release Date", ["2026-11-01", None]) == ("date", None)  # empty in places: no date is made up
    assert suggest_from_values("Order Date", ["2026-11-01"]) == ("date", "today")


def test_rounded_amounts_always_add_up():
    """Whatever the numbers, the variants of a product add up to it, and every row's own arithmetic holds."""
    rng = random.Random(4)
    for _ in range(3000):
        rates = SimpleNamespace(commission=Decimal(rng.choice(["0", "10", "2.75", "33.3333"])), tax=Decimal(rng.choice(["0", "14", "0.5"])))
        parts = [{"revenue": Decimal(rng.randint(-50000, 900000)) / 1000, "fees": Decimal(rng.randint(-9000, 90000)) / 1000,
                  "cost": Decimal(rng.randint(0, 700000)) / 1000} for _ in range(rng.randint(1, 7))]
        whole = calc_service._amounts(*(sum(part[key] for part in parts) for key in ("revenue", "fees", "cost")), rates)
        shares = [calc_service._amounts(part["revenue"], part["fees"], part["cost"], rates) for part in parts]
        calc_service._settle(whole, shares)
        rows = [calc_service._figures(amounts, Decimal(1), Decimal(0), 1) for amounts in (whole, *shares)]
        for key in ("revenue", "fees", "net_sales", "commission", "tax", "net_after", "cost", "profit"):
            assert sum(Decimal(row[key]) for row in rows[1:]) == Decimal(rows[0][key]), key
        for row in rows:
            value = {key: Decimal(number) for key, number in row.items() if isinstance(number, str)}
            assert value["net_sales"] == value["revenue"] - value["fees"]
            assert value["net_after"] == value["net_sales"] - value["commission"] - value["tax"]
            assert value["profit"] == value["net_after"] - value["cost"]
        assert abs(whole["commission"] - (whole["revenue"] - whole["fees"]) * rates.commission / 100) <= Decimal("0.005")
        assert abs(whole["tax"] - (whole["revenue"] - whole["cost"]) * rates.tax / 100) <= Decimal("0.005")


# ---------------------------------------------------------------- helpers

async def _products(world):
    """A phone stand with two variants, and three products of one variant: the SKUs of SALES."""
    async def one(name, *variants):
        response = await _post(world, _payload(*variants, name=name, name_ar=f"{name} ع", brand="", category="Home"))
        assert response.status_code == 201, response.text
        return response.json()["product"]
    stand = await one("Phone Stand", _variant(world.amazon.id, "AA-RED-01", color_name="Red", quantity=0, price="999"),
                      _variant(world.amazon.id, "AA-RED-02", color_name="Blue", quantity=0, price="999"))
    return SimpleNamespace(stand=stand, mug=await one("Mug Shelf", _variant(world.amazon.id, "AA-MUG-01", quantity=0)),
                           drawer=await one("Drawer Organizer", _variant(world.amazon.id, "Grey: AA-DRAWER", quantity=0)),
                           box=await one("Tissue Box", _variant(world.amazon.id, "AA-BOX-01", quantity=0)))


def _props(product) -> list[str]:
    return [prop["id"] for prop in product["product_props"]]


async def _amazon_template(world, **calc):
    """A template made from the report itself: the columns offered ticked, the fees signed, SKU = any merchant's SKU."""
    response = await world.client.post("/api/v1/accounting/columns/from-file", files={"file": ("report.csv", REPORT.encode(), "text/csv")})
    columns = [{"key": column["name"], **{key: column[key] for key in ("name", "data_type", "required", "nullable", "default_value")}}
               for column in response.json()["columns"] if column["selected"]]
    settings = {"quantity": "quantity", "revenue": "product sales", "revenue_mode": "total", "fees": FEES, "fees_mode": "signed",
                "date": "date/time", "type": "type", "total": "total", **calc}
    created = await world.client.post("/api/v1/accounting/templates", json={
        "name": "Amazon transactions", "merchant_id": str(world.amazon.id), "columns": columns,
        "match_rules": [{"column": "sku", "attribute": "any_sku"}], "calc_settings": settings})
    assert created.status_code == 201, created.text
    return created.json()


async def _calc(world, template, **params):
    response = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def _price(world, props, price, month=None):
    response = await world.client.post("/api/v1/accounting/purchase-prices", json={"prop_ids": props, "price": price, "month": month})
    assert response.status_code == 204, response.text


@needs_db
async def test_a_product_with_only_refunds_shows_a_loss_and_no_margin(world):
    products = await _products(world)
    template = await _amazon_template(world)
    await _upload(world, template["id"], _report([
        _line("5 Nov 2026 9:00:00 AM UTC", "Refund", "AA-MUG-01", "Mug", "1", ["-200", "0", "0", "24", "0", "0", "0", "-176"])]))
    await _price(world, _props(products.mug), "50")
    [item] = (await _calc(world, template))["products"]
    assert (item["units"], item["cost"], item["unit_cost"], item["profit"]) == (-1, "-50.00", "50.00", "-126.00")
    assert item["margin"] is None and item["profit_rate"] is None  # a share of an amount below zero says nothing


@needs_db
async def test_rows_are_matched_by_descriptions_in_either_language(world):
    products = await _products(world)
    template = await _amazon_template(world)
    ids = _ids(template)
    await _upload(world, template["id"], _report([
        _line("5 Nov 2026 9:00:00 AM UTC", "Order", "x", title, "1", ["200", *["0"] * 6, "200"], order=title) for title in ("128 GB", "128 GB عربي")]))
    rule = {"match_rules": [{"column": ids["description"], "attribute": "variant_description"}]}
    assert (await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json=rule)).status_code == 200
    assert (await _calc(world, template))["excluded"]["ambiguous_rows"] == 2  # every variant of these tests has that description
    async with world.factory() as db:
        await db.execute(update(ProductProp).where(ProductProp.product_id != products.mug["id"]).values(description_en="other", description_ar="غير"))
        await db.commit()
    result = await _calc(world, template)
    assert [(item["name"], item["rows"]) for item in result["products"]] == [("Mug Shelf", 2)] and result["can_link"] is False


def _by_name(result):
    return {item["name"]: item for item in result["products"]}


# ---------------------------------------------------------------- the report, from the file to the profit

@needs_db
async def test_the_columns_of_a_report_are_offered_with_the_useful_ones_ticked(world):
    response = await world.client.post("/api/v1/accounting/columns/from-file", files={"file": ("report.csv", REPORT.encode(), "text/csv")})
    assert response.status_code == 200 and response.json()["rows"] == 6
    columns = {column["name"]: column for column in response.json()["columns"]}
    assert list(columns) == HEADER
    assert [name for name in HEADER if not columns[name]["selected"]] == [
        "marketplace", "fulfillment", "order city", "order state", "order postal", "Transaction Status", "Transaction Release Date"]
    assert columns["quantity"]["data_type"] == "integer" and columns["date/time"]["data_type"] == "datetime"
    assert all(columns[name]["data_type"] == "decimal" for name in ("product sales", "total", *FEES))
    assert all(columns[name]["data_type"] == "string" for name in ("settlement id", "order id", "sku", "type", "description"))
    assert [name for name in HEADER if columns[name]["negative"]] == ["promotional rebates", "selling fees", "fba fees"]
    assert columns["sku"]["samples"] == ["AA-RED-01", "AA-MUG-01", "Grey: AA-DRAWER"]


@needs_db
async def test_a_report_adds_up_to_what_amazon_pays(world):
    products = await _products(world)
    template = await _amazon_template(world)
    summary = await _upload(world, template["id"], REPORT, name="report.csv")
    assert (summary["imported"], summary["skipped"], summary["invalid_rows"], summary["missing_columns"]) == (6, 0, 0, [])
    first = (await _rows(world, template["id"]))["items"][0]
    assert first["cells"][_ids(template)["date/time"]] == "2026-11-01 00:02:03" and first["problems"] == {}

    for product, price in ((products.stand, "53"), (products.mug, "20.50"), (products.drawer, "100"), (products.box, "77.77")):
        await _price(world, _props(product), price)
    result = await _calc(world, template)
    totals = result["totals"]
    assert (totals["rows_used"], totals["units"], totals["revenue"], totals["fees"], totals["net_sales"]) == (6, 6, "1268.00", "341.93", "926.07")
    assert result["file_total"] == {"name": "total", "amount": "926.07", "difference": "0.00"}  # Amazon's own total, to the piaster
    assert {item["name"]: item["amount"] for item in result["fee_columns"]} == {
        "shipping credits": "-26.09", "promotional rebates": "26.09", "selling fees": "196.58", "fba fees": "157.75",
        "other transaction fees": "0.00", "other": "-12.40"}
    assert result["months"] == [{"month": "2026-11", "rows": 6}]  # 31 October 10 pm UTC is 1 November in Cairo
    assert totals["cost"] == str(Decimal(53 * 3) + Decimal("20.50") + 100 + Decimal("77.77"))
    assert totals["profit"] == str(Decimal("926.07") - Decimal(totals["cost"])) and totals["commission"] == totals["tax"] == "0.00"

    stand = _by_name(result)["Phone Stand"]
    assert (stand["category"], stand["skus"], stand["units"], stand["revenue"]) == ("Home", ["AA-RED-02", "AA-RED-01"], 3, "580.00")
    assert (stand["unit_cost"], stand["cost"], stand["price_source"], stand["price_check"]) == ("53.00", "159.00", "typed", None)
    assert [(line["variant"], line["units"], line["revenue"], line["prop_ids"]) for line in stand["lines"]] == [
        ("Blue", 2, "380.00", [_props(products.stand)[1]]), ("Red", 1, "200.00", [_props(products.stand)[0]])]
    assert result["unlinked"] == [] and result["charges"] == [] and result["excluded"]["total"] == 0

    # A price of its own for one of the two: the product shows an average, which cannot be typed over.
    await _price(world, [_props(products.stand)[0]], "60")
    stand = _by_name(await _calc(world, template))["Phone Stand"]
    assert (stand["unit_cost"], stand["price_locked"], stand["cost"]) == ("55.33", "skus", "166.00")
    assert [(line["unit_cost"], line["price_locked"]) for line in stand["lines"]] == [("53.00", None), ("60.00", None)]


@needs_db
async def test_the_row_of_the_monthly_sheet(world):
    """20 cables of one product under four SKUs, 4,000 in all, bought at 53: commission 10% of the net sales, tax 14% of
    the sales less the purchase; the sheet says 400, 412, 3,188 and a profit of 2,128 (200.8% of the purchase)."""
    colors = ("Black", "White", "Red", "Blue")
    response = await _post(world, _payload(*(_variant(world.amazon.id, f"CABLE-{color}", color_name=color, quantity=0) for color in colors),
                                           name="Silicone cable", category="Mobile accessories"))
    template = await _amazon_template(world, commission=10, tax=14)
    await _upload(world, template["id"], _report([
        _line("2 Nov 2026 9:00:00 AM UTC", "Order", f"CABLE-{color}", "Silicone cable", "5", ["1000", *["0"] * 6, "1000"], order=color) for color in colors]))
    await _price(world, _props(response.json()["product"]), "53")
    result = await _calc(world, template, month="2026-11")
    [item] = result["products"]
    assert item["skus"] == [f"CABLE-{color}" for color in colors] and item["category"] == "Mobile accessories"
    assert (item["units"], item["revenue"], item["unit_cost"], item["cost"]) == (20, "4000.00", "53.00", "1060.00")
    assert (item["net_sales"], item["commission"], item["tax"], item["net_after"]) == ("4000.00", "400.00", "411.60", "3188.40")
    assert (item["profit"], item["profit_rate"]) == ("2128.40", "200.79")
    assert [(line["cost"], line["commission"], line["tax"], line["profit"]) for line in item["lines"]] == [("265.00", "100.00", "102.90", "532.10")] * 4
    assert all(result["totals"][key] == item[key] for key in ("units", "revenue", "cost", "net_sales", "commission", "tax", "net_after", "profit", "profit_rate"))


@needs_db
async def test_the_fees_lower_the_commission_not_the_tax(world):
    """The sheet's formulas with fees in them: commission = net sales x 10%, tax = (sales - purchase) x 14%."""
    response = await _post(world, _payload(_variant(world.amazon.id, "CABLE-T", color_name="Black", quantity=0),
                                           _variant(world.amazon.id, "CABLE-K", color_name="White", quantity=0), name="Silicone cable", category="Mobile accessories"))
    template = await _amazon_template(world, commission=10, tax=14)
    await _upload(world, template["id"], _report([
        _line("31 Oct 2026 10:28:33 PM UTC", "Order", "CABLE-T", "Silicone cable", "1", ["180", "4", "-4", "-30.78", "-26.34", "0", "2.4", "125.28"], order="1"),
        _line("31 Oct 2026 11:34:45 PM UTC", "Order", "CABLE-K", "Silicone cable", "1", ["200", "6.67", "-6.67", "-34.2", "-27.94", "0", "4", "141.86"], order="2")]))
    await _price(world, _props(response.json()["product"]), "53")
    [item] = (await _calc(world, template, month="2026-11"))["products"]
    assert (item["units"], item["revenue"], item["cost"], item["fees"], item["net_sales"]) == (2, "380.00", "106.00", "112.86", "267.14")
    assert (item["commission"], item["tax"], item["net_after"]) == ("26.71", "38.36", "202.07")  # 14% of 380 - 106
    assert (item["profit"], item["profit_rate"]) == ("96.07", "90.63")


@needs_db
async def test_refunds_charges_and_transfers(world):
    products = await _products(world)
    template = await _amazon_template(world)
    empty = ["0"] * 6
    await _upload(world, template["id"], _report([
        _line("2 Nov 2026 9:00:00 AM UTC", "Order", "AA-RED-01", "Phone Stand", "3", ["600", "0", "0", "-90", "-60", "0", "0", "450"]),
        # A refund gives back the price and most of the selling fee; a refund of an amount only touches no unit.
        _line("5 Nov 2026 9:00:00 AM UTC", "Refund", "AA-RED-01", "Phone Stand", "1", ["-200", "0", "0", "24", "0", "0", "0", "-176"]),
        _line("6 Nov 2026 9:00:00 AM UTC", "Refund", "AA-RED-01", "Phone Stand", "1", ["0", "0", "0", "-5", "0", "0", "0", "-5"]),
        _line("7 Nov 2026 9:00:00 AM UTC", "Adjustment", "AA-RED-01", "FBA Inventory Reimbursement", "1", ["0", "0", "0", "0", "0", "0", "80", "80"]),
        # No SKU, no sale: the account's own charges, and the money sent to the bank.
        _line("8 Nov 2026 9:00:00 AM UTC", "Service Fee", "", "Cost of Advertising", "", [*empty[:5], "0", "-120.5", "-120.5"]),
        _line("8 Nov 2026 9:00:00 AM UTC", "FBA Inventory Fee", "", "FBA storage fee", "", [*empty[:5], "0", "-30", "-30"]),
        _line("9 Nov 2026 9:00:00 AM UTC", "Service Fee", "", "Cost of Advertising", "", [*empty[:5], "0", "-9.5", "-9.5"]),
        _line("10 Nov 2026 9:00:00 AM UTC", "Transfer", "", "To your account ending with: 123", "", [*empty, "-189", "-189"]),
        # A sale without a SKU cannot be anyone's: said, with its row number.
        _line("11 Nov 2026 9:00:00 AM UTC", "Order", "", "A lamp", "1", ["90", *["0"] * 6, "90"]),
    ]))
    await _price(world, _props(products.stand), "53")
    result = await _calc(world, template)
    [item] = result["products"]
    assert (item["rows"], item["units"], item["revenue"], item["cost"]) == (4, 2, "400.00", "106.00")
    assert (item["fees"], item["net_sales"], item["profit"]) == ("51.00", "349.00", "243.00")  # 150 - 24 + 5 - 80
    assert result["file_total"]["difference"] == "0.00"
    assert [(charge["label"], charge["rows"], charge["amount"]) for charge in result["charges"]] == [
        ("Cost of Advertising", 2, "130.00"), ("FBA storage fee", 1, "30.00")]
    assert (result["charges_total"], result["profit_after_charges"]) == ("160.00", "83.00")
    assert result["transfers"] == {"rows": 1, "amount": "-189.00"}  # shown, never counted
    assert (result["excluded"]["empty_rows"], result["excluded"]["total"], result["item_column"]) == (1, 1, "sku")
    assert result["excluded"]["rows"] == [{"number": 9, "reason": "no_item"}] and result["unlinked"] == []


@needs_db
async def test_one_month_at_a_time_and_the_oldest_stock_first(world):
    """4 units at 1500 then 10 at 1400 (Stock In). October's 3 sales use three of the old ones: November's cost is one
    at 1500 and the rest at 1400, whether October is on the page or not."""
    from tests.test_accounting import _stock

    await _stock(world)
    template = await _amazon_template(world)
    amounts = ["2000", *["0"] * 6, "2000"]
    await _upload(world, template["id"], _report([
        _line("3 Nov 2026 9:00:00 AM UTC", "Order", "S26-BLK", "Galaxy", "2", ["4000", *["0"] * 6, "4000"], order="3"),
        _line("20 Oct 2026 9:00:00 AM UTC", "Order", "S26-BLK", "Galaxy", "3", ["6000", *["0"] * 6, "6000"], order="1"),
        _line("30 Nov 2026 10:30:00 PM UTC", "Order", "S26-BLK", "Galaxy", "1", amounts, order="4"),  # 1 December in Cairo
        _line("", "Order", "S26-BLK", "Galaxy", "1", amounts, order="5"),
    ]))
    rows = (await _rows(world, template["id"]))["items"]
    ids = _ids(template)
    await world.client.patch(f"/api/v1/accounting/templates/{template['id']}/rows/{rows[3]['id']}", json={"cells": {ids["date/time"]: ""}})

    every = await _calc(world, template)
    assert [(entry["month"], entry["rows"]) for entry in every["months"]] == [("2026-12", 1), ("2026-11", 1), ("2026-10", 1)]
    assert (every["totals"]["units"], every["totals"]["cost"]) == (7, str(Decimal(4 * 1500 + 3 * 1400).quantize(Decimal("0.01"))))
    october, november, december = [await _calc(world, template, month=month) for month in ("2026-10", "2026-11", "2026-12")]
    assert [(result["totals"]["units"], result["totals"]["cost"]) for result in (october, november, december)] == [
        (3, "4500.00"), (2, "2900.00"), (1, "1400.00")]
    assert november["month"] == "2026-11" and november["excluded"]["undated_rows"] == 1  # its month is not known: said, not guessed
    assert november["months"] == every["months"]
    nothing = await _calc(world, template, month="2025-01")
    assert nothing["products"] == [] and nothing["totals"]["profit"] == "0.00" and nothing["totals"]["margin"] is None

    for bad in ("2026-13", "2026-1", "november"):
        assert (await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc", params={"month": bad})).status_code == 422
    await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={"calc_settings": {**template["calc_settings"], "date": None}})
    undated = await world.client.post(f"/api/v1/accounting/templates/{template['id']}/calc", params={"month": "2026-11"})
    assert undated.status_code == 422 and undated.json()["detail"]["reason"] == "no_date_column"


# ---------------------------------------------------------------- purchase prices

@needs_db
async def test_a_typed_price_never_changes_the_months_before_it(world):
    products = await _products(world)
    template = await _amazon_template(world)
    amounts = ["200", *["0"] * 6, "200"]
    await _upload(world, template["id"], _report([
        _line(f"5 {month} 2026 9:00:00 AM UTC", "Order", "AA-MUG-01", "Mug", "1", amounts, order=month) for month in ("Oct", "Nov", "Dec")]))
    mug = _props(products.mug)

    async def costs():
        return [(item["products"][0]["cost"], item["products"][0]["price_source"], item["products"][0]["price_check"])
                for item in [await _calc(world, template, month=month) for month in ("2026-10", "2026-11", "2026-12")]]

    # Never in stock and no price typed: the variant's own price stands in, and says so.
    assert await costs() == [("1500.00", "stock_in", "missing")] * 3
    await _price(world, mug, "50", "2026-11")  # nothing else is known about October either: the first typed price counts there too
    assert await costs() == [("50.00", "typed", None)] * 3
    await _price(world, mug, "60", "2026-12")
    assert [cost for cost, _, _ in await costs()] == ["50.00", "50.00", "60.00"]
    await _price(world, mug, "45.5", "2026-10")
    assert [cost for cost, _, _ in await costs()] == ["45.50", "50.00", "60.00"]
    every = (await _calc(world, template))["products"][0]
    assert (every["cost"], every["unit_cost"], every["price_locked"]) == ("155.50", "51.83", "months")  # several: choose a month to change one
    assert (await _calc(world, template, month="2026-11"))["products"][0]["price_locked"] is None
    await _price(world, mug, "50", "2026-10")  # the same as November's: one price again, until December
    async with world.factory() as db:
        saved = (await db.execute(select(AccountingPurchasePrice.starts_on, AccountingPurchasePrice.price).order_by(AccountingPurchasePrice.starts_on))).all()
    assert [tuple(row) for row in saved] == [(date(2026, 10, 1), Decimal("50.00")), (date(2026, 12, 1), Decimal("60.00"))]
    await _price(world, mug, "70")  # without a month: always
    assert [cost for cost, _, _ in await costs()] == ["70.00"] * 3
    await _price(world, mug, None)
    assert await costs() == [("1500.00", "stock_in", "missing")] * 3

    unknown = await world.client.post("/api/v1/accounting/purchase-prices", json={"prop_ids": [str(uuid4())], "price": "1"})
    assert unknown.status_code == 404
    for wrong in ({"price": "-1"}, {"price": "1.234"}, {"price": "x"}, {"price": "1", "month": "2026-00"}, {"price": "1", "prop_ids": []}):
        assert (await world.client.post("/api/v1/accounting/purchase-prices", json={"prop_ids": mug, **wrong})).status_code == 422, wrong


@needs_db
async def test_stock_in_prices_stay_for_the_months_before_a_typed_one(world):
    """A variant with real stock rows keeps their prices until the month a price is typed for; clearing goes back to them."""
    from tests.test_accounting import _stock

    product = await _stock(world)  # 4 at 1500, then 10 at 1400
    template = await _amazon_template(world)
    amounts = ["2000", *["0"] * 6, "2000"]
    await _upload(world, template["id"], _report([
        _line(f"5 {month} 2026 9:00:00 AM UTC", "Order", "S26-BLK", "Galaxy", "1", amounts, order=month) for month in ("Oct", "Nov", "Dec")]))
    await _price(world, _props(product), "1300", "2026-11")
    result = await _calc(world, template)
    [item] = result["products"]
    assert (item["cost"], item["price_source"]) == ("4100.00", "mixed")
    await _price(world, _props(product), None, "2026-12")  # Stock In again from December
    assert (await _calc(world, template))["products"][0]["cost"] == "4300.00"
    assert (await _calc(world, template, month="2026-10"))["products"][0]["cost"] == "1500.00"
    assert (await _calc(world, template, month="2026-12"))["products"][0]["price_source"] == "stock_in"


@needs_db
async def test_prices_that_are_not_purchase_prices_are_pointed_out(world):
    """An imported product's opening stock has the store's selling price: its profit is not real until a price is typed."""
    products = await _products(world)
    stocked = (await _post(world, _payload(_variant(world.amazon.id, "HIGH-1", quantity=5, price="300"), name="Lamp"))).json()["product"]
    imported = (await _post(world, _payload(_variant(world.amazon.id, "B0ABCD1234", quantity=5, price="100"), name="Fan"))).json()["product"]
    async with world.factory() as db:
        await db.execute(update(ProductProp).where(ProductProp.product_id == imported["id"]).values(source_url="https://www.amazon.eg/dp/B0ABCD1234"))
        await db.commit()
    template = await _amazon_template(world)
    amounts = ["200", *["0"] * 6, "200"]
    await _upload(world, template["id"], _report([
        _line("5 Nov 2026 9:00:00 AM UTC", "Order", sku, "x", "1", amounts, order=sku) for sku in ("AA-MUG-01", "HIGH-1", "B0ABCD1234")]))
    result = _by_name(await _calc(world, template))
    assert {name: item["price_check"] for name, item in result.items()} == {"Mug Shelf": "missing", "Lamp": "high", "Fan": "store"}
    assert result["Mug Shelf"]["estimated_units"] == 1 and result["Fan"]["estimated_units"] == 0
    await _price(world, [*_props(products.mug), *_props(stocked), *_props(imported)], "40")
    result = _by_name(await _calc(world, template))
    assert {item["price_check"] for item in result.values()} == {None} and {item["profit"] for item in result.values()} == {"160.00"}


# ---------------------------------------------------------------- linking the file's SKUs to variants

async def _imported(world, name, *looks, **overrides):
    """A product as Add store saves it: the ASIN is the variant's SKU, and its page is kept."""
    variants = [_variant(world.amazon.id, asin, color_name=color, quantity=1) for asin, color in looks]
    product = (await _post(world, _payload(*variants, name=name, name_ar=overrides.get("name_ar", f"{name} ع")))).json()["product"]
    async with world.factory() as db:
        for (asin, _), prop in zip(looks, product["product_props"]):
            await db.execute(update(ProductProp).where(ProductProp.id == prop["id"]).values(source_url=f"https://www.amazon.eg/-/en/dp/{asin}?th=1"))
        await db.commit()
    return product


@needs_db
async def test_the_sellers_skus_are_linked_to_the_products_by_hand(world):
    cable = await _imported(world, "Kanz Silicone Charging Cable 1 m", ("B0AAAAAAA1", "Black"), ("B0AAAAAAA2", "White"))
    await _imported(world, "Silicone Baking Mat", ("B0AAAAAAA3", "Black"))
    await _imported(world, "Desk Lamp", ("B0AAAAAAA4", "Black"))
    template = await _amazon_template(world)
    amounts = ["200", "0", "0", "-20", "0", "0", "0", "180"]
    await _upload(world, template["id"], _report([
        _line("5 Nov 2026 9:00:00 AM UTC", "Order", "5S-AAAA-1VHI", "Kanz Silicone Charging Cable, 1 m, White", "2", amounts, order=str(number))
        for number in range(2)]))
    result = await _calc(world, template)
    assert result["products"] == [] and result["can_link"] is True and result["unlinked_total"] == 1
    assert result["unlinked"] == [{"sku": "5S-AAAA-1VHI", "label": "Kanz Silicone Charging Cable, 1 m, White", "rows": 2, "units": 4,
                                   "revenue": "400.00", "fees": "40.00", "net_sales": "360.00"}]
    base = f"/api/v1/accounting/templates/{template['id']}"
    options = (await world.client.get(f"{base}/link-options", params={"sku": "5S-AAAA-1VHI", "label": result["unlinked"][0]["label"]})).json()["items"]
    assert [(option["name"], option["variant"], option["asin"]) for option in options[:2]] == [
        ("Kanz Silicone Charging Cable 1 m", "White", "B0AAAAAAA2"), ("Kanz Silicone Charging Cable 1 m", "Black", "B0AAAAAAA1")]
    assert options[0]["match"] > options[1]["match"] and all(option["name"] != "Desk Lamp" for option in options)
    assert options[0]["photo_url"].startswith("/media/")
    # A lone number, a unit or a word like "with" is no likeness: nothing is offered rather than anything.
    scale = await world.client.get(f"{base}/link-options", params={"sku": "NEW-1", "label": "Kitchen Scale with Bowl 1 m"})
    assert scale.json()["items"] == []
    found = (await world.client.get(f"{base}/link-options", params={"sku": "x", "search": "b0aaaaaaa4"})).json()["items"]
    assert [option["name"] for option in found] == ["Desk Lamp"]

    white = _props(cable)[1]
    linked = await world.client.post(f"{base}/links", json={"sku": " 5S-AAAA-1VHI ", "prop_id": white})
    assert linked.status_code == 201 and linked.json()["prop_id"] == white and linked.json()["sku"] == "5S-AAAA-1VHI"
    assert (await world.client.post(f"{base}/links", json={"sku": "5s-aaaa-1vhi", "prop_id": white})).status_code == 201  # already: nothing changes
    result = await _calc(world, template)
    assert result["unlinked"] == [] and result["products"][0]["lines"][0]["prop_ids"] == [white] and result["totals"]["net_sales"] == "360.00"
    async with world.factory() as db:  # beside the ASIN, for this template's merchant
        assert set(await db.scalars(select(ProductPropsMerchantsSku.sku).where(ProductPropsMerchantsSku.prop_id == white))) == {"B0AAAAAAA2", "5S-AAAA-1VHI"}

    other = await world.client.post(f"{base}/links", json={"sku": "5S-AAAA-1VHI", "prop_id": _props(cable)[0]})
    assert other.status_code == 422 and other.json()["detail"]["reason"] == "sku_taken"
    assert (await world.client.post(f"{base}/links", json={"sku": "NEW", "prop_id": str(uuid4())})).status_code == 404
    assert (await world.client.delete(f"{base}/links", params={"sku": "5S-AAAA-1VHI"})).status_code == 204
    assert (await _calc(world, template))["unlinked_total"] == 1
    assert (await world.client.delete(f"{base}/links", params={"sku": "5S-AAAA-1VHI"})).status_code == 404
    only = await world.client.delete(f"{base}/links", params={"sku": "B0AAAAAAA2"})
    assert only.status_code == 422 and only.json()["detail"]["reason"] == "last_sku"


@needs_db
async def test_all_skus_are_linked_from_amazons_listings_file(world):
    cable = await _imported(world, "Cable", ("B0AAAAAAA1", "Black"), ("B0AAAAAAA2", "White"))
    await _imported(world, "Mat", ("B0AAAAAAA3", "Black"))
    template = await _amazon_template(world)
    base = f"/api/v1/accounting/templates/{template['id']}/links"
    await world.client.post(base, json={"sku": "MAT-1", "prop_id": _props(cable)[0]})  # on the wrong variant by hand
    listings = "\n".join("\t".join(row) for row in [
        ["item-name", "listing-id", "seller-sku", "price", "quantity", "asin1", "status"],
        ["Cable, Black", "1", "CAB-BLK", "200", "4", "B0AAAAAAA1", "Active"], ["Cable, Black", "2", "CAB-BLK-FBA", "200", "4", "B0AAAAAAA1", "Active"],
        ["Cable, White", "3", "CAB-WHT", "200", "4", "b0aaaaaaa2", "Active"], ["Mat", "4", "MAT-1", "90", "1", "B0AAAAAAA3", "Active"],
        ["Unknown", "5", "ZZZ", "90", "1", "B0ZZZZZZZZ", "Active"], ["No ASIN", "6", "QQQ", "90", "1", "", "Active"]])
    response = await world.client.post(f"{base}/from-file", files={"file": ("All+Listings.txt", listings.encode(), "text/plain")})
    assert response.status_code == 200, response.text
    assert response.json() == {"listings": 5, "linked": 3, "already": 0, "unknown": [{"sku": "ZZZ", "asin": "B0ZZZZZZZZ", "label": "Unknown"}],
                               "unknown_total": 1, "conflicts": [{"sku": "MAT-1", "asin": "B0AAAAAAA3", "label": "Mat"}], "conflicts_total": 1}
    again = (await world.client.post(f"{base}/from-file", files={"file": ("All+Listings.txt", listings.encode(), "text/plain")})).json()
    assert (again["linked"], again["already"]) == (0, 3)
    async with world.factory() as db:
        owners = dict((await db.execute(select(ProductPropsMerchantsSku.sku, ProductPropsMerchantsSku.prop_id))).all())
    assert {str(owners[sku]) for sku in ("CAB-BLK", "CAB-BLK-FBA")} == {_props(cable)[0]} and str(owners["CAB-WHT"]) == _props(cable)[1]
    wrong = await world.client.post(f"{base}/from-file", files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")})
    assert wrong.status_code == 422 and wrong.json()["detail"]["reason"] == "no_listing_columns"

    # A file that has the ASIN itself needs no link at all.
    ids = _ids(template)
    await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={"match_rules": [{"column": ids["sku"], "attribute": "asin"}]})
    await _upload(world, template["id"], _report([_line("5 Nov 2026 9:00:00 AM UTC", "Order", "b0aaaaaaa2", "x", "1", ["200", *["0"] * 6, "200"])]))
    result = await _calc(world, template)
    assert result["products"][0]["lines"][0]["prop_ids"] == [_props(cable)[1]] and result["can_link"] is False
    assert set(result["products"][0]["skus"]) == {"B0AAAAAAA2", "CAB-WHT"}


# ---------------------------------------------------------------- the same report again

@needs_db
async def test_a_report_uploaded_twice_is_not_counted_twice(world):
    await _products(world)
    template = await _amazon_template(world)
    url = f"/api/v1/accounting/templates/{template['id']}/uploads"
    twice = _line("5 Nov 2026 9:00:00 AM UTC", "Order", "AA-MUG-01", "Mug", "1", ["88", *["0"] * 6, "88"], order="77")
    lines = [_line(when, "Order", sku, title, "1", amounts, order=str(number), status="Deferred") for number, (when, sku, title, *amounts) in enumerate(SALES)]

    async def send(text_, **params):
        return await world.client.post(url, params=params, files={"file": ("r.csv", text_.encode(), "text/csv")})

    first = await send(_report([*lines, twice, twice]), repeated="ask")  # a line the file itself has twice is two sales
    assert first.status_code == 201 and (first.json()["imported"], first.json()["skipped"]) == (8, 0)
    later = _report([_line(when, "Order", sku, title, "1", amounts, order=str(number)) for number, (when, sku, title, *amounts) in enumerate(SALES)]
                    + [twice, twice, twice, _line("6 Nov 2026 9:00:00 AM UTC", "Order", "AA-MUG-01", "Mug", "1", ["88", *["0"] * 6, "88"], order="78")])
    asked = await send(later, repeated="ask")
    assert asked.status_code == 422 and asked.json()["detail"]["reason"] == "rows_repeated" and asked.json()["detail"]["values"] == ["8", "10"]
    assert (await _rows(world, template["id"]))["row_total"] == 8  # nothing was saved
    kept = (await send(later, repeated="skip")).json()
    assert (kept["imported"], kept["skipped"]) == (2, 8)
    assert (await send(later, repeated="skip")).json()["imported"] == 0
    assert (await _rows(world, template["id"]))["row_total"] == 10
    assert (await send(later)).json()["imported"] == 10  # as before: added when nobody asks
    assert (await send(later, repeated="maybe")).status_code == 422


# ---------------------------------------------------------------- templates saved before, downloads, access

@needs_db
async def test_templates_saved_with_one_fees_column_still_work(world):
    from tests.test_accounting import _create, _stock

    await _stock(world)
    template = await _create(world)
    ids = _ids(template)
    async with world.factory() as db:  # as an older version saved it
        await db.execute(update(AccountingTemplate).values(calc_settings={
            "cost_source": "stock_in", "quantity": ids["Qty"], "revenue": ids["Unit Price"], "revenue_mode": "unit", "cost": None, "cost_mode": "unit",
            "fees": ids["Fees"], "date": ids["Order Date"]}))
        await db.commit()
    loaded = (await world.client.get(f"/api/v1/accounting/templates/{template['id']}")).json()["calc_settings"]
    assert loaded["fees"] == [ids["Fees"]] and loaded["fees_mode"] == "deduct" and loaded["commission"] == loaded["tax"] == 0
    await _upload(world, template["id"], "Order Date,SKU,Qty,Unit Price,Fees\n2026-12-01,S26-BLK,2,2000,50\n2026-12-01,S26-BLK,1,2000,-50\n")
    result = await _calc(world, template)
    assert result["totals"]["fees"] == "100.00" and result["totals"]["profit"] == str(Decimal(6000 - 100 - 4500).quantize(Decimal("0.01")))
    removed = await world.client.delete(f"/api/v1/accounting/templates/{template['id']}/columns/{ids['Fees']}")
    assert removed.json()["calc_settings"]["fees"] == [] and removed.json()["calc_settings"]["quantity"] == ids["Qty"]
    unknown = await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={"calc_settings": {"revenue": ids["Unit Price"], "fees": ["nope"]}})
    assert unknown.status_code == 422 and unknown.json()["detail"]["reason"] == "unknown_column"
    twice = await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={
        "calc_settings": {"revenue": ids["Unit Price"], "fees": [ids["Qty"], ids["Unit Price"]]}})
    assert twice.status_code == 422 and twice.json()["detail"]["reason"] == "fee_repeated"  # the price would count twice
    for wrong in ({"commission": -1}, {"tax": 101}, {"fees_mode": "maybe"}):
        assert (await world.client.patch(f"/api/v1/accounting/templates/{template['id']}", json={"calc_settings": wrong})).status_code == 422


@needs_db
async def test_the_result_downloads_like_the_monthly_sheet(world):
    products = await _products(world)
    template = await _amazon_template(world, commission=10, tax=14)
    await _upload(world, template["id"], REPORT + ",".join(['"5 Nov 2026 9:00:00 AM UTC"', '"1"', '"Order"', '"9"', '"NOBODY"', '"A thing"', '"1"', *['""'] * 5,
                                                            '"50"', *['"0"'] * 6, '"50"', '""', '""']) + "\r\n")
    for product in (products.stand, products.mug, products.drawer, products.box):
        await _price(world, _props(product), "50")
    url = f"/api/v1/accounting/templates/{template['id']}/calc.xlsx"
    response = await world.client.get(url, params={"month": "2026-11"})
    assert response.status_code == 200 and "Amazon%20transactions%20-%20Profit%202026-11.xlsx" in response.headers["content-disposition"]
    book = load_workbook(io.BytesIO(response.content))
    assert book.sheetnames == ["Summary", "Profit by product", "By SKU", "SKUs with no product", "Rows left out"]
    rows = list(book["Profit by product"].iter_rows(values_only=True))
    assert rows[0] == ("Month", "Product", "Category", "SKU", "Units sold", "Sales", "Purchase price / unit", "Total purchase", "Fees", "Net sales",
                       "Commission (10%)", "Tax (14%)", "Net after commission and tax", "Profit / loss", "Profit % of purchase", "Margin %",
                       "Units costed at an estimate")
    result = await _calc(world, template, month="2026-11")
    stand = _by_name(result)["Phone Stand"]
    assert rows[1][:9] == ("2026-11", "Phone Stand", "Home", "AA-RED-02, AA-RED-01", 3, 580, 50, 150, float(stand["fees"]))
    assert rows[1][13] == float(stand["profit"]) and rows[1][14] == pytest.approx(float(stand["profit_rate"]) / 100)
    # The totals are the sums of the columns above them, to the piaster.
    for column in (4, 5, 7, 8, 9, 10, 11, 12, 13):
        assert round(sum(Decimal(str(row[column])) for row in rows[1:-1]), 2) == round(Decimal(str(rows[-1][column])), 2), rows[0][column]
    page = book["Profit by product"]
    assert page["F2"].number_format == "#,##0.00" and page["O2"].number_format == "0.00%"
    assert rows[-1][0] == "Total" and rows[-1][6] is None  # no price of "a unit" of different products
    summary = {row[0]: row[1] for row in book["Summary"].iter_rows(values_only=True) if row[0]}
    assert abs((summary["Calculated at"] - local_now()).total_seconds()) < 60
    assert summary["Net sales"] == 926.07 and summary['"total" in the file'] == 926.07 and summary["Difference from net sales"] == 0
    assert summary["  selling fees"] == 196.58 and summary["Rows matching no product"] == 1 and summary["Month"] == "2026-11"
    assert list(book["SKUs with no product"].iter_rows(values_only=True))[1] == ("NOBODY", "A thing", 1, 1, 50, 0, 50)
    arabic = load_workbook(io.BytesIO((await world.client.get(url, params={"lang": "ar"})).content))
    assert arabic["الربح لكل منتج"]["B2"].value == "Phone Stand ع" and arabic["الربح لكل منتج"]["A2"].value == "كل الشهور"
    assert arabic["الملخص"].sheet_view.rightToLeft


@needs_db
async def test_only_admin_and_dev_link_skus_and_set_prices(world):
    template = await _amazon_template(world)
    base = f"/api/v1/accounting/templates/{template['id']}"
    world.user.role = "moderator"
    calls = [world.client.get(f"{base}/link-options"), world.client.post(f"{base}/links", json={"sku": "A", "prop_id": str(uuid4())}),
             world.client.delete(f"{base}/links", params={"sku": "A"}), world.client.post(f"{base}/links/from-file", files={"file": ("a.csv", b"a", "text/csv")}),
             world.client.post("/api/v1/accounting/purchase-prices", json={"prop_ids": [str(uuid4())], "price": "1"}), world.client.post(f"{base}/calc")]
    assert [(await call).status_code for call in calls] == [403] * len(calls)
