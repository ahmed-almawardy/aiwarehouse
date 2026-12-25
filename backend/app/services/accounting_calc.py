"""Calc: what each product made, from a template's rows, laid out like the monthly sheet it replaces.

1. Rows that break a column rule are left out (they are red in the sheet).
2. Each row is matched to a product: every matching rule (file column = product attribute, case and spaces
   ignored) must hold. No product -> "unmatched"; more than one product -> "ambiguous"; both are left out. SKUs of the
   file that no product has are listed, to link them (services/accounting_links.py).
3. Sales = price x quantity (or the line total); fees come from the fees columns: always a deduction, or with the sign
   they have in the file. Net sales = sales - fees: what the marketplace pays.
4. Purchase = the purchase price typed for the variant (AccountingPurchasePrice) x its units, else our Stock In prices:
   sales are taken in date order from the variant's stock rows, oldest first. Units beyond the stock we recorded are
   costed at the last known price (or the variant price) and counted as estimated. Or it comes from the file. A returned
   unit goes back at the typed price, or at the product's average cost so far. Nothing is written: Calc never changes stock.
5. Commission = % of the net sales; tax = % of (sales - purchase), before the fees. Profit = net sales - commission - tax - purchase.
   Each product's amounts are rounded to piasters once (halves up); its variants, the products and the totals add up
   to the same numbers.

With a month, only its sales are counted; the other months' still use the oldest stock first, so a unit is never
costed twice. Rows that are no sale (Amazon's storage and advertising fees) are listed as account charges, and the
transfers to the bank are shown but never counted.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounting import AccountingPurchasePrice
from app.models.entities import Category, Merchant, Product, ProductBarcode, ProductProp, ProductPropsMerchantsSku, StockReceipt, utcnow
from app.schemas.accounting import CalcSettings
from app.services.accounting import load_template, row_cells
from app.services.accounting_values import is_blank
from app.services.field_errors import FieldValueError
from app.services.product_import.amazon import asin_of
from app.services.stock_out_orders import variant_label
from app.services.stock_pricing import STOCK_IN_TYPES
from app.speedups import accounting as kernel  # the per-row work (checks, matching, amounts, unit costs) is compiled

ZERO = Decimal(0)
CENT = Decimal("0.01")
MAX_LISTED = 500
SKU_ATTRIBUTES = ("any_sku", "merchant_sku")
_ITEM_ATTRIBUTES = (*SKU_ATTRIBUTES, "asin", "barcode", "variant_id", "product_id", "product_name")  # what names the item best, first
_AMOUNTS = ("revenue", "fees", "cost", "commission", "tax")
_LABEL = re.compile(r"\b(description|title|product|item|name)\b|وصف|اسم|المنتج|الصنف")
_NO_LABEL = re.compile(r"\b(id|sku|asin|code|barcode|type|status|city|state)\b|كود|رقم|باركود|نوع|حالة")
_ASIN = re.compile(r"^[A-Z0-9]{10}$")


def asins_of(source_url: str | None, skus) -> set[str]:
    """The ASINs of a variant: of the Amazon page it was imported from, and its SKUs written like one."""
    found = {sku.strip().upper() for sku in skus if _ASIN.match(sku.strip().upper())}
    page = asin_of(source_url) if source_url else None
    return found | {page} if page else found


async def _catalog(db: AsyncSession, merchant_id, attributes: set[str]):
    """Per attribute: normalized value -> variant ids. Plus what the result shows of each variant."""
    texts = {  # long, so read only for a rule on them; a sheet may hold either language
        "variant_description": [ProductProp.description_ar.label("prop_ar"), ProductProp.description_en.label("prop_en")],
        "product_description": [Product.description_ar, Product.description_en],
    }
    variants = (await db.execute(select(
        ProductProp.id, ProductProp.product_id, ProductProp.color_name, ProductProp.style, ProductProp.size, ProductProp.label, ProductProp.price,
        ProductProp.source_url, Product.name, Product.name_ar, Product.brand, Category.name.label("category"),
        *(column for attribute, columns in texts.items() if attribute in attributes for column in columns),
    ).join(Product, Product.id == ProductProp.product_id).join(Category, Category.id == Product.category_id))).all()
    by_product = defaultdict(set)
    info = {}
    index = {attribute: defaultdict(set) for attribute in attributes}

    def add(attribute, value, props):
        if attribute in index and not is_blank(value):
            index[attribute][kernel.norm(value)].update(props)

    for row in variants:
        by_product[row.product_id].add(row.id)
        info[row.id] = {"product_id": row.product_id, "name": row.name, "name_ar": row.name_ar, "brand": row.brand, "category": row.category,
                        "variant": variant_label(row), "price": Decimal(row.price or 0), "source_url": row.source_url, "skus": []}
        add("variant_color", row.color_name, {row.id})
        add("variant_id", str(row.id), {row.id})
        if "variant_description" in attributes:
            add("variant_description", row.prop_ar, {row.id})
            add("variant_description", row.prop_en, {row.id})
    seen_products = set()
    for row in variants:
        if row.product_id in seen_products:
            continue
        seen_products.add(row.product_id)
        props = by_product[row.product_id]
        add("product_name", row.name, props)
        add("brand", row.brand, props)
        if "product_description" in attributes:
            add("product_description", row.description_ar, props)
            add("product_description", row.description_en, props)
        add("product_id", str(row.product_id), props)
    if "barcode" in index:
        for value, product_id in (await db.execute(select(ProductBarcode.value, ProductBarcode.product_id))).all():
            add("barcode", value, by_product.get(product_id, set()))
    for sku, owner, prop_id in (await db.execute(
        select(ProductPropsMerchantsSku.sku, ProductPropsMerchantsSku.merchant_id, ProductPropsMerchantsSku.prop_id)
        .order_by(ProductPropsMerchantsSku.created_at, ProductPropsMerchantsSku.id)
    )).all():
        if prop_id not in info:  # saved after the variants were read
            continue
        info[prop_id]["skus"].append(sku)
        add("any_sku", sku, {prop_id})
        if owner == merchant_id:
            add("merchant_sku", sku, {prop_id})
    if "asin" in index:
        for prop_id, item in info.items():
            for asin in asins_of(item["source_url"], item["skus"]):
                add("asin", asin, {prop_id})
    return index, info


async def _stock(db: AsyncSession, props: set, info: dict):
    """The stock rows of the variants, oldest first, and which of them came with a store import: the opening stock of
    an imported product has the price on the store's page, which is what it sells for."""
    lots = defaultdict(deque)
    store_priced = set()
    for prop_id, kind, quantity, unit_price, received in (await db.execute(
        select(StockReceipt.product_prop_id, StockReceipt.receipt_type, StockReceipt.quantity, StockReceipt.unit_price, StockReceipt.created_at)
        .where(StockReceipt.product_prop_id.in_(props), StockReceipt.quantity > 0)
        .order_by(StockReceipt.created_at, StockReceipt.id)
    )).all():
        lots[prop_id].append([Decimal(quantity), Decimal(unit_price), received])
        if kind == STOCK_IN_TYPES[0] and info[prop_id]["source_url"]:
            store_priced.add(prop_id)
    return lots, store_priced


