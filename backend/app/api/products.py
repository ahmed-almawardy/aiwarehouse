import asyncio
import time
from pathlib import Path
from uuid import UUID, uuid4
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_current_user,
    require_admin_or_dev,
    require_product_editor,
)
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import (
    AdminNotification, Category, Product, ProductAttribute, ProductProp, ProductBarcode, ProductImage, ProductMedia, User, Merchant,
    initial_product_status, utcnow,
)
from app.schemas import (
    InventoryProductIn, ProductCreate, ProductPropCreate, ProductPropUpdate, ProductStockReceive, ProductUpdate,
)
from app.services.barcodes import new_internal_barcode, write_code128_svg, decode_barcodes
from app.services.catalog import (
    get_product_by_barcode, index_product_images, product_load_options, serialize_product, serialize_product_priced,
    serialize_products_priced, set_audit_actor,
)
from app.services.inventory import allocate_unassigned_stock, create_product_prop_batch, optional_text, update_product_prop_fields
from app.schemas.product import ProductDetails
from app.schemas.product import MEASUREMENTS
from app.services.product_categories import chosen_category, detail_options, ensure_option, list_categories, validate_details
from app.services.product_aggregates import product_total_quantity
from app.services.product_identity import DuplicateProductError, ensure_new_product_identity, find_same_product
from app.services.media import add_media, media_dict, store_photo, store_video, sync_product_cover
from app.services.storage import save_upload, public_media_url
from app.services.background_jobs import enqueue_job
from app.services.field_errors import FieldValueError, value_error_detail
from app.services.vector_search import search_image
from app.services.image_match_scoring import filter_image_matches
from app.services.product_command_rules import resolve_batch_color

router = APIRouter(prefix="/api/v1/products", tags=["Products"])


async def _load_product(db: AsyncSession, product_id: str, *, for_update: bool = False) -> Product | None:
    try:
        parsed = UUID(product_id)
    except ValueError:
        return None
    statement = select(Product).where(Product.id == parsed).options(*product_load_options()).execution_options(populate_existing=True)
    if for_update:
        statement = statement.with_for_update()
    return await db.scalar(statement)


@router.get("")
async def list_products(
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    rows = (await db.scalars(
        select(Product)
        .order_by(Product.created_at.desc())
        .offset(offset)
        .limit(limit)
        .options(*product_load_options())
    )).all()
    return {"items": await serialize_products_priced(db, rows), "limit": limit, "offset": offset}


@router.get("/categories")
async def product_categories(db: AsyncSession = Depends(get_db), _user: User = Depends(require_admin_or_dev)):
    """The categories, and the other lists the Add / Edit product form suggests from, each with its ids."""
    return {"items": await list_categories(db), **await detail_options(db)}


class DetailOptionIn(BaseModel):
    kind: Literal["category", "manufacturer", "subcategory", "attribute"]
    name: str = Field(min_length=1, max_length=160)
    # A subcategory's category: its id, or its name while it is a new one.
    category_id: UUID | None = None
    category: str | None = Field(default=None, max_length=80)


async def _category(db: AsyncSession, category_id: UUID | None, name: str | None) -> Category:
    try:
        return await chosen_category(db, category_id, name)
    except FieldValueError as exc:
        raise HTTPException(status_code=422, detail=exc.detail()) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=[{"loc": ["body", "category"], "msg": str(exc), "type": "value_error"}]) from exc


@router.post("/detail-options")
async def create_detail_option(payload: DetailOptionIn, db: AsyncSession = Depends(get_db),
                               _user: User = Depends(require_admin_or_dev)):
    name = " ".join(payload.name.split())
    if not name:
        raise HTTPException(status_code=422, detail="Enter a name.")
    category = await _category(db, payload.category_id, payload.category) if payload.kind == "subcategory" else None
    if payload.kind == "category" and len(name) > 80:
        raise HTTPException(status_code=422, detail="A category is at most 80 characters.")
    item = await ensure_option(db, payload.kind, name, category)
    await db.commit()
    return item


async def _product_details(db: AsyncSession, payload: ProductDetails, category_id: UUID) -> dict:
    details = payload.model_dump(include=set(ProductDetails.model_fields), exclude_unset=True)
    # Clearing either half of a measurement clears the pair, including on PATCH.
    for field in MEASUREMENTS:
        if field in details or field + "_unit" in details:
            if details.get(field) is None:
                details[field] = details[field + "_unit"] = None
    try:
        await validate_details(db, category_id, details)
    except FieldValueError as exc:
        raise HTTPException(status_code=422, detail=exc.detail()) from exc
    if "attributes" in details:
        details["attributes"] = [ProductAttribute(position=index, **row) for index, row in enumerate(details["attributes"])]
    return details


