import asyncio
import shutil
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import (
    get_current_user,
    require_admin_or_dev,
    require_product_editor,
)
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import Product, ProductProp, ProductBarcode, ProductImage, ProductMerchantStock, User, Merchant
from app.schemas.auth import ProductCreate, ProductUpdate, ProductStockReceive, ProductPropCreate, ProductPropUpdate
from app.services.barcodes import new_internal_barcode, write_code128_svg, decode_barcodes
from app.services.catalog import get_product_by_barcode, serialize_product, set_audit_actor
from app.services.inventory import (
    allocate_unassigned_stock, apply_merchant_stock_delta, create_product_prop_batch, update_product_prop_fields,
    product_prop_dict, get_product_prop,
)
from app.services.storage import save_upload, public_media_url, copy_into_product_media
from app.services.vector_search import index_image, search_image, delete_product_images
from app.services.image_match_scoring import filter_image_matches
from app.services.product_command_rules import resolve_batch_color

router = APIRouter(prefix="/api/v1/products", tags=["Products"])


async def _load_product(db: AsyncSession, product_id: str, *, for_update: bool = False) -> Product | None:
    try:
        parsed = UUID(product_id)
    except ValueError:
        return None
    statement = (
        select(Product)
        .where(Product.id == parsed)
        .options(
            selectinload(Product.images), selectinload(Product.barcodes), selectinload(Product.merchant_from),
            selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
        )
    )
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
        .options(
            selectinload(Product.images), selectinload(Product.barcodes),
            selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
        )
    )).all()
    return {"items": [serialize_product(product) for product in rows], "limit": limit, "offset": offset}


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
            .options(
                selectinload(Product.images), selectinload(Product.barcodes),
                selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
            )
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


@router.post("", status_code=201)
async def create_product(
    payload: ProductCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_product_editor),
):
    if payload.batches is not None and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Creating products with multiple batches is restricted to Admin and Dev accounts.")
    if payload.batches is not None:
        batches_quantity = sum(int(batch.quantity) for batch in payload.batches)
        if batches_quantity != payload.quantity:
            raise HTTPException(status_code=422, detail="Product quantity must equal the sum of all batch quantities.")

    await set_audit_actor(db, str(user.id))
    if payload.quantity > 0 and user.role not in {"admin", "dev"}:
        raise HTTPException(status_code=403, detail="Only Admin/Dev may set a positive initial quantity. Assign a merchant later in the stock workflow.")

    merchant = None
    if payload.merchant_id is not None:
        merchant = await db.get(Merchant, payload.merchant_id)
        if merchant is None:
            raise HTTPException(
                status_code=404,
                detail="Merchant not found."
            )

    product = Product(
        name=payload.name,
        merchant_from=merchant,
        brand=payload.brand.strip() if payload.brand else None,
        sku=payload.sku,
        description=payload.description,
        color_name=payload.color_name.strip(),
        color_hex=payload.color_hex.upper(),
        price=payload.price,
        quantity=0,
        status="active",
    )
    db.add(product)
    await db.flush()
    created_props: list[ProductProp] = []
    try:
        if payload.batches is not None:
            for index, batch in enumerate(payload.batches, start=1):
                prop = await create_product_prop_batch(
                    db,
                    product,
                    price=batch.price if batch.price is not None else payload.price,
                    quantity=batch.quantity,
                    color_name=batch.color_name,
                    color_hex=batch.color_hex,
                    currency=payload.currency,
                    actor_user_id=str(user.id),
                    note=f"Initial ProductProp batch {index} created with product creation form.",
                    movement_type="initial_batch",
                    description=batch.description,
                )
                created_props.append(prop)
        else:
            # Backward compatibility for older clients and approved creation flows.
            prop = await create_product_prop_batch(
                db, product, price=payload.price, quantity=payload.quantity,
                color_name=payload.color_name, color_hex=payload.color_hex,
                currency=payload.currency,
                actor_user_id=str(user.id),
                note="Initial ProductProp batch created with unassigned quantity.",
                movement_type="initial_batch",
            )
            created_props.append(prop)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    is_external = bool(payload.barcode)
    value = payload.barcode.strip() if payload.barcode else new_internal_barcode()
    existing = await db.scalar(select(ProductBarcode).where(ProductBarcode.value == value))
    if existing:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Barcode already assigned")
    barcode_path = None if is_external else write_code128_svg(value, str(product.id))
    db.add(ProductBarcode(
        product_id=product.id,
        value=value,
        symbology=(payload.barcode_format or "EXTERNAL") if is_external else "CODE_128",
        source="external" if is_external else "internal",
        is_primary=True,
        file_path=str(barcode_path) if barcode_path else None,
    ))
    try:
        await db.commit()
        product_id = str(product.id)
        product = await _load_product(db, product_id)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="SKU or barcode already exists") from exc
    return {
        "product": serialize_product(product) if product else None,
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


    if "merchant_id" in changes and changes['merchant_id']:
        merchant = await db.get(Merchant, changes['merchant_id'])
        if not merchant:
            raise HTTPException(
                status_code=404,
                detail="Merchant not found."
            )
        product.merchant_from = merchant


    if "sku" in changes and changes["sku"]:
        duplicate = await db.scalar(
            select(Product.id).where(Product.sku == changes["sku"], Product.id != product.id)
        )
        if duplicate:
            raise HTTPException(status_code=409, detail="SKU already assigned")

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
        from app.services.inventory import oldest_product_prop, get_product_prop, update_product_prop_fields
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
        if field in {"name", "brand", "sku", "description", "status"}:
            if field == "brand" and isinstance(value, str):
                value = value.strip() or None
            if field == "color_name" and isinstance(value, str):
                value = value.strip()
            if field == "color_hex" and isinstance(value, str):
                value = value.upper()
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
                product_color_name=product.color_name,
                product_color_hex=product.color_hex,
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
                "product_quantity": int(product.quantity or 0),
                "batch_created": True,
            }
        else:
            movement = await allocate_unassigned_stock(
                db, product, merchant_identifier=payload.merchant_id,
                quantity=payload.quantity, product_prop_id=payload.product_prop_id,
                actor_user_id=str(user.id), note=payload.note,
            )
        if product.quantity < payload.quantity:
            raise HTTPException(status_code=422,
                                detail="Product Quantity can not be less than Zero!")
        product.quantity-=payload.quantity
        db.add(product)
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
        product_color_name=product.color_name,
        product_color_hex=product.color_hex,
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
        )
        await db.commit()
        await db.refresh(prop)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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
    await set_audit_actor(db, str(user.id))
    try:
        prop = await update_product_prop_fields(db, product, prop_id, **changes)
        await db.commit()
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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

    # Keep the vector index and filesystem in sync with the catalog deletion.
    await asyncio.to_thread(delete_product_images, str(product_id))
    shutil.rmtree(product_dir, ignore_errors=True)
    for path in barcode_paths:
        path.unlink(missing_ok=True)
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
    await asyncio.to_thread(
        index_image,
        image_id=str(image.id),
        product_id=str(product.id),
        image_path=str(destination),
        image_type="original",
    )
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
    if not barcode or not barcode.file_path or not Path(barcode.file_path).is_file():
        raise HTTPException(status_code=404, detail="Barcode not found")
    return FileResponse(barcode.file_path, media_type="image/svg+xml", filename=f"{barcode.value}.svg")