async def _typed_prices(db: AsyncSession, props: set, unpriced: set) -> dict:
    """The purchase prices typed for the variants, each with the first moment it applies. unpriced: variants whose stock
    rows say nothing about what we paid; their first typed price also counts for the sales before it."""
    typed = defaultdict(list)
    for prop_id, starts_on, price in (await db.execute(
        select(AccountingPurchasePrice.prop_id, AccountingPurchasePrice.starts_on, AccountingPurchasePrice.price)
        .where(AccountingPurchasePrice.prop_id.in_(props)).order_by(AccountingPurchasePrice.prop_id, AccountingPurchasePrice.starts_on)
    )).all():
        first = datetime.min if not typed[prop_id] and prop_id in unpriced else datetime.combine(starts_on, time())
        typed[prop_id].append((first, price))
    return dict(typed)


def new_line() -> dict:
    """What the kernel adds up for one variant (or for the rows that match several variants of one product)."""
    return {"rows": 0, "units": ZERO, "revenue": ZERO, "fees": ZERO, "cost": ZERO, "estimated": ZERO, "untyped": ZERO,
            "typed": {}, "props": set(), "values": {}, "consumed_units": ZERO, "consumed_cost": ZERO}


# ---------------------------------------------------------------- amounts

def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _share(part: Decimal, whole: Decimal) -> str | None:
    """part as a percentage of whole; None when there is nothing to divide by (a sheet shows #DIV/0! there)."""
    return str(cents(part / whole * 100)) if whole else None


