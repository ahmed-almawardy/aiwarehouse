"""Add store (Admin / Dev): import every product of store pages for one dealer, check them on the preview, save them.

POST   /api/v1/store-imports/batch                  {links: [{url, dealer?, auto_confirm}]} -> independent import IDs
POST   /api/v1/store-imports                        {urls, dealer, auto_confirm} -> the import (read in the background)
GET    /api/v1/store-imports/{id}                   the import, its progress and its products (the preview's list)
GET    /api/v1/store-imports/{id}/items/{item}      one product to edit
PATCH  /api/v1/store-imports/{id}/items/{item}      edit it {include?, product?: {...}, variants?: [{key, ...}]}
POST   /api/v1/store-imports/{id}/items/{item}/retry read a skipped product again (from our server)
POST   /api/v1/store-imports/{id}/browser           pages the person's browser fetched (a gzipped JSON bundle
                                                    {target, pages}) -> {target, need} / {done}
POST   /api/v1/store-imports/{id}/photos            a photo our server could not download, from the browser
POST   /api/v1/store-imports/{id}/items/{item}/variants/{key}/photos   a photo of the person's own, for one variant
POST   /api/v1/store-imports/{id}/confirm           save (refused while a product to save is red or yellow)
POST   /api/v1/store-imports/{id}/cancel            stop reading
DELETE /api/v1/store-imports/{id}                   discard an import (saved products stay)

GET    /api/v1/dealers                              dealers with their products and imports counts
GET    /api/v1/dealers/{id}                         one dealer and its imports
GET    /api/v1/dealers/{id}/products                its products (theirs: "merchant from", or a variant SKU)
GET    /api/v1/product-badges?product_ids=          this person's New / Updated badges
POST   /api/v1/product-badges/{product_id}/seen     this person opened the product (its badges go)
"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_current_user, require_admin_or_dev
from app.api.product_import import MAX_BUNDLE_BYTES, _unpack, ensure_dealer
from app.db.session import get_db
from app.models.entities import (
    ImportMark,
    Merchant,
    Product,
    ProductProp,
    ProductPropsMerchantsSku,
    ProductSeen,
    StoreImport,
    StoreImportItem,
    User,
)
from app.services.background_jobs import enqueue_job
from app.services.inventory import merchant_dict
from app.services.product_import import MERCHANTS, ImportProblem, import_listing
from app.services.product_import.stores import store_kind
from app.services.product_import.web import MEDIA_HOSTS, _allowed
from app.services.store_import import (
    drafts,
    import_summary,
    item_detail,
    runner,
    saving,
)

router = APIRouter(tags=["Store import"])
require_merchant_reader = require_admin_or_dev  # like the Merchants page (Admin / Dev)
MAX_URLS = 10
EDITABLE_PRODUCT = set(drafts.PRODUCT_FIELDS)
EDITABLE_VARIANT = {*drafts.VARIANT_FIELDS, "sku", "price", "quantity", "include", "apply_quantity", "apply_price", "photos"}


class StoreImportIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=MAX_URLS)
    dealer: str = Field(min_length=1, max_length=160)
    auto_confirm: bool = False


class ItemPatch(BaseModel):
    include: bool | None = None
    product: dict[str, Any] | None = None
    variants: list[dict[str, Any]] | None = None


def sessions_like(db: AsyncSession):
    """New sessions on the request's own database (each step of an import commits on its own)."""
    return async_sessionmaker(bind=db.bind, expire_on_commit=False)


async def _import(db: AsyncSession, import_id: str, *, items: bool = True) -> StoreImport:
    try:
        key = UUID(import_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Import not found.") from error
    query = select(StoreImport).where(StoreImport.id == key).options(selectinload(StoreImport.merchant))
    if items:
        query = query.options(selectinload(StoreImport.items))
    store_import = await db.scalar(query)
    if store_import is None:
        raise HTTPException(status_code=404, detail="Import not found.")
    return store_import


async def _item(db: AsyncSession, store_import: StoreImport, item_id: str, *, lock: bool = False) -> StoreImportItem:
    """One product of the import. ``lock``: for a change. Every change rewrites the product's draft, so changes made at
    the same moment (photos arriving from the browser while the person types) wait for each other instead of one
    overwriting the other."""
    try:
        query = select(StoreImportItem).where(StoreImportItem.id == UUID(item_id))
        item = await db.scalar(query.with_for_update() if lock else query)
    except ValueError:
        item = None
    if item is None or item.store_import_id != store_import.id or item.status == "removed":
        raise HTTPException(status_code=404, detail="Product not found in this import.")
    return item


def _editable(store_import: StoreImport) -> None:
    if store_import.status in ("saving", "cancelled"):
        raise HTTPException(status_code=409, detail={"code": "import_busy", "message": "This import cannot be changed now."})


# ---- imports --------------------------------------------------------------------------------------------------------

class StoreLinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=4096)
    dealer: str | None = Field(None, max_length=160)
    auto_confirm: bool = False


