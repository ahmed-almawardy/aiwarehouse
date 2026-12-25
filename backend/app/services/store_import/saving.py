"""Confirm: save an import's products for its dealer, each product in its own transaction.

* A new product is created like Add product: its included variants with their photos, the dealer's SKU on each, a
  barcode, its opening stock; the dealer is the product's "merchant from".
* A product AI Warehouse has is updated: the details the store gave (an empty one never clears a field), new variants
  added, and on an existing variant its quantity (logged as a correction) and its price (the units in stock now are
  repriced) when those changes are applied. Its photos stay as they are.
* Every product and variant saved gets a "new" / "updated" mark (ImportMark): each person sees the badge until they open
  the product. A product that fails keeps its error on the preview; the others are saved.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.entities import (
    ImportMark,
    Product,
    ProductProp,
    StockReceipt,
    StoreImport,
    StoreImportItem,
    initial_product_status,
)
from app.services.catalog import set_audit_actor
from app.services.inventory import create_product_prop_batch, update_product_prop_fields
from app.services.media import add_media, sync_product_cover
from app.services.product_categories import resolve_category
from app.services.stock_pricing import STOCK_IN_TYPES
from app.services.storage import copy_into_product_media

from . import drafts
from .runner import photo_folder

logger = logging.getLogger("app.store_import")


def _text(value) -> str | None:
    value = str(value).strip() if value is not None else ""
    return value or None


def included(data: dict) -> list[dict]:
    return [variant for variant in data["variants"] if variant.get("include", True)]


async def recheck_all(db: AsyncSession, store_import: StoreImport) -> list[StoreImportItem]:
    """Check every item to be saved again (another product may have taken a SKU or name since); also against each
    other (two products of the import with one SKU)."""
    items = [item for item in store_import.items if item.status == "ready" and item.data.get("include", True)]
    counts: dict[str, int] = {}
    for item in items:
        for variant in included(item.data):
            if not variant.get("existing_id") and (sku := (variant.get("sku") or "").strip().lower()):
                counts[sku] = counts.get(sku, 0) + 1
    repeated = {sku for sku, count in counts.items() if count > 1}
    for item in items:
        data = {**item.data}
        await drafts.load_current(db, data)
        await drafts.check(db, data, others=repeated)
        item.data, item.outcome = data, drafts.outcome(data)
    return items


async def save_item(db: AsyncSession, store_import: StoreImport, item: StoreImportItem, actor_user_id) -> None:
    """Save one product (the caller commits)."""
    data = item.data
    await set_audit_actor(db, str(actor_user_id) if actor_user_id else None)
    marks: list[tuple[UUID, UUID | None, str]] = []  # (product, variant or None, "new" / "updated")
    existing = bool(data.get("product_id"))
    if existing:
        product = await db.scalar(select(Product).where(Product.id == UUID(data["product_id"])).options(selectinload(Product.product_props)))
        if product is None:
            raise ValueError("The product this import updates was deleted.")
        found = drafts.changes(data)
        for field in found["product"]:
            value = data["product"][field]
            if field == "category":
                category = await resolve_category(db, value)
                if product.category_id != category.id:
                    product.subcategory_id = None
                product.category_row = category
            else:
                setattr(product, field, _text(value))
        for variant in included(data):
            if variant.get("existing_id") and await _update_variant(db, product, variant, found["variants"].get(variant["key"], []), actor_user_id):
                marks.append((product.id, UUID(variant["existing_id"]), "updated"))
            if variant.get("existing_id") and store_link(variant):  # where it was imported from last (not an update)
                await db.execute(update(ProductProp).where(ProductProp.id == UUID(variant["existing_id"])).values(source_url=store_link(variant)))
    else:
        product = Product(
            name=_text(data["product"]["name"]), name_ar=_text(data["product"]["name_ar"]), brand=_text(data["product"]["brand"]),
            category_row=await resolve_category(db, data["product"]["category"]), fn_sku=_text(data["product"]["fn_sku"]),
            description_en=_text(data["product"]["description_en"]), description_ar=_text(data["product"]["description_ar"]),
            merchant_id=store_import.merchant_id,
            status=initial_product_status(sum(int(variant.get("quantity") or 0) for variant in included(data))),
        )
        db.add(product)
        await db.flush()
    for index, variant in enumerate(included(data), start=1):
        if not variant.get("existing_id"):
            prop = await _create_variant(db, store_import, product, variant, index, actor_user_id)
            marks.append((product.id, prop.id, "new"))
    # The product: "new" when created; "updated" when its details changed or a variant was added or changed.
    if not existing:
        marks.append((product.id, None, "new"))
    elif marks or found["product"]:
        marks.append((product.id, None, "updated"))
    await sync_product_cover(db, product.id)
    if not data.get("product_id"):
        from app.api.products import _assign_primary_barcode
        await _assign_primary_barcode(db, product, None, None)
    for product_id, prop_id, mark in dict.fromkeys(marks):
        db.add(ImportMark(product_id=product_id, product_prop_id=prop_id, kind=mark, store_import_id=store_import.id))
    item.status, item.product_id = "saved", product.id


def store_link(variant: dict) -> str | None:
    """The variant's page in the store (an https address only), kept with the saved variant."""
    link = _text(variant.get("source_url"))
    return link[:1000] if link.startswith("https://") else None


