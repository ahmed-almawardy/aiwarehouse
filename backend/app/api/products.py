import asyncio
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_current_user,
    require_admin_or_dev,
    require_product_editor,
)
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import Product, ProductProp, ProductBarcode, ProductImage, User, Merchant, initial_product_status
from app.schemas import (
    InventoryProductIn, ProductCreate, ProductPropCreate, ProductPropUpdate, ProductStockReceive, ProductUpdate,
)
from app.services.barcodes import new_internal_barcode, write_code128_svg, decode_barcodes
from app.services.catalog import (
    get_product_by_barcode, index_product_images, product_load_options, serialize_product, set_audit_actor,
)
from app.services.inventory import allocate_unassigned_stock, create_product_prop_batch, update_product_prop_fields
from app.services.product_aggregates import product_total_quantity
from app.services.product_identity import DuplicateProductError, ensure_new_product_identity, find_same_product
from app.services.storage import save_upload, public_media_url, copy_into_product_media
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
    return {"items": [serialize_product(product) for product in rows], "limit": limit, "offset": offset}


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
    return {"product": serialize_product(loaded) if loaded else None}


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
    product = Product(
        name=payload.name, merchant_from=merchant, description=payload.description,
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
                description=batch.description if batch else None,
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
        "product": serialize_product(product) if product else None,
        "created_batch_ids": [str(prop.id) for prop in created_props],
    }


_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAX_PHOTO_BYTES = 15 * 1024 * 1024


async def _store_photo(upload: UploadFile, product_id: UUID, name: str, saved: list[Path]) -> Path:
    """Validate and copy one uploaded photo into the product's media folder (tracked for cleanup)."""
    if (upload.content_type or "").lower() not in _IMAGE_TYPES:
        raise FieldValueError(f"{upload.filename or 'Photo'}: use a JPG, PNG or WebP image.", field="photo", reason="photo_type", values=[upload.filename or ""])
    temporary = await save_upload(upload, private=True)
    try:
        if temporary.stat().st_size > _MAX_PHOTO_BYTES:
            raise FieldValueError(f"{upload.filename or 'Photo'} is larger than 15 MB.", field="photo", reason="photo_size", values=[upload.filename or ""])
        destination = copy_into_product_media(temporary, str(product_id), name)
    finally:
        temporary.unlink(missing_ok=True)
    saved.append(destination)
    return destination


@router.post("/inventory", status_code=201)
async def create_inventory_product(
    payload: str = Form(..., description="InventoryProductIn as JSON"),
    product_photo: UploadFile = File(...),
    variant_photos: list[UploadFile] = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Add Inventory: one product, its variants, each variant's merchant SKUs and every photo, in one transaction.

    ``variant_photos`` are matched to ``variants`` by position. Variant quantities stay unassigned
    (no merchant balance) until a stock action allocates them, like every other creation path.
    """
    try:
        data = InventoryProductIn.model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_url=False, include_context=False)) from exc
    if len(variant_photos) != len(data.variants):
        raise HTTPException(status_code=422, detail="Every variant needs exactly one photo.")
    await _reject_duplicate(db, data.name, data.brand)

    await set_audit_actor(db, str(user.id))
    product = Product(
        name=data.name, brand=data.brand, description=data.description,
        status=initial_product_status(sum(variant.quantity for variant in data.variants)),
    )
    db.add(product)
    saved: list[Path] = []
    created_props: list[ProductProp] = []
    try:
        await db.flush()
        original = await _store_photo(product_photo, product.id, "original.jpg", saved)
        db.add(ProductImage(product_id=product.id, image_path=str(original), image_type="original", variant="original"))
        for index, (variant, photo) in enumerate(zip(data.variants, variant_photos, strict=True), start=1):
            photo_path = await _store_photo(photo, product.id, f"variant-{index}-{uuid4().hex}.jpg", saved)
            created_props.append(await create_product_prop_batch(
                db, product, price=variant.price, quantity=variant.quantity,
                color_name=variant.color_name, color_hex=variant.color_hex, currency=variant.currency,
                description=variant.description, photo_path=str(photo_path),
                merchant_skus=[(entry.merchant_id, entry.sku) for entry in variant.merchant_skus],
                actor_user_id=str(user.id), movement_type="initial_batch",
                note=f"Variant {index} created from the Add Inventory form.",
            ))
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
        "product": serialize_product(created) if created else None,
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
    product = await _load_product(db, product_id, for_update=target_merchant_quantity is not None)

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

    for field, value in changes.items():
        if field in {"name", "brand", "description", "status"}:
            if field == "brand" and isinstance(value, str):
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
    return {"product": serialize_product(product) if product else None}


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
    return {"movement": movement, "product": serialize_product(refreshed) if refreshed else None}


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
            description=payload.description,
            merchant_skus=[(entry.merchant_id, entry.sku) for entry in payload.merchant_skus],
        )
        await db.commit()
        await db.refresh(prop)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=value_error_detail(exc)) from exc
    refreshed = await _load_product(db, str(product_id))
    prop_data = next((row for row in (serialize_product(refreshed) or {}).get("product_props", []) if row["id"] == str(prop.id)), None)
    return {"product_prop": prop_data, "product": serialize_product(refreshed) if refreshed else None}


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
    serialized = serialize_product(refreshed) if refreshed else None
    prop_data = next((row for row in (serialized or {}).get("product_props", []) if row["id"] == str(prop_id)), None)
    return {"product_prop": prop_data, "product": serialized}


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


@router.post("/{product_id}/images", status_code=201)
async def add_product_image(
    product_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    product = await _load_product(db, product_id)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    uploaded = await save_upload(file, private=True)
    destination = copy_into_product_media(uploaded, str(product.id), f"{uuid4().hex}.jpg")
    image = ProductImage(product_id=product.id, image_path=str(destination), image_type="original")
    db.add(image)
    await db.commit()
    await db.refresh(image)
    await index_product_images(db, product, image_ids=[str(image.id)], actor_user_id=user.id)
    return {"image_id": str(image.id), "url": public_media_url(destination)}


@router.post("/{product_id}/props/{prop_id}/image", status_code=201)
async def add_product_prop_image(
    product_id: str,
    prop_id: UUID,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_admin_or_dev),
):
    """Store the optional photo on one specific batch; never on another batch."""
    product = await _load_product(db, product_id, for_update=True)
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    prop = next((item for item in product.product_props if item.id == prop_id), None)
    if prop is None:
        raise HTTPException(status_code=404, detail="Product batch not found")

    uploaded = await save_upload(file, private=True)
    destination = copy_into_product_media(
        uploaded, str(product.id), f"batch-{prop.id}-{uuid4().hex}.jpg"
    )
    previous_path = Path(prop.photo_path) if prop.photo_path else None
    prop.photo_path = str(destination)
    try:
        await set_audit_actor(db, str(user.id))
        await db.commit()
    except Exception:
        await db.rollback()
        destination.unlink(missing_ok=True)
        raise
    finally:
        uploaded.unlink(missing_ok=True)

    if previous_path:
        try:
            previous_path.resolve().relative_to(
                (settings.media_dir / "products" / str(product.id)).resolve()
            )
        except ValueError:
            pass
        else:
            previous_path.unlink(missing_ok=True)
    return {
        "product_id": str(product.id),
        "product_prop_id": str(prop.id),
        "photo_url": public_media_url(destination),
    }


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