class StoreBatchIn(BaseModel):
    links: list[StoreLinkIn] = Field(min_length=1, max_length=MAX_URLS)


@router.post("/api/v1/store-imports/batch", status_code=201)
async def start_store_batch(payload: StoreBatchIn, db: AsyncSession = Depends(get_db),
                            user: User = Depends(require_admin_or_dev)):
    """Validate the whole submission before creating independent, single-link imports."""
    rows = []
    seen = set()
    for link in payload.links:
        url = link.url.strip()
        kind = store_kind(url)
        if not kind or url in seen:
            raise HTTPException(422, "Choose a different valid store page for each link.")
        seen.add(url)
        name = " ".join((link.dealer or "").split()) or MERCHANTS[kind]
        rows.append((url, name, link.auto_confirm))

    ids = [uuid4() for _ in rows]
    group = [str(key) for key in ids]
    for key, (url, name, auto) in zip(ids, rows):
        dealer = await ensure_dealer(db, name, commit=False)
        db.add(StoreImport(id=key, merchant_id=dealer.id, created_by_user_id=user.id, urls=[url],
                           auto_confirm=auto, status="running", state={**runner.new_state([url]), "group": group}))
    await db.commit()
    for key in ids:
        await enqueue_job(db, "store_imports.run", {"import_id": str(key), "actor_user_id": str(user.id)},
                          resource=("store_import", key), actor_user_id=user.id)
    return {"ids": group}