async def _create_variant(db: AsyncSession, store_import: StoreImport, product: Product, variant: dict, index: int, actor_user_id) -> ProductProp:
    prop = await create_product_prop_batch(
        db, product, price=variant["price"], quantity=int(variant.get("quantity") or 0),
        color_name=variant["color_name"], color_hex=variant["color_hex"].upper(),
        description_ar=_text(variant.get("description_ar")), description_en=_text(variant.get("description_en")),
        merchant_skus=[(store_import.merchant_id, variant["sku"])],
        set_of=int(variant["set_of"]) if _text(variant.get("set_of")) else None,
        style=_text(variant.get("style")), size=_text(variant.get("size")), label=_text(variant.get("label")),
        fn_sku=_text(variant.get("fn_sku")),
        actor_user_id=str(actor_user_id) if actor_user_id else None, movement_type="initial_batch",
        note="Imported from a store.",
    )
    prop.source_url = store_link(variant)
    folder = photo_folder(store_import.id)
    for photo in variant.get("photos") or []:
        source = folder / str(photo.get("file") or "")
        if photo.get("file") and source.is_file():
            path = copy_into_product_media(source, str(product.id), f"variant-{index}-{uuid4().hex}.jpg")
            await add_media(db, product.id, prop, kind="photo", path=path, actor_user_id=actor_user_id)
    return prop


async def _update_variant(db: AsyncSession, product: Product, variant: dict, fields: list[str], actor_user_id) -> bool:
    """The changed details of an existing variant, and its quantity / price when applied. True when anything changed."""
    details = {field: variant[field] for field in fields if field in drafts.VARIANT_FIELDS}
    quantity = int(variant["quantity"]) if "quantity" in fields and variant.get("apply_quantity") else None
    price = Decimal(str(variant["price"])) if "price" in fields and variant.get("apply_price") else None
    if not details and quantity is None and price is None:
        return False
    keyword = {key: (value if key not in ("set_of",) else (int(value) if _text(value) else None)) for key, value in details.items()}
    if "color_hex" in keyword:
        keyword["color_hex"] = keyword["color_hex"].upper()
    await update_product_prop_fields(db, product, UUID(variant["existing_id"]), quantity=quantity,
                                     actor_user_id=str(actor_user_id) if actor_user_id else None, **keyword)
    if price is not None:
        # The units in stock now are repriced at the store's price (their stock rows), and so is the variant's own.
        await db.execute(update(StockReceipt).where(
            StockReceipt.product_prop_id == UUID(variant["existing_id"]), StockReceipt.receipt_type.in_(STOCK_IN_TYPES),
            StockReceipt.remaining_quantity > 0,
        ).values(unit_price=price))
        await db.execute(update(ProductProp).where(ProductProp.id == UUID(variant["existing_id"])).values(price=price))
    return True


async def save(session_factory, import_id, actor_user_id, *, only_complete: bool = False) -> dict:
    """Save the import's products (Confirm, or Auto-confirm with ``only_complete``: what has no error or missing field;
    the rest waits on the preview). Answers {"saved": n, "failed": n, "left": n}. Whatever happens, the import does not
    stay "saving" (edits wait while it is): it goes back to "ready", with the products not saved yet still there."""
    try:
        return await _save(session_factory, import_id, actor_user_id, only_complete=only_complete)
    except Exception:
        async with session_factory() as db:
            store_import = await db.get(StoreImport, UUID(str(import_id)))
            if store_import is not None and store_import.status == "saving":
                store_import.status = "ready"
                await db.commit()
        raise


async def _save(session_factory, import_id, actor_user_id, *, only_complete: bool) -> dict:
    async with session_factory() as db:
        store_import = await db.scalar(select(StoreImport).where(StoreImport.id == UUID(str(import_id)))
                                       .options(selectinload(StoreImport.items)))
        if store_import is None:
            return {"saved": 0, "failed": 0, "left": 0}
        items = await recheck_all(db, store_import)
        await db.commit()
        todo = [item.id for item in items if drafts.state_of(item.data) == "ready"]
        if not only_complete and len(todo) != len(items):  # Confirm is refused while something is red or yellow
            store_import.status = "ready"
            await db.commit()
            return {"saved": 0, "failed": 0, "left": len(items)}
    saved = failed = 0
    for item_id in todo:
        async with session_factory() as db:
            store_import = await db.get(StoreImport, UUID(str(import_id)))
            item = await db.get(StoreImportItem, item_id)
            try:
                await save_item(db, store_import, item, actor_user_id)
                await db.commit()
                saved += 1
            except Exception as error:  # noqa: BLE001 - one product failing never stops the others
                await db.rollback()
                logger.warning("store import %s: product %s not saved: %s", import_id, item_id, error)
                item = await db.get(StoreImportItem, item_id)
                data = dict(item.data)
                data["check"] = {**(data.get("check") or {}), "errors": {**((data.get("check") or {}).get("errors") or {}),
                                                                       "product.save": "save_failed"},
                                 "save_message": str(error)[:300]}
                item.data = data
                await db.commit()
                failed += 1
    async with session_factory() as db:
        store_import = await db.scalar(select(StoreImport).where(StoreImport.id == UUID(str(import_id)))
                                       .options(selectinload(StoreImport.items)))
        left = [item for item in store_import.items if item.status == "ready" and item.data.get("include", True)]
        store_import.status = "ready" if left else "saved"
        if saved:
            store_import.saved_at = datetime.now(timezone.utc)
        await db.commit()
    return {"saved": saved, "failed": failed, "left": len(left)}
