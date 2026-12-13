"""Calc: profit or loss per product from a template's rows.

1. Rows that break a column rule are left out (they are red in the sheet).
2. Each row is matched to a product: every matching rule (file column = product attribute, case and spaces
   ignored) must hold. No product -> "unmatched"; more than one product -> "ambiguous"; both are left out.
3. Revenue = price x quantity (or the line total); fees (always a deduction) come from the fees column.
4. Cost comes from the file (cost x quantity, or the line total), or from our Stock In prices: sales are taken in
   date order from the variant's stock rows, oldest first. Units beyond the stock we recorded are costed at the last
   known price (or the variant price) and counted as estimated. A returned unit (negative quantity) is costed at the
   product's average cost so far. Nothing is written: Calc never changes stock.
"""
from __future__ import annotations

from collections import defaultdict, deque
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Merchant, Product, ProductBarcode, ProductProp, ProductPropsMerchantsSku, StockReceipt, utcnow
from app.schemas.accounting import CalcSettings
from app.services.accounting import load_template, row_cells
from app.services.accounting_values import is_blank
from app.services.field_errors import FieldValueError
from app.speedups import accounting as kernel  # the per-row work (checks, matching, amounts, Stock In costs) is compiled

CENT = Decimal("0.01")
MAX_LISTED_EXCLUSIONS = 500


async def _catalog(db: AsyncSession, merchant_id, attributes: set[str]):
    """Per attribute: normalized value -> variant ids. Plus each variant's product, colour and price."""
    variants = (await db.execute(select(
        ProductProp.id, ProductProp.product_id, ProductProp.color_name, ProductProp.description_ar, ProductProp.description_en, ProductProp.price,
        Product.name, Product.brand, Product.description_ar, Product.description_en,
    ).join(Product, Product.id == ProductProp.product_id))).all()
    by_product = defaultdict(set)
    info = {}
    index = {attribute: defaultdict(set) for attribute in attributes}

    def add(attribute, value, props):
        if attribute in index and not is_blank(value):
            index[attribute][kernel.norm(value)].update(props)

    for prop_id, product_id, color, prop_ar, prop_en, price, name, brand, description_ar, description_en in variants:
        by_product[product_id].add(prop_id)
        info[prop_id] = {"product_id": product_id, "color": color, "price": Decimal(price or 0), "name": name, "brand": brand}
    for prop_id, item in info.items():
        add("variant_color", item["color"], {prop_id})
        add("variant_id", str(prop_id), {prop_id})
    for prop_id, product_id, color, prop_ar, prop_en, price, name, brand, description_ar, description_en in variants:
        add("variant_description", prop_ar, {prop_id})  # a sheet may hold either language
        add("variant_description", prop_en, {prop_id})
    seen_products = set()
    for prop_id, product_id, color, prop_ar, prop_en, price, name, brand, description_ar, description_en in variants:
        if product_id in seen_products:
            continue
        seen_products.add(product_id)
        props = by_product[product_id]
        add("product_name", name, props)
        add("brand", brand, props)
        add("product_description", description_ar, props)
        add("product_description", description_en, props)
        add("product_id", str(product_id), props)
    if "barcode" in index:
        for value, product_id in (await db.execute(select(ProductBarcode.value, ProductBarcode.product_id))).all():
            add("barcode", value, by_product.get(product_id, set()))
    if {"merchant_sku", "any_sku"} & attributes:
        for sku, owner, prop_id in (await db.execute(select(ProductPropsMerchantsSku.sku, ProductPropsMerchantsSku.merchant_id, ProductPropsMerchantsSku.prop_id))).all():
            add("any_sku", sku, {prop_id})
            if owner == merchant_id:
                add("merchant_sku", sku, {prop_id})
    return index, info


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT))


def _units(value: Decimal):
    return int(value) if value == value.to_integral_value() else float(value)