@router.post("/api/v1/store-imports", status_code=201)
async def create_store_import(payload: StoreImportIn, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    urls = list(dict.fromkeys(url.strip() for url in payload.urls if url.strip()))
    wrong = [url for url in urls if store_kind(url) is None]
    if not urls or wrong:
        raise HTTPException(status_code=422, detail={"code": "unsupported_store", "values": wrong,
                                                     "message": "Paste store pages from Amazon (a seller's results) or Noon (a store or category)."})
    dealer = await ensure_dealer(db, " ".join(payload.dealer.split()))
    store_import = StoreImport(merchant_id=dealer.id, created_by_user_id=user.id, urls=urls, status="running",
                               auto_confirm=payload.auto_confirm, state=runner.new_state(urls))
    db.add(store_import)
    await db.commit()
    await enqueue_job(db, "store_imports.run", {"import_id": str(store_import.id), "actor_user_id": str(user.id)},
                      resource=("store_import", store_import.id), actor_user_id=user.id)
    return import_summary(await _import(db, str(store_import.id)))


@router.get("/api/v1/store-imports/{import_id}")
async def get_store_import(import_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id)
    # The preview page asks every few seconds: an import no reader holds (the worker never took it, or its reader
    # died) is read in the API instead, from where it stopped.
    if store_import.status == "running" and not runner.lease_live(store_import.state or {}):
        if await runner.restart_if_stalled(sessions_like(db), store_import.id):
            actor = store_import.created_by_user_id or user.id
            await enqueue_job(db, "store_imports.run", {"import_id": str(store_import.id), "actor_user_id": str(actor)},
                              resource=("store_import", store_import.id), actor_user_id=actor, inline=True)
        db.expire_all()
        store_import = await _import(db, import_id)
    return await _group_summary(db, store_import)


async def _group_summary(db: AsyncSession, store_import: StoreImport) -> dict:
    summary = import_summary(store_import)
    group = (store_import.state or {}).get("group", [])
    if len(group) > 1:
        rows = await db.execute(select(StoreImport.id, Merchant.name, StoreImport.auto_confirm)
                                .join(Merchant, Merchant.id == StoreImport.merchant_id)
                                .where(StoreImport.id.in_([UUID(key) for key in group])))
        peers = {str(key): {"id": str(key), "dealer": name, "auto_confirm": auto} for key, name, auto in rows}
        summary["group"] = [peers[key] for key in group if key in peers]
    return summary


@router.get("/api/v1/store-imports/{import_id}/items/{item_id}")
async def get_store_import_item(import_id: str, item_id: str, db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id, items=False)
    return item_detail(await _item(db, store_import, item_id))


@router.patch("/api/v1/store-imports/{import_id}/items/{item_id}")
async def edit_store_import_item(import_id: str, item_id: str, payload: ItemPatch, db: AsyncSession = Depends(get_db),
                                 _user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id, items=False)
    _editable(store_import)
    item = await _item(db, store_import, item_id, lock=True)
    if item.status != "ready":
        raise HTTPException(status_code=409, detail={"code": "item_not_editable", "message": "Only a product waiting to be saved can be edited."})
    data = {**item.data, "product": dict(item.data["product"]), "variants": [dict(variant) for variant in item.data["variants"]]}
    if payload.include is not None:
        data["include"] = payload.include
    for field, value in (payload.product or {}).items():
        if field in EDITABLE_PRODUCT:
            data["product"][field] = str(value or "")[:5000]
    by_key = {variant["key"]: variant for variant in data["variants"]}
    sku_changed = False
    for change in payload.variants or []:
        variant = by_key.get(str(change.get("key")))
        if variant is None:
            continue
        for field, value in change.items():
            if field not in EDITABLE_VARIANT:
                continue
            if field in ("include", "apply_quantity", "apply_price"):
                variant[field] = bool(value)
            elif field == "photos" and isinstance(value, list):  # removed or reordered: the photos kept, in this order
                by_url = {photo["url"]: photo for photo in variant.get("photos") or []}
                wanted = [str(entry.get("url") if isinstance(entry, dict) else entry) for entry in value]
                variant["photos"] = [by_url[url] for url in dict.fromkeys(wanted) if url in by_url]
            else:
                sku_changed = sku_changed or (field == "sku" and str(value or "").strip() != variant.get("sku"))
                variant[field] = str(value if value is not None else "")[:5000]
    if sku_changed or "name" in (payload.product or {}) or "brand" in (payload.product or {}):
        await drafts.match(db, data)  # another SKU or name may belong to another product
    await drafts.check(db, data)
    item.data, item.outcome = data, drafts.outcome(data)
    await db.commit()
    return item_detail(item)


@router.post("/api/v1/store-imports/{import_id}/items/{item_id}/retry")
async def retry_store_import_item(import_id: str, item_id: str, db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id, items=False)
    _editable(store_import)
    item = await _item(db, store_import, item_id, lock=True)
    if item.status != "skipped":
        raise HTTPException(status_code=409, detail={"code": "item_not_skipped", "message": "Only a skipped product can be read again."})
    try:
        result = await import_listing(item.source_url)
    except ImportProblem as problem:
        item.error_reason, item.error_message = problem.reason, problem.message[:500]
        await db.commit()
        raise HTTPException(status_code=problem.status, detail={"reason": problem.reason, "message": problem.message}) from problem
    data = drafts.draft_from(result, auto_confirm=store_import.auto_confirm)
    await runner.download_photos(store_import.id, data)
    await drafts.match(db, data)
    drafts.name_colours(data)
    await drafts.check(db, data)
    item.status, item.data, item.outcome, item.error_reason, item.error_message = "ready", data, drafts.outcome(data), None, None
    await db.commit()
    return item_detail(item)


@router.post("/api/v1/store-imports/{import_id}/browser")
async def store_import_from_browser(import_id: str, bundle: UploadFile = File(...), db: AsyncSession = Depends(get_db),
                                    user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id, items=False)
    if store_import.status not in ("running", "needs_browser"):
        return {"done": True}
    raw = await bundle.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise HTTPException(status_code=413, detail="The pages sent by the browser are too large.")
    body = _unpack(raw)
    target = body.get("target") if isinstance(body.get("target"), dict) else None
    pages = {
        item["key"]: {"status": item.get("status") if isinstance(item.get("status"), int) else 0,
                      "text": str(item.get("text") or "")[:10_000_000], "cookies": bool(item.get("cookies"))}
        for item in body.get("pages") or [] if isinstance(item, dict) and isinstance(item.get("key"), str)
    }
    lane = str(body.get("lane") or "")[:20]  # the browser reads several products at once, one per lane
    answer = await runner.browser_step(sessions_like(db), store_import.id, target, pages, lane)
    if answer.get("done"):
        await db.refresh(store_import)
        if store_import.auto_confirm and store_import.status == "ready":
            store_import.status = "saving"
            await db.commit()
            await enqueue_job(db, "store_imports.save", {"import_id": str(store_import.id), "actor_user_id": str(user.id), "only_complete": True},
                              resource=("store_import", store_import.id), actor_user_id=user.id)
    return answer


@router.post("/api/v1/store-imports/{import_id}/photos")
async def store_import_photo(import_id: str, url: str = Form(..., max_length=4096), file: UploadFile = File(...),
                             db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    """A photo our server could not download, sent by the person's browser: kept for every variant that shows it."""
    store_import = await _import(db, import_id, items=False)
    _editable(store_import)
    try:
        _allowed(url, MEDIA_HOSTS)
    except ImportProblem as problem:
        raise HTTPException(status_code=422, detail={"reason": problem.reason, "message": problem.message}) from problem
    body = await file.read(15 * 1024 * 1024 + 1)
    if len(body) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="The photo is larger than 15 MB.")
    try:
        name = await runner.keep_photo(store_import.id, url, body)
    except Exception as error:  # not a photo
        raise HTTPException(status_code=422, detail={"reason": "photo_invalid", "message": "This is not a photo."}) from error
    updated = 0
    items = (await db.scalars(select(StoreImportItem).where(StoreImportItem.store_import_id == store_import.id, StoreImportItem.status == "ready")
                              .order_by(StoreImportItem.id).with_for_update())).all()
    for item in items:
        data = {**item.data, "variants": [dict(variant) for variant in item.data.get("variants") or []]}
        touched = False
        for variant in data["variants"]:
            photos = [dict(photo) for photo in variant.get("photos") or []]
            for photo in photos:
                if photo.get("url") == url and not photo.get("file"):
                    photo["file"], touched = name, True
            variant["photos"] = photos
        if touched:
            await drafts.check(db, data)
            item.data, updated = data, updated + 1
    await db.commit()
    return {"file": name, "items": updated}


@router.post("/api/v1/store-imports/{import_id}/items/{item_id}/variants/{key}/photos")
async def add_variant_photo(import_id: str, item_id: str, key: str, file: UploadFile = File(...), db: AsyncSession = Depends(get_db),
                            _user: User = Depends(require_admin_or_dev)):
    """A photo of the person's own for a variant (one the store's could not replace): kept like the store's photos."""
    store_import = await _import(db, import_id, items=False)
    _editable(store_import)
    item = await _item(db, store_import, item_id, lock=True)
    variants = [dict(variant) for variant in item.data.get("variants") or []]
    variant = next((entry for entry in variants if entry["key"] == key), None)
    if item.status != "ready" or variant is None:
        raise HTTPException(status_code=404, detail="Variant not found in this import.")
    if len(variant.get("photos") or []) >= 20:
        raise HTTPException(status_code=422, detail={"reason": "too_many_photos", "message": "A variant has at most 20 photos."})
    body = await file.read(15 * 1024 * 1024 + 1)
    if len(body) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="The photo is larger than 15 MB.")
    url = f"upload:{uuid4().hex}"
    try:
        name = await runner.keep_photo(store_import.id, url, body)
    except Exception as error:  # not a photo
        raise HTTPException(status_code=422, detail={"reason": "photo_invalid", "message": "This is not a photo."}) from error
    variant["photos"] = [*(variant.get("photos") or []), {"url": url, "file": name}]
    data = {**item.data, "variants": variants}
    await drafts.check(db, data)
    item.data = data
    await db.commit()
    return item_detail(item)


