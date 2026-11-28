"""Sell (unstock) a product's units to a merchant, oldest batch first.

A sale permanently removes units from inventory: the *original* batch (ProductProp)
and the product aggregate go down. No batch is ever created or repriced: the sale price
and total are recorded on the ``sale`` stock movement note, so the units left in stock
keep their price. Per batch the sale reuses the existing inventory operations, so ledger
rows, locking and invariants are identical to the other stock commands:

1. units the merchant does not hold yet are first allocated to it (``stock_allocation``)
2. the sold units are then removed from the merchant's balance (``sale``); a merchant
   balance that reaches zero is deleted, so no "0 units" row is left on the dashboard

Rules: no quantity -> the first batch with stock (or every batch of the requested
color); a quantity -> oldest batches first, spilling into the next batch; a color
the product does not have -> nothing is sold and the available colors are listed.
Units held by *other* merchants are never sold.
"""
from __future__ import annotations

import difflib
import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.permissions import can_manage_stock
from app.db.repo import get_props, select_product_merchant_stock_forupdate
from app.db.session import AsyncSessionLocal
from app.models.entities import Merchant, Product, ProductMerchantStock, ProductProp
from app.services.catalog import get_product, serialize_product, set_audit_actor
from app.services.inventory import (
    allocate_unassigned_stock, apply_merchant_stock_delta, validate_currency, validate_price,
)
from app.services.product_command_rules import normalize_command_text, resolve_color_hex
from app.services.unstock_command import sale_words

_AR_COLORS = {
    "اسود": "black", "ابيض": "white", "احمر": "red", "ازرق": "blue", "اخضر": "green", "اصفر": "yellow",
    "برتقالي": "orange", "بنفسجي": "purple", "وردي": "pink", "بني": "brown", "رمادي": "gray", "grey": "gray",
    "فضي": "silver", "ذهبي": "gold", "بيج": "beige", "كحلي": "navy",
}
_MERCHANT_ALIASES = {"نون": "noon", "امازون": "amazon", "جوميا": "jumia", "الموقع": "website"}
_TO_WORDS = {"to", "for", "at", "الي", "عند", "ل", "للتاجر"}


def _say(lang: str, english: str, arabic: str) -> str:
    return arabic if lang == "ar" else english


def _words(text: str | None) -> list[str]:
    return [w for w in re.split(r"[\s,،;:()\-_/]+", normalize_command_text(text or "").casefold()) if w]


def color_matches(prop: ProductProp, phrase: str, color_hex: str | None) -> bool:
    """Whole-word color match (``white`` matches ``Pearl White``; Arabic names are mapped), or equal HEX."""
    if color_hex and (prop.color_hex or "").upper() == color_hex.upper():
        return True
    if not phrase:
        return False
    named = lambda text: {_AR_COLORS.get(w, w) for w in _words(text)}
    if named(phrase) <= named(prop.color_name):
        return True
    mapped_hex = resolve_color_hex(phrase)
    return bool(mapped_hex and (prop.color_hex or "").upper() == mapped_hex)


def resolve_merchant(rest_text: str, merchants: list[Merchant]) -> tuple[Merchant | None, list[Merchant], list[str]]:
    """Find the merchant named in the message: (merchant, ambiguous candidates, words left over).

    Matches the full name/slug as whole words (longest first), then a name's first word
    (``amazon`` -> ``Amazon Egypt``), then a close spelling of the word after "to" (``noone`` -> ``Noon``).
    """
    # Arabic attaches "to" as a prefix: لنون = ل + نون.
    words = [_MERCHANT_ALIASES.get(w) or _MERCHANT_ALIASES.get(w[1:] if w.startswith("ل") else "", w) for w in _words(rest_text)]

    def drop(sequence: list[str]) -> list[str] | None:
        """``words`` without the first whole-word occurrence of ``sequence``, or None if absent."""
        for i in range(len(words) - len(sequence) + 1):
            if words[i:i + len(sequence)] == sequence:
                return words[:i] + words[i + len(sequence):]
        return None

    hits: list[tuple[int, Merchant, list[str]]] = []
    for merchant in merchants:
        for key in (_words(merchant.name), _words(merchant.slug), _words(merchant.name)[:1]):
            if key and drop(key) is not None:
                hits.append((len(key), merchant, key))
                break
    if hits:
        best = max(score for score, _, _ in hits)
        top = [(m, key) for score, m, key in hits if score == best]
        if len(top) > 1:
            return None, [m for m, _ in top], words
        return top[0][0], [], drop(top[0][1]) or []

    for index, word in enumerate(words[:-1]):  # fuzzy: the word after "to"/"for"/...
        if word in _TO_WORDS:
            names = {(_words(m.name) or [""])[0]: m for m in merchants}
            close = difflib.get_close_matches(words[index + 1], list(names), n=1, cutoff=0.75)
            if close:
                return names[close[0]], [], words[:index + 1] + words[index + 2:]
    return None, [], words