async def calculate(db: AsyncSession, template_id) -> dict:
    template = await load_template(db, template_id)
    merchant = await db.get(Merchant, template.merchant_id)
    calc = CalcSettings(**(template.calc_settings or {}))
    rules = template.match_rules or []
    if not rules:
        raise FieldValueError("Add at least one matching rule (a file column and the product detail it holds).",
                              field="match_rules", reason="no_match_rules")
    if not calc.revenue:
        raise FieldValueError("Choose the column that holds the selling price or the revenue.", field="calc_settings", reason="no_revenue_column")
    if calc.cost_source == "file" and not calc.cost:
        raise FieldValueError("Choose the column that holds the cost.", field="calc_settings", reason="no_cost_column")

    index, info = await _catalog(db, template.merchant_id, {rule["attribute"] for rule in rules})
    _, rows = await row_cells(db, template.id)
    settings = (calc.quantity, calc.revenue, calc.revenue_mode == "unit", calc.fees, calc.cost_source == "file", calc.cost,
                calc.cost_mode == "unit", calc.date)
    sales, excluded, found = kernel.collect_sales(
        rows, kernel.compile_columns(template.columns),
        [(rule["column"], rule["attribute"]) for rule in rules], index, {prop: item["product_id"] for prop, item in info.items()},
        settings, MAX_LISTED_EXCLUSIONS)
    counts = defaultdict(int, found)
    sales.sort(key=lambda sale: sale[0])  # date order (undated last), then sheet order

    totals = defaultdict(lambda: {"rows": 0, "units": Decimal(0), "revenue": Decimal(0), "cost": Decimal(0), "fees": Decimal(0),
                                  "estimated": Decimal(0), "props": set(), "consumed_units": Decimal(0), "consumed_cost": Decimal(0)})
    lots: dict = {}
    if calc.cost_source == "stock_in" and sales:
        props = {prop for sale in sales for prop in sale[3]}
        lots = defaultdict(deque)
        for prop_id, quantity, unit_price, received in (await db.execute(
            select(StockReceipt.product_prop_id, StockReceipt.quantity, StockReceipt.unit_price, StockReceipt.created_at)
            .where(StockReceipt.product_prop_id.in_(props), StockReceipt.quantity > 0)
            .order_by(StockReceipt.created_at, StockReceipt.id)
        )).all():
            lots[prop_id].append([Decimal(quantity), Decimal(unit_price), received])
    kernel.cost_sales(sales, totals, lots, lambda product_id, props: min(info[prop]["price"] for prop in props), {})

    products, grand = [], defaultdict(Decimal)
    for product_id, item in totals.items():
        first = info[next(iter(item["props"]))]
        profit = item["revenue"] - item["cost"] - item["fees"]
        for key in ("revenue", "cost", "fees", "units"):
            grand[key] += item[key]
        grand["profit"] += profit
        products.append({
            "product_id": str(product_id), "name": first["name"], "brand": first["brand"],
            "variants": sorted({info[prop]["color"] for prop in item["props"]}),
            "rows": item["rows"], "units": _units(item["units"]),
            "revenue": _money(item["revenue"]), "cost": _money(item["cost"]), "fees": _money(item["fees"]), "profit": _money(profit),
            "margin": _money(profit / item["revenue"] * 100) if item["revenue"] else None,
            "estimated_units": _units(item["estimated"]),
        })
    products.sort(key=lambda entry: Decimal(entry["revenue"]), reverse=True)
    return {
        "template_id": str(template.id), "template": template.name, "merchant": merchant.name if merchant else "",
        "cost_source": calc.cost_source, "currency": "EGP", "generated_at": utcnow().isoformat(),
        "totals": {
            "rows_used": len(sales), "units": _units(grand["units"]), "revenue": _money(grand["revenue"]), "cost": _money(grand["cost"]),
            "fees": _money(grand["fees"]), "profit": _money(grand["profit"]),
            "margin": _money(grand["profit"] / grand["revenue"] * 100) if grand["revenue"] else None,
            "estimated_units": _units(sum((item["estimated"] for item in totals.values()), Decimal(0))),
        },
        "products": products,
        "excluded": {
            "invalid_rows": counts["invalid_row"], "unmatched_rows": counts["unmatched"], "ambiguous_rows": counts["ambiguous"],
            "other_rows": counts["bad_quantity"] + counts["bad_revenue"] + counts["missing_cost"],
            "total": sum(counts.values()), "rows": excluded,
        },
    }