@router.post("/api/v1/store-imports/{import_id}/confirm")
async def confirm_store_import(import_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id)
    if store_import.status != "ready":
        raise HTTPException(status_code=409, detail={"code": "import_not_ready", "message": "This import is not ready to be saved."})
    items = await saving.recheck_all(db, store_import)
    await db.commit()
    waiting = [item for item in items if drafts.state_of(item.data) != "ready"]
    if not items or waiting:
        raise HTTPException(status_code=422, detail={"code": "import_incomplete", "count": len(waiting),
                                                     "message": "Fix the products marked in red or yellow first."})
    store_import.status = "saving"
    await db.commit()
    await enqueue_job(db, "store_imports.save", {"import_id": str(store_import.id), "actor_user_id": str(user.id)},
                      resource=("store_import", store_import.id), actor_user_id=user.id)
    return await _group_summary(db, await _import(db, import_id))


@router.post("/api/v1/store-imports/{import_id}/cancel")
async def cancel_store_import(import_id: str, db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id)
    if store_import.status in ("running", "needs_browser"):
        # What was read so far stays to be checked and saved; the rest of the store is not read.
        store_import.status, store_import.error, store_import.finished_at = "ready", "stopped", datetime.now(timezone.utc)
        store_import.state = {**store_import.state, "listings": [], "products": []}
        await db.commit()
    return await _group_summary(db, await _import(db, import_id))