def _units(value: Decimal):
    return int(value) if value == value.to_integral_value() else float(value)


def _amounts(revenue: Decimal, fees: Decimal, cost: Decimal, rates) -> dict:
    """The rounded amounts of a product or a variant, with its commission and its tax."""
    revenue, fees, cost = cents(revenue), cents(fees), cents(cost)
    net = revenue - fees
    return {"revenue": revenue, "fees": fees, "cost": cost,
            "commission": cents(net * rates.commission / 100), "tax": cents((revenue - cost) * rates.tax / 100)}


def _settle(total: dict, parts: list[dict]) -> None:
    """The parts add up to the total exactly: the piaster rounding leaves over goes to the largest part."""
    for key in _AMOUNTS:
        left = total[key] - sum(part[key] for part in parts)
        if left:
            max(parts, key=lambda part: abs(part[key]))[key] += left


def _figures(amounts: dict, units: Decimal, estimated: Decimal, rows: int) -> dict:
    """The amounts as the page and the download show them: text with two decimals."""
    net = amounts["revenue"] - amounts["fees"]
    after = net - amounts["commission"] - amounts["tax"]
    profit = after - amounts["cost"]
    return {
        "rows": rows, "units": _units(units), "estimated_units": _units(estimated),
        **{key: str(amounts[key]) for key in _AMOUNTS}, "net_sales": str(net), "net_after": str(after), "profit": str(profit),
        "unit_cost": str(cents(amounts["cost"] / units)) if units else None,
        "profit_rate": _share(profit, amounts["cost"]) if amounts["cost"] > 0 else None,
        "margin": _share(profit, amounts["revenue"]) if amounts["revenue"] > 0 else None,
    }


def _price_check(line: dict, lots: dict, store_priced: set) -> str | None:
    """Why the purchase price of a line should be looked at (None: nothing to say): "missing" - neither typed nor in a
    stock row; "store" - it came with the store import: the selling price; "high" - not below what the units sold for."""
    if not line["untyped"]:
        return None
    if not any(prop in lots for prop in line["props"]):
        return "missing"
    if line["props"] & store_priced:
        return "store"
    return "high" if line["units"] > 0 and line["cost"] >= line["revenue"] > 0 else None


# ---------------------------------------------------------------- the calculation

