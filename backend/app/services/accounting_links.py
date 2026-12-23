"""Connecting the SKUs of a merchant's file to the variants they are, and typing what a variant costs us.

Amazon's transactions report has the seller's own SKU (AB-12CD-34EF) and no ASIN, while a product imported from its page
is saved with its ASIN: Calc can only match the two once the SKU is added to the variant, beside the ASIN. It goes into
the variant's merchant SKUs, so the product editor and the stock pages know it too.

* One by one: the variants whose names are closest to the file's description are offered first (link_options).
* All at once: from Amazon's "All listings" or "Inventory" report, which has every SKU with its ASIN (link_listings).
"""
from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from datetime import date
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounting import AccountingPurchasePrice
from app.models.entities import Product, ProductProp, ProductPropsMerchantsSku, utcnow
from app.schemas.accounting import PurchasePriceIn, SkuLink
from app.services.accounting import load_template
from app.services.accounting_calc import asins_of, month_period
from app.services.accounting_files import read_table
from app.services.catalog import media_url, set_audit_actor
from app.services.field_errors import FieldValueError
from app.services.product_aggregates import (
    add_merchant_skus,
    normalize_sku,
    validate_merchant_skus,
)
from app.services.stock_out_orders import variant_label
from app.services.variants import search_conditions
from app.speedups import accounting as kernel

ALWAYS = date(1900, 1, 1)  # where a price typed without a month starts
MAX_SHOWN = 200
_WORD = re.compile(r"[^\W\d_]{2,}|\d+")
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])")  # BoxLightGreen2 -> Box Light Green 2
_FILLERS = frozenset("and for from in of on the to with إلى الى على عن في مع من".split())


# ---------------------------------------------------------------- one SKU

def _words(*texts: str | None) -> set[str]:
    return set(_WORD.findall(kernel.norm(" ".join(text for text in texts if text))))


def _weight(words: set[str]) -> float:
    """How much some words say about a product: "with" hardly anything, a number or a unit (5, kg) little."""
    return sum(0.1 if word in _FILLERS else 0.3 if len(word) < 3 or word.isdigit() else 1 for word in words)


def _closeness(wanted: set[str], name: set[str]) -> float:
    """How much of two titles is the same words, 0 to 1."""
    return 2 * _weight(wanted & name) / (_weight(wanted) + _weight(name)) if wanted and name else 0.0


async def link_options(db: AsyncSession, template_id, *, sku: str = "", label: str = "", search: str | None = None, limit: int = 8) -> list[dict]:
    """The variants a SKU of the file could be, the closest first: by the words of the file's description in the
    product's names (either language), then the variant's colour, size and style in the description or the SKU itself.
    A variant this merchant already has a SKU of its own for comes later. search: only the variants it finds."""
    template = await load_template(db, template_id)
    wanted, hints = _words(label), _words(label, _CAMEL.sub(" ", sku))
    skus_of = defaultdict(list)
    for known, prop_id in (await db.execute(select(ProductPropsMerchantsSku.sku, ProductPropsMerchantsSku.prop_id)
                                            .where(ProductPropsMerchantsSku.merchant_id == template.merchant_id)
                                            .order_by(ProductPropsMerchantsSku.created_at, ProductPropsMerchantsSku.id))).all():
        skus_of[prop_id].append(known)
    found = []
    for row in (await db.execute(
        select(ProductProp.id, ProductProp.product_id, ProductProp.color_name, ProductProp.style, ProductProp.size, ProductProp.label,
               ProductProp.color_hex, ProductProp.photo_path, ProductProp.source_url, ProductProp.created_at, Product.name, Product.name_ar)
        .join(Product, Product.id == ProductProp.product_id).where(*search_conditions(search))
    )).all():
        looks, skus = _words(row.color_name, row.style, row.size, row.label), skus_of[row.id]
        asins = asins_of(row.source_url, skus)
        score = max(_closeness(wanted, _words(row.name)), _closeness(wanted, _words(row.name_ar)))
        if search or score >= 0.3:
            score += 0.15 * len(looks & hints) / len(looks) if looks else 0
            if any(item.strip().upper() not in asins for item in skus):
                score -= 0.1
            found.append((score, row, skus, asins))
    found.sort(key=lambda item: (-item[0], item[1].name, item[1].created_at, item[1].id))
    return [{
        "prop_id": str(row.id), "product_id": str(row.product_id), "name": row.name, "name_ar": row.name_ar, "variant": variant_label(row),
        "color_hex": row.color_hex, "photo_url": media_url(row.photo_path) if row.photo_path else None, "source_url": row.source_url,
        "asin": min(asins, default=None), "skus": skus, "match": max(0, min(100, round(score * 100))),
    } for score, row, skus, asins in found[:limit]]