@router.delete("/api/v1/store-imports/{import_id}", status_code=204)
async def discard_store_import(import_id: str, db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    store_import = await _import(db, import_id, items=False)
    if store_import.status == "saving":
        raise HTTPException(status_code=409, detail={"code": "import_busy", "message": "This import is being saved."})
    folder = runner.photo_folder(store_import.id)
    await db.delete(store_import)
    await db.commit()
    shutil.rmtree(folder, ignore_errors=True)


# ---- dealers --------------------------------------------------------------------------------------------------------

def _dealer_products_filter(merchant_id: UUID):
    """A dealer's products: those it is the source of, and those with a variant carrying one of its SKUs."""
    return or_(Product.merchant_id == merchant_id, exists(
        select(ProductPropsMerchantsSku.id).join(ProductProp, ProductProp.id == ProductPropsMerchantsSku.prop_id)
        .where(ProductProp.product_id == Product.id, ProductPropsMerchantsSku.merchant_id == merchant_id)
    ))


@router.get("/api/v1/dealers")
async def list_dealers(db: AsyncSession = Depends(get_db), _user: User = Depends(require_merchant_reader)):
    dealers = (await db.scalars(select(Merchant).where(Merchant.merchant_type == "dealer").order_by(func.lower(Merchant.name)))).all()
    imports = dict((await db.execute(select(StoreImport.merchant_id, func.count(StoreImport.id)).group_by(StoreImport.merchant_id))).all())
    last = dict((await db.execute(select(StoreImport.merchant_id, func.max(StoreImport.created_at)).group_by(StoreImport.merchant_id))).all())
    items = []
    for dealer in dealers:
        products = int(await db.scalar(select(func.count(Product.id)).where(_dealer_products_filter(dealer.id))) or 0)
        items.append({**merchant_dict(dealer), "products": products, "imports": int(imports.get(dealer.id, 0)),
                      "last_import_at": last[dealer.id].isoformat() if last.get(dealer.id) else None})
    return {"items": items}


async def _dealer(db: AsyncSession, dealer_id: str) -> Merchant:
    try:
        dealer = await db.get(Merchant, UUID(dealer_id))
    except ValueError:
        dealer = None
    if dealer is None or dealer.merchant_type != "dealer":
        raise HTTPException(status_code=404, detail="Dealer not found.")
    return dealer


@router.get("/api/v1/dealers/{dealer_id}")
async def get_dealer(dealer_id: str, db: AsyncSession = Depends(get_db), _user: User = Depends(require_merchant_reader)):
    dealer = await _dealer(db, dealer_id)
    rows = (await db.scalars(select(StoreImport).where(StoreImport.merchant_id == dealer.id)
                             .options(selectinload(StoreImport.items), selectinload(StoreImport.merchant))
                             .order_by(StoreImport.created_at.desc()).limit(100))).all()
    creator_ids = [row.created_by_user_id for row in rows if row.created_by_user_id]
    creators = dict((await db.execute(select(User.id, User.email).where(User.id.in_(creator_ids)))).all()) if creator_ids else {}
    imports = [{**import_summary(row, with_items=False), "created_by": creators.get(row.created_by_user_id)} for row in rows]
    products = int(await db.scalar(select(func.count(Product.id)).where(_dealer_products_filter(dealer.id))) or 0)
    return {"dealer": {**merchant_dict(dealer), "products": products, "imports": len(imports)}, "imports": imports}


@router.get("/api/v1/dealers/{dealer_id}/products")
async def dealer_products(dealer_id: str, search: str = Query("", max_length=160), limit: int = Query(25, ge=1, le=100),
                          offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db), _user: User = Depends(require_merchant_reader)):
    dealer = await _dealer(db, dealer_id)
    conditions = [_dealer_products_filter(dealer.id)]
    if search.strip():
        term = f"%{search.strip().lower()}%"
        conditions.append(or_(func.lower(Product.name).like(term), func.lower(func.coalesce(Product.name_ar, "")).like(term),
                              func.lower(func.coalesce(Product.brand, "")).like(term)))
    total = int(await db.scalar(select(func.count(Product.id)).where(*conditions)) or 0)
    products = (await db.scalars(select(Product).where(*conditions).options(selectinload(Product.product_props))
                                 .order_by(Product.created_at.desc(), Product.id.desc()).limit(limit).offset(offset))).all()
    from pathlib import Path

    from app.services.media import cover_path
    from app.services.storage import public_media_url

    def cover(product: Product) -> str | None:
        path = cover_path(product.product_props)
        try:
            return public_media_url(Path(path)) if path else None
        except ValueError:
            return None

    return {"total": total, "limit": limit, "offset": offset, "items": [{
        "id": str(product.id), "name": product.name, "name_ar": product.name_ar, "brand": product.brand, "category": product.category,
        "status": product.status, "cover_url": cover(product), "variants": len(product.product_props),
        "quantity": sum(int(prop.quantity or 0) for prop in product.product_props),
        "created_at": product.created_at.isoformat() if product.created_at else None,
    } for product in products]}