@router.get("/identity")
async def find_product_identity(
    name: str = Query(..., min_length=1, max_length=255),
    brand: str = Query("", max_length=160),
    exclude_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_admin_or_dev),
):
    """The product that already uses this name + brand (the Add inventory form warns before submit)."""
    existing = await find_same_product(db, name, brand, exclude_id=exclude_id)
    loaded = await _load_product(db, str(existing.id)) if existing else None
    return {"product": await serialize_product_priced(db, loaded)}


@router.get("/by-barcode/{barcode}")
async def by_barcode(
    barcode: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    product = await get_product_by_barcode(db, barcode)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return {
        "type": "barcode_match",
        "match_type": "exact_identifier",
        "score_percent": 100.0,
        "barcode": barcode,
        "product": serialize_product(product, 1.0),
    }


@router.post("/scan-barcode")
async def scan_barcode(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    image_path = await save_upload(file, private=True)
    decoded = decode_barcodes(image_path)
    if not decoded:
        return {"type": "barcode_scan", "results": []}
    results = []
    for item in decoded:
        product = await get_product_by_barcode(db, item["value"])
        results.append({
            "barcode": item["value"],
            "format": item["format"],
            "matched": product is not None,
            "score_percent": 100.0 if product else 0.0,
            "product": serialize_product(product, 1.0) if product else None,
        })
    return {"type": "barcode_scan", "results": results}


@router.post("/search-by-image")
async def search_by_image(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    image_path = await save_upload(file, private=True)
    candidates = await asyncio.to_thread(search_image, str(image_path), 50)
    # API-level defense in depth: never expose a below-threshold candidate.
    candidates = filter_image_matches(candidates, settings.image_match_threshold)
    threshold_percent = round(settings.image_match_threshold * 100.0, 2)
    if not candidates:
        return {
            "type": "not_found",
            "match_threshold_percent": threshold_percent,
            "products": [],
        }
    products = []
    # Return the strongest score-qualified product that still has its actual
    # original catalog photo. Never substitute a generated variant.
    for candidate in candidates:
        product = await db.scalar(
            select(Product)
            .where(Product.id == candidate["product_id"])
            .options(*product_load_options())
        )
        if product:
            serialized = serialize_product(product, candidate["score"])
            if serialized.get("original_image"):
                products.append(serialized)
                break
    # Filter again after product hydration and report the actual combined score.
    products = [
        product for product in products
        if float(product.get("score_percent", 0.0)) >= threshold_percent
    ]
    return {
        "type": "image_match" if products else "not_found",
        "relation": "score_threshold_match",
        "match_threshold_percent": threshold_percent,
        "products": products,
    }


async def _assign_primary_barcode(db: AsyncSession, product: Product, barcode: str | None, barcode_format: str | None) -> None:
    """External barcode when supplied, otherwise a generated internal CODE-128 (409 when already used)."""
    is_external = bool(barcode and barcode.strip())
    value = barcode.strip() if is_external else new_internal_barcode()
    if await db.scalar(select(ProductBarcode.id).where(ProductBarcode.value == value)):
        raise HTTPException(status_code=409, detail="Barcode already assigned")
    barcode_path = None if is_external else write_code128_svg(value, str(product.id))
    db.add(ProductBarcode(
        product_id=product.id, value=value, is_primary=True,
        symbology=(barcode_format or "EXTERNAL") if is_external else "CODE_128",
        source="external" if is_external else "internal",
        file_path=str(barcode_path) if barcode_path else None,
    ))


async def _reject_duplicate(db: AsyncSession, name: str | None, brand: str | None, *, exclude_id=None) -> None:
    """409 when another product already has this name + brand (see services/product_identity.py)."""
    try:
        await ensure_new_product_identity(db, name, brand, exclude_id=exclude_id)
    except DuplicateProductError as exc:
        raise HTTPException(status_code=409, detail=exc.detail()) from exc


@router.post("", status_code=201)
async def create_product(
    payload: ProductCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    """Create a product with one or more variants (JSON; also used by the realtime ``products.create``)."""
    if payload.batches is not None and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Creating products with multiple batches is restricted to Admin and Dev accounts.")
    if payload.batches is not None and sum(int(batch.quantity) for batch in payload.batches) != payload.quantity:
        raise HTTPException(status_code=422, detail="Product quantity must equal the sum of all batch quantities.")
    if payload.quantity > 0 and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Only Admin/Dev may set a positive initial quantity. Assign a merchant later in the stock workflow.")
    merchant = None
    if payload.merchant_id is not None:
        try:
            merchant = await db.get(Merchant, UUID(str(payload.merchant_id)))
        except ValueError:
            merchant = None
        if merchant is None:
            raise HTTPException(status_code=404, detail="Merchant not found.")
    await _reject_duplicate(db, payload.name, payload.brand)

    await set_audit_actor(db, str(user.id))
    category = await _category(db, payload.category_id, payload.category)
    product = Product(
        name=payload.name, merchant_from=merchant, category_row=category,
        **await _product_details(db, payload, category.id),
        description_ar=(payload.description_ar or "").strip() or None, description_en=(payload.description_en or "").strip() or None,
        status=initial_product_status(int(payload.quantity or 0)),
        brand=payload.brand.strip() if payload.brand else None,
    )
    db.add(product)
    await db.flush()
    # Without explicit batches the legacy price/quantity/colour fields describe the single first variant.
    batches = payload.batches or [None]
    created_props: list[ProductProp] = []
    try:
        for index, batch in enumerate(batches, start=1):
            created_props.append(await create_product_prop_batch(
                db, product,
                price=batch.price if batch and batch.price is not None else payload.price,
                quantity=batch.quantity if batch else payload.quantity,
                color_name=batch.color_name if batch else payload.color_name,
                color_hex=batch.color_hex if batch else payload.color_hex,
                currency=payload.currency,
                description_ar=batch.description_ar if batch else None,
                description_en=batch.description_en if batch else None,
                merchant_skus=[(entry.merchant_id, entry.sku) for entry in batch.merchant_skus] if batch else None,
                actor_user_id=str(user.id), movement_type="initial_batch",
                note=f"Initial ProductProp batch {index} created with the product.",
            ))
        await _assign_primary_barcode(db, product, payload.barcode, payload.barcode_format)
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except HTTPException:
        await db.rollback()
        raise
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="SKU or barcode already exists") from exc
    product = await _load_product(db, str(product.id))
    return {
        "product": await serialize_product_priced(db, product),
        "created_batch_ids": [str(prop.id) for prop in created_props],
    }


async def _store_photo(upload: UploadFile, product_id: UUID, name: str, saved: list[Path]) -> Path:
    """Validate and copy one uploaded photo into the product's media folder (tracked for cleanup)."""
    return await store_photo(upload, product_id, name, saved)


@router.post("/inventory", status_code=201)
async def create_inventory_product(
    payload: str = Form(..., description="InventoryProductIn as JSON"),
    variant_photos: list[UploadFile] = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Add Inventory: one product, its variants, each variant's merchant SKUs and every photo, in one transaction.

    ``variant_photos`` holds every variant's photos in order, variant after variant, each variant taking its own
    ``photo_count`` of them; every variant needs at least one. The product has no photos of its own: its photo is the
    first photo of its first variant (``sync_product_cover``). Videos are optional and are uploaded afterwards, one request each (``POST .../videos``), so a
    request never grows past the proxy's body limit. Variant quantities stay unassigned (no merchant balance) until a
    stock action allocates them, like every other creation path; every variant gets its own barcode.
    """
    try:
        data = InventoryProductIn.model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False)) from exc
    if len(variant_photos) != sum(variant.photo_count for variant in data.variants):
        raise HTTPException(status_code=422, detail="Every variant needs at least one photo.")
    await _reject_duplicate(db, data.name, data.brand)
    category = await _category(db, data.category_id, data.category)
    await set_audit_actor(db, str(user.id))
    product = Product(
        **await _product_details(db, data, category.id),
        name=data.name, name_ar=data.name_ar, brand=data.brand, category_row=category, fn_sku=optional_text(data.fn_sku),
        description_ar=data.description_ar, description_en=data.description_en,
        status=initial_product_status(sum(variant.quantity for variant in data.variants)),
    )
    db.add(product)
    saved: list[Path] = []
    created_props: list[ProductProp] = []
    try:
        await db.flush()
        # Every variant photo is checked and re-encoded first, several at a time (in worker threads), in order; then the
        # variants are created with their photos.
        owners = [index for index, variant in enumerate(data.variants, start=1) for _ in range(variant.photo_count)]
        limiter = asyncio.Semaphore(4)

        async def keep(upload: UploadFile, index: int) -> Path:
            async with limiter:
                return await _store_photo(upload, product.id, f"variant-{index}-{uuid4().hex}.jpg", saved)

        outcomes = await asyncio.gather(*(keep(upload, index) for upload, index in zip(variant_photos, owners)), return_exceptions=True)
        failed = next((outcome for outcome in outcomes if isinstance(outcome, BaseException)), None)
        if failed is not None:
            raise failed
        stored_photos = iter(outcomes)
        offset = 0
        for index, variant in enumerate(data.variants, start=1):
            prop = await create_product_prop_batch(
                db, product, price=variant.price, quantity=variant.quantity,
                color_name=variant.color_name, color_hex=variant.color_hex, currency=variant.currency,
                description_ar=variant.description_ar, description_en=variant.description_en,
                merchant_skus=[(entry.merchant_id, entry.sku) for entry in variant.merchant_skus],
                set_of=variant.set_of, style=variant.style, shape=variant.shape, material=variant.material, size=variant.size, label=variant.label, fn_sku=variant.fn_sku,
                actor_user_id=str(user.id), movement_type="initial_batch",
                note=f"Variant {index} created from the Add Inventory form.",
            )
            for _ in range(variant.photo_count):
                await add_media(db, product.id, prop, kind="photo", path=next(stored_photos), actor_user_id=user.id)
            offset += variant.photo_count
            created_props.append(prop)
        await sync_product_cover(db, product.id)  # the product's photo: the first variant's first photo
        await _assign_primary_barcode(db, product, None, None)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        for path in saved:  # no orphan files when anything fails
            path.unlink(missing_ok=True)
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=422, detail=value_error_detail(exc)) from exc
        if isinstance(exc, IntegrityError):
            raise HTTPException(status_code=409, detail="A SKU or barcode is already used by another product.") from exc
        raise
    created = await _load_product(db, str(product.id))
    if created is not None:
        await index_product_images(db, created, actor_user_id=user.id)  # background job; the record is committed
    return {
        "product": await serialize_product_priced(db, created),
        "created_batch_ids": [str(prop.id) for prop in created_props],
    }


@router.patch("/{product_id}")
async def update_product(
    product_id: str,
    payload: ProductUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    changes = payload.model_dump(exclude_unset=True)
    merchant_id = changes.pop("merchant_id", None)
    prop_id = changes.pop("product_prop_id", None)
    target_merchant_quantity = changes.pop("quantity", None)
    product = await _load_product(db, product_id, for_update=target_merchant_quantity is not None or bool({"category_id", "category", "subcategory_id", "attributes"} & changes.keys()))

    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if target_merchant_quantity is not None and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Only Admin/Dev may change merchant stock balances.")
    if target_merchant_quantity is not None and merchant_id is None:
        raise HTTPException(status_code=422, detail="Select a merchant/dealer when changing stock. Quantity represents that merchant's balance.")
    if not changes and target_merchant_quantity is None:
        raise HTTPException(status_code=422, detail="Provide at least one product field to update")
    if "name" in changes or "brand" in changes:
        await _reject_duplicate(db, changes.get("name", product.name), changes.get("brand", product.brand), exclude_id=product.id)

    if "merchant_id" in changes and changes['merchant_id']:
        merchant = await db.get(Merchant, changes['merchant_id'])
        if not merchant:
            raise HTTPException(
                status_code=404,
                detail="Merchant not found."
            )
        product.merchant_from = merchant


    # Price and color belong to one ProductProp batch, not the barcode-level
    # Product. Existing clients that omit prop_id update the latest batch.
    prop_price = changes.pop("price", None)
    prop_color_name = changes.pop("color_name", None)
    prop_color_hex = changes.pop("color_hex", None)
    prop_currency = changes.pop("currency", None)
    has_batch_field_changes = any(
        value is not None for value in (prop_price, prop_color_name, prop_color_hex, prop_currency)
    )
    if has_batch_field_changes and user.role not in {"admin", "dev"}:
        await db.rollback()
        raise HTTPException(status_code=403, detail="Only Admin/Dev may edit an existing batch from the dashboard.")
    await set_audit_actor(db, str(user.id))
    if has_batch_field_changes:
        from app.services.inventory import get_product_prop
        if prop_id:
            prop = await get_product_prop(db, product.id, UUID(str(prop_id)), for_update=True)
        else:
            props = sorted(product.product_props or [], key=lambda row: (row.created_at, str(row.id)))
            prop = await get_product_prop(db, product.id, props[-1].id, for_update=True) if props else None
        if prop is None:
            await db.rollback()
            raise HTTPException(status_code=422, detail="Product has no price/color batch. Create a ProductProp first.")
        try:
            await update_product_prop_fields(
                db, product, prop.id, price=prop_price,
                color_name=prop_color_name, color_hex=prop_color_hex, currency=prop_currency,
            )
        except ValueError as exc:
            await db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    category_id = product.category_id
    if {"category_id", "category"} & changes.keys():
        category = await _category(db, changes.pop("category_id", None), changes.pop("category", None))
        if category.id != category_id:
            category_id, product.category_row = category.id, category
            changes.setdefault("subcategory_id", None)
    changes.update(await _product_details(db, payload, category_id))
    if "attributes" in changes:
        before, after = ([(row.attribute_id, row.value) for row in rows] for rows in (product.attributes, changes["attributes"]))
        if before == after:
            del changes["attributes"]
        else:
            # They have a table of their own: the product's row is written too, so its history and updated_at show the edit.
            await db.execute(text("SELECT set_config('app.product_attributes_changed', 'on', true)"))
            product.updated_at = utcnow()
    for field, value in changes.items():
        if field in ProductDetails.model_fields:
            setattr(product, field, value)
        if field == "fn_sku":
            product.fn_sku = optional_text(value)
        if field in {"name", "name_ar", "brand", "description_ar", "description_en", "status"}:
            if field in {"brand", "name_ar", "description_ar", "description_en"} and isinstance(value, str):
                value = value.strip() or None
            setattr(product, field, value)

    if target_merchant_quantity is not None:
        from app.services.inventory import set_merchant_stock_balance
        try:
            await set_merchant_stock_balance(
                db, product, merchant_identifier=merchant_id, quantity=target_merchant_quantity,
                product_prop_id=prop_id,
                actor_user_id=str(user.id), note="Merchant batch balance updated from product editor.",
            )
        except ValueError as exc:
            await db.rollback()
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Product update conflicts with existing data") from exc

    product = await _load_product(db, product_id)
    return {"product": await serialize_product_priced(db, product)}


@router.post("/{product_id}/stock", status_code=201)
async def receive_product_stock(
    product_id: UUID,
    payload: ProductStockReceive,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Receive stock into a ProductProp batch or create a new commercial batch.

    Supplying price+color+color_hex creates a new dated ProductProp. Otherwise
    the explicit ProductProp is used, or FIFO selects the oldest batch.
    """
    product = await _load_product(db, str(product_id), for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    await set_audit_actor(db, str(user.id))
    batch_fields = (payload.price, payload.color_name, payload.color_hex, payload.currency if payload.currency else None)
    any_batch_fields = any(value is not None for value in batch_fields)
    if payload.product_prop_id is not None and any_batch_fields:
        raise HTTPException(status_code=422, detail="Select an existing batch OR provide a new batch price/color, not both.")
    if payload.price is None and any(value is not None for value in (payload.color_name, payload.color_hex)):
        raise HTTPException(status_code=422, detail="A new stock-receipt batch requires an explicit price. Color is optional.")
    try:
        if payload.price is not None:
            latest_props = sorted(
                product.product_props or [],
                key=lambda row: (row.created_at, str(row.id)),
            )
            latest_prop = latest_props[-1] if latest_props else None
            color_name, color_hex, _color_source = resolve_batch_color(
                explicit_color_name=payload.color_name,
                explicit_color_hex=payload.color_hex,
                existing_color_name=latest_prop.color_name if latest_prop else None,
                existing_color_hex=latest_prop.color_hex if latest_prop else None,
                product_color_name=None,
                product_color_hex=None,
            )
            prop = await create_product_prop_batch(
                db, product, price=payload.price, quantity=payload.quantity,
                color_name=color_name, color_hex=color_hex,
                currency=payload.currency or settings.product_currency.upper(),
                merchant_identifier=payload.merchant_id,
                actor_user_id=str(user.id), note=payload.note,
                movement_type="restock_new_batch",
            )
            movement = {
                "product_prop_id": str(prop.id),
                "merchant_id": str(payload.merchant_id),
                "quantity_delta": payload.quantity,
                "product_quantity": await product_total_quantity(db, product.id),
                "batch_created": True,
            }
        else:
            movement = await allocate_unassigned_stock(
                db, product, merchant_identifier=payload.merchant_id,
                quantity=payload.quantity, product_prop_id=payload.product_prop_id,
                actor_user_id=str(user.id), note=payload.note,
            )
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    refreshed = await _load_product(db, str(product_id))
    return {"movement": movement, "product": await serialize_product_priced(db, refreshed)}


@router.post("/{product_id}/props", status_code=201)
async def add_product_prop(
    product_id: UUID,
    payload: ProductPropCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    product = await _load_product(db, str(product_id), for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    if payload.quantity > 0 and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Only Admin/Dev may add a stocked batch.")
    latest_props = sorted(
        product.product_props or [],
        key=lambda row: (row.created_at, str(row.id)),
    )
    latest_prop = latest_props[-1] if latest_props else None
    color_name, color_hex, _color_source = resolve_batch_color(
        explicit_color_name=payload.color_name,
        explicit_color_hex=payload.color_hex,
        existing_color_name=latest_prop.color_name if latest_prop else None,
        existing_color_hex=latest_prop.color_hex if latest_prop else None,
        product_color_name=None,
        product_color_hex=None,
    )
    await set_audit_actor(db, str(user.id))
    try:
        prop = await create_product_prop_batch(
            db, product, price=payload.price, quantity=payload.quantity,
            color_name=color_name, color_hex=color_hex,
            currency=payload.currency,
            actor_user_id=str(user.id), note=payload.note,
            movement_type="batch_created",
            description_ar=payload.description_ar, description_en=payload.description_en,
            merchant_skus=[(entry.merchant_id, entry.sku) for entry in payload.merchant_skus],
            set_of=payload.set_of, style=payload.style, shape=payload.shape, material=payload.material, size=payload.size, label=payload.label, fn_sku=payload.fn_sku,
        )
        await db.commit()
        await db.refresh(prop)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=value_error_detail(exc)) from exc
    refreshed = await _load_product(db, str(product_id))
    prop_data = next((row for row in ((await serialize_product_priced(db, refreshed)) or {}).get("product_props", []) if row["id"] == str(prop.id)), None)
    return {"product_prop": prop_data, "product": await serialize_product_priced(db, refreshed)}


@router.patch("/{product_id}/props/{prop_id}")
async def edit_product_prop(
    product_id: UUID,
    prop_id: UUID,
    payload: ProductPropUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    product = await _load_product(db, str(product_id), for_update=True)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="Provide at least one batch field to update.")
    if "quantity" in changes and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Only Admin/Dev may change a batch quantity.")
    if changes.get("merchant_skus") is not None:
        changes["merchant_skus"] = [(entry["merchant_id"], entry["sku"]) for entry in changes["merchant_skus"]]
    await set_audit_actor(db, str(user.id))
    try:
        await update_product_prop_fields(db, product, prop_id, **changes, actor_user_id=str(user.id))
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=value_error_detail(exc)) from exc
    refreshed = await _load_product(db, str(product_id))
    serialized = await serialize_product_priced(db, refreshed)
    prop_data = next((row for row in (serialized or {}).get("product_props", []) if row["id"] == str(prop_id)), None)
    return {"product_prop": prop_data, "product": serialized}


class SendToWebsiteIn(BaseModel):
    """Reports & tools: the ticked variants (the Products page lists variants)."""
    variant_ids: list[str] = Field(min_length=1, max_length=2000)


async def _notify_sent_to_website(db: AsyncSession, user: User, sent: list[tuple[Product, int]]) -> int:
    """Record "Send to website" for these products (each with how many of its variants were sent): one notification
    per active Admin and Dev (and the sender), stored per recipient so it reaches the bell live and stays in each
    admin's history. One product: ``product.sent_to_website``; several: one ``products.sent_to_website`` for them all
    (not one per product). This is the single place to call the website's own publish API from, once there is one."""
    recipients = set((await db.scalars(
        select(User.id).where(func.lower(User.role).in_(("admin", "dev")), User.is_active.is_(True))
    )).all())
    recipients.add(user.id)  # the sender always sees their own action in the log
    actor_name = user.email.split("@", 1)[0]
    variants = sum(count for _, count in sent)
    for recipient_id in recipients:
        if len(sent) == 1:
            product = sent[0][0]
            db.add(AdminNotification(
                recipient_user_id=recipient_id, event_type="product.sent_to_website", title="Product sent to the website",
                message=f"{actor_name} sent {product.name} to the website.", resource_type="product", resource_id=product.id,
                payload={"product_name": product.name, "actor_name": actor_name, "actor_user_id": str(user.id), "variants": variants},
            ))
        else:
            db.add(AdminNotification(
                recipient_user_id=recipient_id, event_type="products.sent_to_website", title="Products sent to the website",
                message=f"{actor_name} sent {len(sent)} products ({variants} variants) to the website.",
                payload={"actor_name": actor_name, "actor_user_id": str(user.id), "products": len(sent), "variants": variants,
                         "product_ids": [str(product.id) for product, _ in sent][:500],
                         "product_names": [product.name for product, _ in sent][:20]},
            ))
    return len(recipients)


@router.post("/send-to-website")
async def send_variants_to_website(
    payload: SendToWebsiteIn,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Send to website from Reports & tools (Products page): the ticked variants, by product."""
    try:
        ids = list(dict.fromkeys(UUID(value) for value in payload.variant_ids))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="A variant id is not valid.") from exc
    rows = (await db.execute(
        select(ProductProp.product_id, func.count(ProductProp.id)).where(ProductProp.id.in_(ids)).group_by(ProductProp.product_id)
    )).all()
    if not rows:
        raise HTTPException(status_code=404, detail="None of these variants exists any more.")
    products = {product.id: product for product in (await db.scalars(select(Product).where(Product.id.in_([row[0] for row in rows])))).all()}
    sent = sorted(((products[product_id], count) for product_id, count in rows if product_id in products), key=lambda entry: entry[0].name)
    notified = await _notify_sent_to_website(db, user, sent)
    await db.commit()
    return {"status": "sent", "products": len(sent), "variants": sum(count for _, count in sent), "notified": notified}


@router.post("/{product_id}/send-to-website")
async def send_product_to_website(
    product_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Send to website (Add product dialog): the product with all its variants (it needs at least one)."""
    product = await _load_product(db, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if not product.product_props:
        raise HTTPException(status_code=422, detail="Add at least one variant before sending the product to the website.")
    notified = await _notify_sent_to_website(db, user, [(product, len(product.product_props))])
    await db.commit()
    return {"status": "sent", "product_id": str(product.id), "notified": notified}


@router.delete("/{product_id}", status_code=204)
async def delete_product(
    product_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    product = await _load_product(db, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    product_dir = settings.media_dir / "products" / str(product.id)
    barcode_paths = [Path(item.file_path) for item in product.barcodes if item.file_path]
    await db.delete(product)
    await db.commit()

    # Photos, barcode files and search vectors are removed by a background job.
    await enqueue_job(db, "products.delete_media", {
        "product_id": str(product_id), "product_dir": str(product_dir),
        "file_paths": [str(path) for path in barcode_paths],
    }, resource=("product", product_id), actor_user_id=user.id)
    return None


def _inside_product_media(path: Path, product_id) -> bool:
    try:
        path.resolve().relative_to((settings.media_dir / "products" / str(product_id)).resolve())
    except ValueError:
        return False
    return True


def _upload_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail=value_error_detail(exc))
    return HTTPException(status_code=500, detail="Upload failed.")


@router.post("/{product_id}/images", status_code=201)
async def add_product_image(
    product_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    """Add one more photo to a product (a product can have many; the first one stays its main photo)."""
    product = await _load_product(db, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    saved: list[Path] = []
    try:
        destination = await _store_photo(file, product.id, f"{uuid4().hex}.jpg", saved)
        # A label that sorts after "original" keeps the main photo first.
        image = ProductImage(product_id=product.id, image_path=str(destination), image_type="original", variant=f"photo-{time.time_ns() // 1_000_000}")
        db.add(image)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        for path in saved:
            path.unlink(missing_ok=True)
        raise _upload_error(exc) from exc
    await db.refresh(image)
    await index_product_images(db, product, image_ids=[str(image.id)], actor_user_id=user.id)
    return {
        "image_id": str(image.id), "url": public_media_url(destination),
        "product": await serialize_product_priced(db, await _load_product(db, product_id)),
    }


@router.delete("/{product_id}/images/{image_id}", status_code=204)
async def delete_product_image(
    product_id: UUID,
    image_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    """Remove one photo of a product. The last photo cannot be removed: a product always keeps at least one."""
    image = await db.scalar(select(ProductImage).where(ProductImage.id == image_id, ProductImage.product_id == product_id))
    if image is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    if image.image_type == "original":
        originals = await db.scalar(select(func.count()).select_from(ProductImage).where(
            ProductImage.product_id == product_id, ProductImage.image_type == "original",
        ))
        if (originals or 0) <= 1:
            raise HTTPException(status_code=422, detail=value_error_detail(FieldValueError(
                "A product needs at least one photo.", field="photo", reason="photo_required",
            )))
    path = Path(image.image_path)
    await set_audit_actor(db, str(user.id))
    await db.delete(image)
    await db.commit()
    if _inside_product_media(path, product_id):
        path.unlink(missing_ok=True)
    return None


@router.post("/{product_id}/videos", status_code=201)
async def add_product_video(
    product_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    """Add one video to a product (optional; MP4, WebM or MOV up to MAX_VIDEO_MB)."""
    product = await _load_product(db, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    saved: list[Path] = []
    try:
        path, content_type, size = await store_video(file, product.id, saved)
        media = await add_media(db, product.id, None, kind="video", path=path, content_type=content_type, size=size, actor_user_id=user.id)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        for item in saved:
            item.unlink(missing_ok=True)
        raise _upload_error(exc) from exc
    return {"media": media_dict(media), "product": await serialize_product_priced(db, await _load_product(db, product_id))}


@router.post("/{product_id}/props/{prop_id}/image", status_code=201)
async def add_product_prop_image(
    product_id: str,
    prop_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Add one more photo to one specific variant (never to another); a variant's first photo is its cover."""
    product = await _load_product(db, product_id, for_update=True)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    prop = next((item for item in product.product_props if item.id == prop_id), None)
    if prop is None:
        raise HTTPException(status_code=404, detail="Product batch not found")
    saved: list[Path] = []
    try:
        destination = await _store_photo(file, product.id, f"batch-{prop.id}-{uuid4().hex}.jpg", saved)
        media = await add_media(db, product.id, prop, kind="photo", path=destination, actor_user_id=user.id)
        cover_id = await sync_product_cover(db, product.id)  # a first photo of the first variant becomes the product's
        await set_audit_actor(db, str(user.id))
        await db.commit()
    except Exception as exc:
        await db.rollback()
        for item in saved:
            item.unlink(missing_ok=True)
        raise _upload_error(exc) from exc
    if cover_id:
        await index_product_images(db, await _load_product(db, product_id), image_ids=[cover_id], actor_user_id=user.id)
    return {
        "product_id": str(product.id),
        "product_prop_id": str(prop.id),
        "photo_url": public_media_url(Path(prop.photo_path)) if prop.photo_path else public_media_url(destination),
        "media": media_dict(media),
        "product": await serialize_product_priced(db, await _load_product(db, product_id)),
    }


@router.post("/{product_id}/props/{prop_id}/videos", status_code=201)
async def add_product_prop_video(
    product_id: str,
    prop_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Add one video to one specific variant (optional; MP4, WebM or MOV up to MAX_VIDEO_MB)."""
    product = await _load_product(db, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    prop = next((item for item in product.product_props if item.id == prop_id), None)
    if prop is None:
        raise HTTPException(status_code=404, detail="Product batch not found")
    saved: list[Path] = []
    try:
        path, content_type, size = await store_video(file, product.id, saved)
        media = await add_media(db, product.id, prop, kind="video", path=path, content_type=content_type, size=size, actor_user_id=user.id)
        await db.commit()
    except Exception as exc:
        await db.rollback()
        for item in saved:
            item.unlink(missing_ok=True)
        raise _upload_error(exc) from exc
    return {"media": media_dict(media), "product": await serialize_product_priced(db, await _load_product(db, product_id))}


@router.delete("/{product_id}/media/{media_id}", status_code=204)
async def delete_product_media_item(
    product_id: UUID,
    media_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Remove one video of a product or one photo/video of a variant. A variant's last own photo cannot be removed
    (AI-generated ones can); removing the product's photo moves it to the next photo of the first variant."""
    row = await db.scalar(select(ProductMedia).where(ProductMedia.id == media_id, ProductMedia.product_id == product_id))
    if row is None:
        raise HTTPException(status_code=404, detail="Media not found")
    prop = await db.get(ProductProp, row.product_prop_id) if row.product_prop_id else None
    if row.kind == "photo" and not row.is_generated:
        photos = (await db.scalars(select(ProductMedia).where(
            ProductMedia.product_prop_id == row.product_prop_id, ProductMedia.kind == "photo", ProductMedia.is_generated.is_(False),
        ).order_by(ProductMedia.position, ProductMedia.created_at))).all()
        if len(photos) <= 1:
            raise HTTPException(status_code=422, detail=value_error_detail(FieldValueError(
                "A variant needs at least one photo.", field="photo", reason="photo_required",
            )))
        if prop is not None and prop.photo_path == row.file_path:  # the cover moves to the next photo
            prop.photo_path = next(item.file_path for item in photos if item.id != row.id)
    path = Path(row.file_path)
    await set_audit_actor(db, str(user.id))
    await db.delete(row)
    await db.flush()
    cover_id = await sync_product_cover(db, product_id)
    await db.commit()
    if _inside_product_media(path, product_id):
        path.unlink(missing_ok=True)
    if cover_id:
        await index_product_images(db, await _load_product(db, str(product_id)), image_ids=[cover_id], actor_user_id=user.id)
    return None


@router.get("/{product_id}/props/{prop_id}/barcode.svg")
async def product_prop_barcode_svg(
    product_id: UUID,
    prop_id: UUID,
    download: bool = False,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """The barcode image of one variant (drawn the first time it is requested when the file is missing)."""
    barcode = await db.scalar(select(ProductBarcode).where(
        ProductBarcode.product_id == product_id, ProductBarcode.product_prop_id == prop_id,
    ))
    if not barcode:
        raise HTTPException(status_code=404, detail="Barcode not found")
    path = Path(barcode.file_path) if barcode.file_path else None
    if path is None or not path.is_file():
        path = write_code128_svg(barcode.value, str(prop_id))
        barcode.file_path = str(path)
        await db.commit()
    return FileResponse(
        path, media_type="image/svg+xml", filename=f"{barcode.value}.svg",
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/{product_id}/barcode.svg")
async def product_barcode_svg(
    product_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    barcode = await db.scalar(select(ProductBarcode).where(
        ProductBarcode.product_id == product_id,
        ProductBarcode.is_primary.is_(True),
    ))
    if not barcode:
        raise HTTPException(status_code=404, detail="Barcode not found")
    path = Path(barcode.file_path) if barcode.file_path else None
    if path is None or not path.is_file():  # regenerate a missing SVG, like the dashboard preview does
        path = write_code128_svg(barcode.value, str(product_id))
    return FileResponse(path, media_type="image/svg+xml", filename=f"{barcode.value}.svg")
