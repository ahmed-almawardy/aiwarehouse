"""A store product as an editable draft, matched to what AI Warehouse already has, and checked.

``data`` of a StoreImportItem::

    {"include": True, "source": "amazon", "notes": [...],
     "product": {name, name_ar, brand, category, description_en, description_ar, fn_sku},
     "variants": [{key, include, sku, sku_generated, color_name, color_hex, style, size, label, price, quantity, set_of, fn_sku,
                   description_en, description_ar, photos: [{url, file}], source_url, existing_id, apply_quantity,
                   apply_price}],
     "product_id": <the product it updates> | None,
     "current": {product fields, "variants": {existing_id: {fields, "price", "quantity"}}},   # what AI Warehouse has
     "check": {"errors": {path: reason}, "missing": [path]}}

Paths are "product.<field>" and "variants.<key>.<field>"; reasons are i18n codes. A missing required field is yellow on
the preview, an error red. Only an included product and its included variants are checked and saved.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Product, ProductProp, ProductPropsMerchantsSku
from app.services.product_identity import find_same_product
from app.services.product_import.colors import picker_name
from app.services.stock_pricing import newest_stock_prices

PRODUCT_FIELDS = ("name", "name_ar", "brand", "category", "description_en", "description_ar", "fn_sku")
VARIANT_FIELDS = ("color_name", "color_hex", "style", "size", "label", "set_of", "fn_sku", "description_en", "description_ar")
REQUIRED_PRODUCT = ("name", "name_ar", "category", "description_en", "description_ar")
REQUIRED_VARIANT = ("sku", "color_name", "color_hex", "price", "quantity", "description_en", "description_ar")
LIMITS = {"name": 255, "name_ar": 255, "brand": 160, "category": 80, "description_en": 5000, "description_ar": 5000,
          "fn_sku": 40, "color_name": 80, "style": 80, "size": 40, "label": 80, "sku": 100}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_WHOLE = re.compile(r"^\d{1,9}$")
_PRICE = re.compile(r"^\d{1,10}(\.\d{1,2})?$")


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def colour_name(variant: dict) -> str:
    """The store's colour name (Arabic when it has it). Only a colour: the store's other choices ("2" of "Number of
    Items", "512 GB") are the variant's label, its size or its style, never part of its colour name."""
    return _text(variant.get("color_name_ar") or variant.get("color_name"))[:80]


def draft_from(result: dict, *, auto_confirm: bool) -> dict:
    """The draft of one imported product (``product_import.result``): every field the store showed; a variant follows
    the product's descriptions; its photos are the store's addresses until they are downloaded (``file``)."""
    description_en, description_ar = _text(result.get("description_en")), _text(result.get("description_ar"))
    variants = []
    for index, item in enumerate(result.get("variants") or [], start=1):
        photos = item.get("photos") or (result.get("photos") if len(result.get("variants") or []) == 1 else []) or []
        variants.append({
            "key": f"v{index}", "include": True, "sku": _text(item.get("sku")), "sku_generated": bool(item.get("sku_generated")),
            "color_name": colour_name(item), "color_hex": _text(item.get("color_hex")).upper(),
            "style": _text(item.get("style"))[:80], "size": _text(item.get("size"))[:40], "label": _text(item.get("label"))[:80],
            "price": _text(item.get("price")), "quantity": "" if item.get("quantity") is None else str(item["quantity"]),
            "set_of": "", "fn_sku": "", "description_en": description_en, "description_ar": description_ar,
            "photos": [{"url": url, "file": None} for url in photos[:20]],
            # The variant's page in the store, kept with the variant when saved (to open the original).
            "source_url": _text(item.get("url")) or _text(result.get("url")),
            "existing_id": None, "apply_quantity": auto_confirm, "apply_price": auto_confirm,
        })
    return {
        "include": True, "source": result.get("source"), "notes": result.get("notes") or [],
        "product": {"name": _text(result.get("name")), "name_ar": _text(result.get("name_ar")), "brand": _text(result.get("brand")),
                    "category": _text(result.get("category")), "description_en": description_en,
                    "description_ar": description_ar, "fn_sku": ""},
        "variants": variants, "product_id": None, "current": None, "check": {"errors": {}, "missing": []},
    }


def name_colours(data: dict) -> None:
    """A new variant with a colour but no colour name (the store showed none) is named as the colour picker names it
    (Add / Edit product); a variant AI Warehouse has keeps its own name."""
    for variant in data["variants"]:
        if not variant.get("existing_id") and not _text(variant.get("color_name")) and _HEX.match(_text(variant.get("color_hex"))):
            variant["color_name"] = picker_name(variant["color_hex"])


def variant_keys(data: dict) -> list[str]:
    return [_text(variant.get("sku")).lower() for variant in data.get("variants") or [] if _text(variant.get("sku"))]


# ---- what AI Warehouse already has ------------------------------------------------------------------------------------

async def match(db: AsyncSession, data: dict) -> None:
    """Find the product this draft updates: the one owning its variants' SKUs (SKUs are unique in AI Warehouse), else
    the product with the same name and brand. Each variant whose SKU exists is that variant (``existing_id``)."""
    skus = variant_keys(data)
    owners: dict[str, tuple[UUID, UUID]] = {}
    if skus:
        rows = (await db.execute(
            select(func.lower(ProductPropsMerchantsSku.sku), ProductProp.id, ProductProp.product_id)
            .join(ProductProp, ProductProp.id == ProductPropsMerchantsSku.prop_id)
            .where(func.lower(ProductPropsMerchantsSku.sku).in_(skus))
        )).all()
        owners = {sku: (prop_id, product_id) for sku, prop_id, product_id in rows}
    product_ids = {product_id for _, product_id in owners.values()}
    product_id = next(iter(product_ids)) if len(product_ids) == 1 else None
    if product_id is None and not product_ids and data["product"]["name"]:
        same = await find_same_product(db, data["product"]["name"], data["product"]["brand"] or None)
        product_id = same.id if same is not None else None
    data["product_id"] = str(product_id) if product_id else None
    data["owners"] = {sku: str(product) for sku, (_, product) in owners.items()}  # several products: an error (checked)
    for variant in data["variants"]:
        owner = owners.get(_text(variant.get("sku")).lower())
        variant["existing_id"] = str(owner[0]) if owner and product_id and owner[1] == product_id else None
    await load_current(db, data)


async def load_current(db: AsyncSession, data: dict) -> None:
    """What the matched product has now (to show the changes, and to know which ones there are)."""
    if not data.get("product_id"):
        data["current"] = None
        return
    product = await db.get(Product, UUID(data["product_id"]))
    if product is None:
        data["product_id"], data["current"] = None, None
        for variant in data["variants"]:
            variant["existing_id"] = None
        return
    ids = [UUID(variant["existing_id"]) for variant in data["variants"] if variant.get("existing_id")]
    props = (await db.scalars(select(ProductProp).where(ProductProp.id.in_(ids)))).all() if ids else []
    prices = await newest_stock_prices(db, [prop.id for prop in props])
    data["current"] = {
        **{field: _text(getattr(product, field, None)) for field in PRODUCT_FIELDS},
        "variants": {str(prop.id): {
            **{field: _text(getattr(prop, field, None)) for field in VARIANT_FIELDS},
            "price": prices.get(str(prop.id), format(Decimal(str(prop.price or 0)), ".2f")), "quantity": str(int(prop.quantity or 0)),
        } for prop in props},
    }


def changes(data: dict) -> dict:
    """What saving changes on the matched product: {"product": [field], "variants": {key: [field]}, "new_variants": [key]}.
    An empty imported value never clears what AI Warehouse has; quantity and price count only when applied."""
    current = data.get("current")
    if not current:
        return {"product": [], "variants": {}, "new_variants": []}
    product = [field for field in PRODUCT_FIELDS if _text(data["product"].get(field)) and _text(data["product"].get(field)) != current.get(field, "")]
    variants, new = {}, []
    for variant in data["variants"]:
        if not variant.get("include", True):
            continue
        if not variant.get("existing_id"):
            new.append(variant["key"])
            continue
        before = current["variants"].get(variant["existing_id"], {})
        fields = [field for field in VARIANT_FIELDS if _text(variant.get(field)) and _text(variant.get(field)) != before.get(field, "")]
        if _text(variant.get("quantity")) and _text(variant.get("quantity")) != before.get("quantity"):
            fields.append("quantity")
        if _price(variant.get("price")) is not None and _price(variant.get("price")) != _price(before.get("price")):
            fields.append("price")
        if fields:
            variants[variant["key"]] = fields
    return {"product": product, "variants": variants, "new_variants": new}


def outcome(data: dict) -> str:
    """"new", "updated" (anything differs, a quantity or price not applied yet included: it is listed to be decided)
    or "unchanged"."""
    if not data.get("product_id"):
        return "new"
    found = changes(data)
    return "updated" if found["product"] or found["new_variants"] or any(found["variants"].values()) else "unchanged"


def _price(value) -> Decimal | None:
    try:
        return Decimal(_text(value)).quantize(Decimal("0.01")) if _text(value) else None
    except InvalidOperation:
        return None


# ---- checks -------------------------------------------------------------------------------------------------------

def check_fields(data: dict) -> dict:
    """Errors (red) and missing required fields (yellow) that need nothing but the draft."""
    errors: dict[str, str] = {}
    missing: list[str] = []
    product = data["product"]
    for field in REQUIRED_PRODUCT:
        if not _text(product.get(field)):
            missing.append(f"product.{field}")
    for field, limit in LIMITS.items():
        if field in product and len(_text(product.get(field))) > limit:
            errors[f"product.{field}"] = "too_long"
    included = [variant for variant in data["variants"] if variant.get("include", True)]
    if not included:
        errors["product.variants"] = "no_variants"
    seen: set[str] = set()
    for variant in included:
        path = f"variants.{variant['key']}"
        existing = bool(variant.get("existing_id"))
        # An existing variant keeps what the store does not give; only a quantity or price being applied needs a value.
        required = [field for field in ("quantity", "price") if variant.get(f"apply_{field}")] if existing else REQUIRED_VARIANT
        for field in required:
            if not _text(variant.get(field)):
                missing.append(f"{path}.{field}")
        if not existing and not any(photo.get("file") for photo in variant.get("photos") or []):
            missing.append(f"{path}.photos")
        for field, limit in LIMITS.items():
            if field in variant and len(_text(variant.get(field))) > limit:
                errors[f"{path}.{field}"] = "too_long"
        price, quantity, hex_, set_of = (_text(variant.get(name)) for name in ("price", "quantity", "color_hex", "set_of"))
        if price and not _PRICE.match(price):
            errors[f"{path}.price"] = "price_invalid"
        if quantity and not _WHOLE.match(quantity):
            errors[f"{path}.quantity"] = "quantity_invalid"
        if hex_ and not _HEX.match(hex_):
            errors[f"{path}.color_hex"] = "color_invalid"
        if set_of and (not _WHOLE.match(set_of) or int(set_of) < 1):
            errors[f"{path}.set_of"] = "set_of_invalid"
        sku = _text(variant.get("sku")).lower()
        if sku and sku in seen:
            errors[f"{path}.sku"] = "sku_repeated"
        seen.add(sku)
    return {"errors": errors, "missing": missing}


async def check(db: AsyncSession, data: dict, *, others: set[str] | None = None) -> dict:
    """Every check: the draft's own, then against AI Warehouse (a SKU of another product, a name and brand that another
    product has) and against the import's other products (``others``: SKUs they will save)."""
    result = check_fields(data)
    errors = result["errors"]
    owners = data.get("owners") or {}
    if len({product for product in owners.values()}) > 1:
        errors["product.variants"] = "variants_of_several_products"
    for variant in data["variants"]:
        if not variant.get("include", True):
            continue
        sku = _text(variant.get("sku")).lower()
        owner = owners.get(sku)
        if sku and owner and owner != data.get("product_id"):
            errors[f"variants.{variant['key']}.sku"] = "sku_taken"
        elif sku and not variant.get("existing_id") and others and sku in others:
            errors[f"variants.{variant['key']}.sku"] = "sku_in_import"
    name = data["product"].get("name")
    if name:
        same = await find_same_product(db, name, data["product"].get("brand") or None, exclude_id=data.get("product_id"))
        if same is not None:
            errors["product.name"] = "duplicate_product"
    data["check"] = result
    return result


def state_of(data: dict) -> str:
    """"error" (red), "missing" (yellow) or "ready"."""
    found = data.get("check") or {}
    return "error" if found.get("errors") else "missing" if found.get("missing") else "ready"