async def link_sku(db: AsyncSession, template_id, payload: SkuLink, *, actor_user_id=None) -> dict:
    """Add a SKU of the file to the variant it is, under the template's merchant."""
    template = await load_template(db, template_id)
    prop = await db.get(ProductProp, payload.prop_id)
    if prop is None:
        raise LookupError("Variant not found.")
    sku = normalize_sku(payload.sku)
    owner = await db.scalar(select(ProductPropsMerchantsSku).where(func.lower(ProductPropsMerchantsSku.sku) == sku.lower()))
    if owner is None or owner.prop_id != prop.id or owner.merchant_id != template.merchant_id:  # else: linked already
        await set_audit_actor(db, str(actor_user_id) if actor_user_id else None)
        add_merchant_skus(db, prop, await validate_merchant_skus(db, [(template.merchant_id, sku)]))
        await db.flush()
    product = await db.get(Product, prop.product_id)
    return {"sku": sku, "prop_id": str(prop.id), "name": product.name, "name_ar": product.name_ar, "variant": variant_label(prop)}


async def unlink_sku(db: AsyncSession, template_id, sku: str, *, actor_user_id=None) -> None:
    """Take a SKU off its variant again (Undo). A variant always keeps one SKU."""
    template = await load_template(db, template_id)
    row = await db.scalar(select(ProductPropsMerchantsSku).where(
        func.lower(ProductPropsMerchantsSku.sku) == normalize_sku(sku).lower(), ProductPropsMerchantsSku.merchant_id == template.merchant_id))
    if row is None:
        raise LookupError("This SKU is not linked to a variant.")
    if not await db.scalar(select(func.count()).where(ProductPropsMerchantsSku.prop_id == row.prop_id, ProductPropsMerchantsSku.id != row.id)):
        raise FieldValueError("A variant needs at least one SKU. Change it in the product instead.", field="sku", reason="last_sku", values=[row.sku])
    await set_audit_actor(db, str(actor_user_id) if actor_user_id else None)
    await db.delete(row)
    await db.flush()


# ---------------------------------------------------------------- Amazon's listings report