def _sellable(prop: ProductProp, held_by_all: int, held_by_merchant: int) -> int:
    """Units of the batch that may be sold to the merchant: not held by any *other* merchant."""
    return max(int(prop.quantity or 0) - (held_by_all - held_by_merchant), 0)


def _color_list(props: list[ProductProp]) -> str:
    seen: dict[str, str] = {}
    for prop in props:
        seen.setdefault((prop.color_name or "").strip().casefold(), prop.color_name)
    return ", ".join(seen.values()) or "-"


async def sell_product_stock(db: AsyncSession, product_id: str, *, command: dict, actor_user_id: str | None) -> dict:
    """Plan and apply one sale inside the caller's transaction (the caller commits on ``sold``)."""
    lang = command.get("lang", "en")

    print(f'{command=}')
    def result(status: str, english: str, arabic: str, **extra) -> dict:
        return {"status": status, "message": _say(lang, english, arabic), **extra}

    merchants = list((await db.scalars(
        select(Merchant).where(Merchant.is_active.is_(True)).order_by(Merchant.name)
    )).all())
    merchant, ambiguous, left = resolve_merchant(command.get("rest_text", ""), merchants)
    names = ", ".join(m.name for m in (ambiguous or merchants)) or "-"
    if ambiguous:
        return result("needs_clarification", f"Several merchants match: {names}. Which one?",
                      f"عدة تجار يطابقون الاسم: {names}. أيهم تقصد؟")
    if merchant is None:
        return result("needs_clarification", f"Which merchant should I sell to? Active merchants: {names}. Nothing was sold.",
                      f"لأي تاجر تريد البيع؟ التجار المتاحون: {names}. لم يتم بيع أي شيء.")

    price = validate_price(command["sale_unit_price"]) if command.get("sale_unit_price") is not None else None
    currency = validate_currency(command.get("currency") or settings.product_currency)

    product = await db.scalar(select(Product).where(Product.id == UUID(str(product_id))).with_for_update())
    if product is None: return result("rejected", "Product not found.", "لم يتم العثور على المنتج.")
    await set_audit_actor(db, actor_user_id)
    props: list[ProductProp] = await get_props(db, product)
    held_all: dict[UUID, int] = {}
    held_mine: dict[UUID, int] = {}
    product_merchants: list[ProductMerchantStock] = await select_product_merchant_stock_forupdate(db, product)
    print('A')
    print(f'{product_merchants=}')

    for row in product_merchants:
        held_all[row.product_prop_id] = held_all.get(row.product_prop_id, 0) + int(row.quantity)
        if row.merchant_id == merchant.id: held_mine[row.product_prop_id] = int(row.quantity)

    def sellable(prop: ProductProp) -> int:
        return _sellable(prop, held_all.get(prop.id, 0), held_mine.get(prop.id, 0))

    in_stock = [p for p in props if sellable(p) > 0]
    color_phrase = " ".join(sale_words(" ".join(left)))
    color_hex = command.get("color_hex")
    color_label = color_phrase or color_hex
    pool = props

    print('B')
    print(f'{in_stock=}')
    print(f'{color_label=}')
    print(f'{pool=}')

    if color_label:
        pool = [p for p in props if color_matches(p, color_phrase, color_hex)]
        if not pool:
            return result("rejected", f"This product has no '{color_label}' color. Available colors: {_color_list(in_stock or props)}. Nothing was sold.",
                          f"لا يوجد لون «{color_label}» لهذا المنتج. الألوان المتاحة: {_color_list(in_stock or props)}. لم يتم بيع أي شيء.")

    live = [p for p in pool if sellable(p) > 0]
    if not live:
        return result("rejected", f"No units are available to sell{f' in {color_label}' if color_label else ''}. Colors in stock: {_color_list(in_stock)}. Nothing was sold.",
                      f"لا توجد وحدات متاحة للبيع{f' باللون {color_label}' if color_label else ''}. الألوان المتوفرة: {_color_list(in_stock)}. لم يتم بيع أي شيء.")

    quantity = command.get("sale_quantity")
    print('C')
    print(f'{quantity=}')
    if quantity is None:  # whole batches: every batch of the color, otherwise only the first batch
        plan = [(p, sellable(p)) for p in (live if color_label else live[:1])]
    else:
        plan, need = [], int(quantity)
        for prop in live:
            take = min(sellable(prop), need)
            plan.append((prop, take))
            need -= take
            if need == 0:
                break
        if need:
            return result("rejected", f"Only {quantity - need} unit(s) are available to sell{f' in {color_label}' if color_label else ''}; {quantity} were requested. Nothing was sold.",
                          f"المتاح للبيع {quantity - need} وحدة فقط{f' باللون {color_label}' if color_label else ''} والمطلوب {quantity}. لم يتم بيع أي شيء.")

    print('D')
    movements = []
    print('1')
    for prop, take in plan:
        unit_price, unit_currency = (price, currency) if price is not None else (prop.price, prop.currency)
        note = (f"Sold {take} unit(s) to {merchant.name} at {unit_price:.2f} {unit_currency} per unit, "
                f"total {unit_price * take:.2f} {unit_currency}"
                + ("" if price is None else f" (batch price {prop.price:.2f} {prop.currency})"))
        if take > held_mine.get(prop.id, 0):  # first hand the missing units to the merchant, then sell them
            await allocate_unassigned_stock(
                db, product, merchant_identifier=merchant.id, quantity=take - held_mine.get(prop.id, 0),
                product_prop_id=prop.id, actor_user_id=actor_user_id, note=f"Allocated to {merchant.name} for sale.",
            )
        sold = await apply_merchant_stock_delta(
            db, product, merchant_identifier=merchant.id, quantity_delta=-take, product_prop_id=prop.id,
            actor_user_id=actor_user_id, note=note, movement_type="sale", price=price
        )
        print(f'{sold=}')
        if sold["quantity_after"] == 0:  # the units left the merchant balance: drop the empty row
            empty = await db.scalar(select(ProductMerchantStock).where(
                ProductMerchantStock.product_prop_id == prop.id, ProductMerchantStock.merchant_id == merchant.id))
            if empty is not None and int(empty.quantity) == 0:
                await db.delete(empty)
        movements.append({
            "product_prop_id": str(prop.id), "merchant_id": str(merchant.id), "merchant_name": merchant.name,
            "quantity_delta": -take, "sale_unit_price": f"{unit_price:.2f}", "sale_total": f"{unit_price * take:.2f}",
            "merchant_quantity_before": sold["quantity_before"], "merchant_quantity_after": sold["quantity_after"], "batch_quantity": sold["batch_quantity"],
            "price": sold["price"], "currency": sold["currency"],
            "color_name": sold["color_name"], "color_hex": sold["color_hex"],
        })

    total = sum(take for _, take in plan)
    lines_en = "; ".join(f"{-m['quantity_delta']} from the {m['color_name']} batch ({m['price']} {m['currency']}, {m['batch_quantity']} left)" for m in movements)
    lines_ar = "؛ ".join(f"{-m['quantity_delta']} من دفعة {m['color_name']} ({m['price']} {m['currency']}، المتبقي {m['batch_quantity']})" for m in movements)
    sale_total = sum(Decimal(m["sale_total"]) for m in movements)
    price_en = f" Sale price: {price} {currency} per unit, total {sale_total:.2f} {currency}." if price is not None else ""
    price_ar = f" سعر البيع: {price} {currency} للوحدة، الإجمالي {sale_total:.2f} {currency}." if price is not None else ""


    return result(
        "sold",
        f"Sold {total} unit(s) of {product.name} to {merchant.name}: {lines_en}.{price_en} Total stock left: {product.quantity}.",
        f"تم بيع {total} وحدة من {product.name} إلى {merchant.name}: {lines_ar}.{price_ar} إجمالي المخزون المتبقي: {product.quantity}.",
        stock_movements=movements, quantity_sold=total, quantity_after=int(product.quantity or 0),
        sale_unit_price=str(price) if price is not None else None, sale_currency=currency if price is not None else None,
        sale_total=f"{sale_total:.2f}" if price is not None else None,
    )


async def run_sale(product_id: str, command: dict, *, role: str, actor_user_id: str | None) -> dict:
    """Permission check + one transaction around ``sell_product_stock``; returns the chat result payload."""
    lang = command.get("lang", "en")
    if not can_manage_stock(role):
        return {"status": "permission_denied", "message": _say(
            lang, "Only Admin and Dev accounts can sell or unstock inventory. Nothing was changed.",
            "بيع المخزون أو سحبه متاح لحسابات Admin وDev فقط. لم يتم تغيير أي مخزون.")}
    try:
        async with AsyncSessionLocal() as db:
            outcome = await sell_product_stock(db, product_id, command=command, actor_user_id=actor_user_id)
            if outcome["status"] == "sold":
                await db.commit()
                outcome["product"] = serialize_product(await get_product(db, str(product_id)))
            return outcome
    except ValueError as exc:  # raised before/while mutating: the session is rolled back on exit
        return {"status": "rejected", "message": _say(lang, f"Nothing was sold: {exc}", f"لم يتم البيع: {exc}")}