# ---- New / Updated badges (per person) --------------------------------------------------------------------------------

@router.get("/api/v1/product-badges")
async def product_badges(product_ids: str = Query("", max_length=40_000), db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """{product_id: {"kind": "new" | "updated" | None, "variants": {variant_id: kind}}}: marks made after this person
    last opened the product."""
    ids = []
    for value in product_ids.split(","):
        try:
            ids.append(UUID(value.strip()))
        except ValueError:
            continue
    if not ids:
        return {}
    rows = (await db.execute(
        select(ImportMark.product_id, ImportMark.product_prop_id, ImportMark.kind)
        .outerjoin(ProductSeen, and_(ProductSeen.product_id == ImportMark.product_id, ProductSeen.user_id == user.id))
        .where(ImportMark.product_id.in_(ids[:500]), or_(ProductSeen.seen_at.is_(None), ImportMark.created_at > ProductSeen.seen_at))
        .order_by(ImportMark.created_at)
    )).all()
    badges: dict[str, dict] = {}
    for product_id, prop_id, kind in rows:  # oldest first: the latest mark wins, but "new" is never turned into "updated"
        entry = badges.setdefault(str(product_id), {"kind": None, "variants": {}})
        if prop_id is None:
            entry["kind"] = "new" if entry["kind"] == "new" else kind
        else:
            key = str(prop_id)
            entry["variants"][key] = "new" if entry["variants"].get(key) == "new" else kind
    for entry in badges.values():
        entry["kind"] = entry["kind"] or ("updated" if entry["variants"] else None)
    return badges


@router.post("/api/v1/product-badges/{product_id}/seen", status_code=204)
async def product_seen(product_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        key = UUID(product_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail="Product not found.") from error
    if await db.get(Product, key) is None:
        raise HTTPException(status_code=404, detail="Product not found.")
    seen = await db.scalar(select(ProductSeen).where(ProductSeen.user_id == user.id, ProductSeen.product_id == key))
    now = datetime.now(timezone.utc)
    if seen is None:
        db.add(ProductSeen(user_id=user.id, product_id=key, seen_at=now))
    else:
        seen.seen_at = now
    await db.commit()