def month_period(month: str | None):
    """The first moment of a month ("2026-11") and of the next one; None for every month."""
    if not month:
        return None
    year, number = int(month[:4]), int(month[5:7])
    return datetime(year, number, 1), datetime(year + number // 12, number % 12 + 1, 1)


def _label_column(columns, used: set[str]) -> str | None:
    """The column that describes the item: it names the SKUs no product has, and the account charges."""
    texts = []
    for column in columns:
        name = " ".join(re.split(r"[\s_\-./]+", column.name)).casefold()
        if column.data_type == "string" and str(column.id) not in used and _LABEL.search(name) and not _NO_LABEL.search(name):
            texts.append((name, str(column.id)))
    for word in ("description", "title", "name", ""):  # the clearest one first
        for name, key in texts:
            if word in name:
                return key
    return None


def _checked(template, month: str | None) -> tuple[CalcSettings, list[dict]]:
    calc = CalcSettings(**(template.calc_settings or {}))
    rules = template.match_rules or []
    if not rules:
        raise FieldValueError("Add at least one matching rule (a file column and the product detail it holds).",
                              field="match_rules", reason="no_match_rules")
    if not calc.revenue:
        raise FieldValueError("Choose the column that holds the selling price or the revenue.", field="calc_settings", reason="no_revenue_column")
    if calc.cost_source == "file" and not calc.cost:
        raise FieldValueError("Choose the column that holds the cost.", field="calc_settings", reason="no_cost_column")
    if month and not calc.date:
        raise FieldValueError("Choose the date column to calculate one month.", field="calc_settings", reason="no_date_column")
    return calc, rules


async def calculate(db: AsyncSession, template_id, month: str | None = None) -> dict:
    template = await load_template(db, template_id)
    merchant = await db.get(Merchant, template.merchant_id)
    calc, rules = _checked(template, month)
    index, info = await _catalog(db, template.merchant_id, {rule["attribute"] for rule in rules})
    _, rows = await row_cells(db, template.id)
    item = min(rules, key=lambda rule: _ITEM_ATTRIBUTES.index(rule["attribute"]) if rule["attribute"] in _ITEM_ATTRIBUTES else len(_ITEM_ATTRIBUTES))
    label = _label_column(template.columns, {item["column"], calc.type})
    names = {str(column.id): column.name for column in template.columns}
    found = kernel.collect_sales(
        rows, kernel.compile_columns(template.columns),
        [(rule["column"], rule["attribute"]) for rule in rules], index, {prop: entry["product_id"] for prop, entry in info.items()},
        (calc.quantity, calc.revenue, calc.revenue_mode == "unit", tuple(calc.fees), calc.fees_mode == "signed", calc.cost_source == "file",
         calc.cost, calc.cost_mode == "unit", calc.date, calc.type, calc.total, label, item["column"]),
        month_period(month), MAX_LISTED)
    sales = found["sales"]
    sales.sort(key=lambda sale: sale[0])  # date order (undated last), then sheet order

    lots, store_priced, typed = {}, set(), {}
    if calc.cost_source == "stock_in" and sales:
        props = {prop for sale in sales for prop in sale[3]}
        lots, store_priced = await _stock(db, props, info)
        have_rows = set(lots)  # costing empties the rows it uses up
        typed = await _typed_prices(db, props, (props - have_rows) | store_priced)
    lines = defaultdict(new_line)
    kernel.cost_sales(sales, lines, lots, typed, lambda product_id, props: min(info[prop]["price"] for prop in props))

    rates = SimpleNamespace(commission=Decimal(str(calc.commission)), tax=Decimal(str(calc.tax)))
    by_sku = item["attribute"] in SKU_ATTRIBUTES
    by_product = defaultdict(list)
    for (product_id, _), line in lines.items():
        if line["rows"]:  # else: only sales of other months
            by_product[product_id].append(line)

    def price_of(parts: list[dict]) -> dict:
        """The purchase price beside a product or a variant: where it comes from, what to check, and why it cannot be typed
        here when it cannot (price_locked): it is the file's; it changed over the "months" shown; or it is an average of the
        prices typed for the product's "skus". Typing over an average would replace them all without a word."""
        if calc.cost_source == "file":
            return {"price_source": "file", "price_check": None, "price_locked": "file"}
        checks = {_price_check(part, lots, store_priced) for part in parts} - {None}
        prices = {price for part in parts for price in part["typed"]}
        untyped = any(part["untyped"] for part in parts)
        several = not month and any(len(typed.get(prop, ())) > 1 for part in parts for prop in part["props"])
        return {
            "price_source": "mixed" if prices and untyped else "typed" if prices else "stock_in",
            "price_check": next((check for check in ("missing", "store", "high") if check in checks), None),
            "price_locked": "months" if several else "skus" if len(parts) > 1 and len(prices) > 1 else None,
        }

    products, grand = [], defaultdict(Decimal)
    for product_id, parts in by_product.items():
        first = info[next(iter(parts[0]["props"]))]
        whole = {key: sum((part[key] for part in parts), ZERO) for key in ("units", "revenue", "fees", "cost", "estimated")}
        amounts = _amounts(whole["revenue"], whole["fees"], whole["cost"], rates)
        shares = [_amounts(part["revenue"], part["fees"], part["cost"], rates) for part in parts]
        _settle(amounts, shares)
        entries = []
        for part, share in zip(parts, shares):
            skus = list(part["values"]) if by_sku else [sku for prop in part["props"] for sku in info[prop]["skus"]]
            entries.append({
                "prop_ids": sorted(str(prop) for prop in part["props"]), "variant": ", ".join(sorted({info[prop]["variant"] for prop in part["props"]})),
                "skus": skus, **_figures(share, part["units"], part["estimated"], part["rows"]), **price_of([part]),
            })
        entries.sort(key=lambda entry: Decimal(entry["revenue"]), reverse=True)
        products.append({
            "product_id": str(product_id), "name": first["name"], "name_ar": first["name_ar"], "brand": first["brand"], "category": first["category"],
            "variants": sorted({info[prop]["variant"] for part in parts for prop in part["props"]}),
            "skus": list(dict.fromkeys(sku for entry in entries for sku in entry["skus"])),
            **_figures(amounts, whole["units"], whole["estimated"], sum(part["rows"] for part in parts)), **price_of(parts), "lines": entries,
        })
        for key in _AMOUNTS:
            grand[key] += amounts[key]
        grand["units"] += whole["units"]
        grand["estimated"] += whole["estimated"]
        grand["rows"] += sum(part["rows"] for part in parts)
    products.sort(key=lambda entry: Decimal(entry["revenue"]), reverse=True)

    totals = _figures({key: grand[key] + ZERO.quantize(CENT) for key in _AMOUNTS}, grand["units"], grand["estimated"], int(grand["rows"]))
    totals["rows_used"] = totals.pop("rows")
    charges = sorted(({"label": text, "rows": count, "amount": str(cents(amount))} for text, (count, amount) in found["charges"].items()),
                     key=lambda entry: Decimal(entry["amount"]), reverse=True)
    charged = sum((Decimal(entry["amount"]) for entry in charges), ZERO.quantize(CENT))
    unlinked = sorted(({"sku": text, "label": title, "rows": count, "units": _units(units), "revenue": str(cents(revenue)), "fees": str(cents(fees)),
                        "net_sales": str(cents(revenue - fees))} for text, title, count, units, revenue, fees in found["unlinked"].values()),
                      key=lambda entry: Decimal(entry["revenue"]), reverse=True)
    counts = defaultdict(int, found["counts"])
    net = Decimal(totals["net_sales"])
    return {
        "template_id": str(template.id), "template": template.name, "merchant": merchant.name if merchant else "",
        "cost_source": calc.cost_source, "currency": "EGP", "generated_at": utcnow().isoformat(),
        "month": month, "months": [{"month": f"{year:04d}-{number:02d}", "rows": count}
                                   for (year, number), count in sorted(found["months"].items(), reverse=True)],
        "commission_rate": calc.commission, "tax_rate": calc.tax,
        "totals": totals, "products": products,
        "fee_columns": [{"name": names.get(key, ""), "amount": str(cents(amount))} for key, amount in zip(calc.fees, found["fees"])],
        # What the file says reached the account for these rows: a difference means a column is missing from the fees.
        "file_total": {"name": names.get(calc.total, ""), "amount": str(cents(found["file_total"])),
                       "difference": str(cents(found["file_total"]) - net)} if calc.total else None,
        "charges": charges, "charges_total": str(charged), "profit_after_charges": str(Decimal(totals["profit"]) - charged),
        "transfers": {"rows": found["transfers"][0], "amount": str(cents(found["transfers"][1]))},
        "unlinked": unlinked[:MAX_LISTED], "unlinked_total": len(unlinked), "unlinked_rows": sum(entry["rows"] for entry in unlinked),
        "unlinked_net": str(sum((Decimal(entry["net_sales"]) for entry in unlinked), ZERO.quantize(CENT))), "can_link": by_sku,
        "item_column": names.get(item["column"], ""),  # the column rows are matched by: a row with nothing in it is an "empty" one
        "excluded": {
            "invalid_rows": counts["invalid_row"], "unmatched_rows": counts["unmatched"], "empty_rows": counts["no_item"], "ambiguous_rows": counts["ambiguous"],
            "undated_rows": counts["no_date"], "other_rows": counts["bad_quantity"] + counts["bad_revenue"] + counts["missing_cost"],
            "total": sum(counts.values()), "rows": found["excluded"],
        },
    }