async def link_listings(db: AsyncSession, template_id, filename: str, data: bytes, *, actor_user_id=None) -> dict:
    """Link every SKU of Amazon's listings file whose ASIN a variant has. SKUs that are on a variant already stay there;
    ASINs no variant has are listed. Answers how many were linked, and what was not."""
    template = await load_template(db, template_id)
    headers, body = await asyncio.to_thread(read_table, filename, data, ("seller-sku", "sku", "asin1", "asin"))
    plain = [re.sub(r"[^a-z0-9]", "", name.casefold()) for name in headers]

    def at(*names: str) -> int | None:
        return next((plain.index(name) for name in names if name in plain), None)

    sku_at, asin_at, title_at = at("sellersku", "sku", "msku", "merchantsku"), at("asin1", "asin", "childasin"), at("itemname", "productname", "title")
    if sku_at is None or asin_at is None:
        raise FieldValueError("This file has no SKU and ASIN columns. Use Amazon's All Listings or Inventory report.", field="file",
                              reason="no_listing_columns")
    listings = {}
    for row in body:
        sku, asin = " ".join((row[sku_at] or "").split()), (row[asin_at] or "").strip().upper()
        if sku and asin and len(sku) <= 100:
            listings.setdefault(sku.lower(), {"sku": sku, "asin": asin, "label": (row[title_at] or "") if title_at is not None else ""})

    owners, by_asin, props = {}, defaultdict(set), {}
    skus_of = defaultdict(list)
    for sku, prop_id in (await db.execute(select(ProductPropsMerchantsSku.sku, ProductPropsMerchantsSku.prop_id))).all():
        owners[sku.lower()] = prop_id
        skus_of[prop_id].append(sku)
    for prop in (await db.scalars(select(ProductProp))).all():
        props[prop.id] = prop
        for asin in asins_of(prop.source_url, skus_of[prop.id]):
            by_asin[asin].add(prop.id)

    linked, already, unknown, conflicts = [], 0, [], []
    for key, listing in listings.items():
        found = by_asin.get(listing["asin"], set())
        if owners.get(key) in found:
            already += 1
        elif not found:
            unknown.append(listing)
        elif key in owners or len(found) > 1:  # on another variant, or an ASIN two variants have
            conflicts.append(listing)
        else:
            linked.append((props[next(iter(found))], listing["sku"]))
    if linked:
        await set_audit_actor(db, str(actor_user_id) if actor_user_id else None)
        merchant = (await validate_merchant_skus(db, [(template.merchant_id, linked[0][1])]))[0][0]  # an active merchant
        for prop, sku in linked:
            add_merchant_skus(db, prop, [(merchant, sku)])
        await db.flush()
    return {"listings": len(listings), "linked": len(linked), "already": already, "unknown": unknown[:MAX_SHOWN], "unknown_total": len(unknown),
            "conflicts": conflicts[:MAX_SHOWN], "conflicts_total": len(conflicts)}


# ---------------------------------------------------------------- purchase prices

async def set_purchase_price(db: AsyncSession, payload: PurchasePriceIn, *, actor_user_id=None) -> None:
    """What these variants cost us: from the start of the month given, the months before it keep their price (and the
    ones after it a price typed for them); without a month, always. A price of None: the Stock In prices again."""
    wanted = list(dict.fromkeys(payload.prop_ids))
    if await db.scalar(select(func.count()).select_from(ProductProp).where(ProductProp.id.in_(wanted))) != len(wanted):
        raise LookupError("Variant not found.")
    period = month_period(payload.month)
    history = defaultdict(dict)
    for row in (await db.scalars(select(AccountingPurchasePrice).where(AccountingPurchasePrice.prop_id.in_(wanted)).with_for_update())).all():
        history[row.prop_id][row.starts_on] = row.price
    for prop_id in wanted:
        saved = history[prop_id]
        typed = {**saved, period[0].date(): payload.price} if period else {ALWAYS: payload.price}
        kept, last = {}, None
        for starts_on in sorted(typed):  # a price that repeats the one before it says nothing new
            if typed[starts_on] != last:
                kept[starts_on] = last = typed[starts_on]
        gone = [starts_on for starts_on in saved if starts_on not in kept]
        if gone:
            await db.execute(delete(AccountingPurchasePrice).where(AccountingPurchasePrice.prop_id == prop_id, AccountingPurchasePrice.starts_on.in_(gone)))
        changed = [{"prop_id": prop_id, "starts_on": starts_on, "price": price, "updated_by": UUID(str(actor_user_id)) if actor_user_id else None,
                    "updated_at": utcnow()} for starts_on, price in kept.items() if starts_on not in saved or saved[starts_on] != price]
        if changed:
            statement = insert(AccountingPurchasePrice).values(changed)
            await db.execute(statement.on_conflict_do_update(index_elements=["prop_id", "starts_on"], set_={
                key: statement.excluded[key] for key in ("price", "updated_by", "updated_at")}))
