from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.services.field_errors import FieldValueError
from app.core.config import settings
from app.core.permissions import can_manage_stock, can_write_products
from app.models.entities import (
    Product, ProductAttribute, ProductBarcode, ProductImage, ProductMerchantStock, ProductProp, ProductPropsMerchantsSku,
)
from app.services.media import media_list, cover_path
from app.services.product_aggregates import first_sku, serialize_merchant_skus
from app.services.product_descriptions import split_bilingual_description


def product_load_options():
    """Eager loads everything serialize_product reads (async sessions cannot lazy-load)."""
    return (
        selectinload(Product.manufacturer),
        selectinload(Product.subcategory),
        selectinload(Product.attributes).joinedload(ProductAttribute.attribute),
        selectinload(Product.images),
        selectinload(Product.media),
        selectinload(Product.barcodes),
        selectinload(Product.product_props).selectinload(ProductProp.media),
        selectinload(Product.product_props).selectinload(ProductProp.barcodes),
        selectinload(Product.merchant_from),
        selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
        selectinload(Product.product_props).selectinload(ProductProp.sku_rel).selectinload(ProductPropsMerchantsSku.merchant),
    )


async def get_product_by_barcode(db: AsyncSession, value: str) -> Product | None:
    statement = (
        select(Product)
        .join(ProductBarcode)
        .where(ProductBarcode.value == value.strip())
        .options(*product_load_options())
    )
    return await db.scalar(statement)


async def get_product(db: AsyncSession, product_id: str) -> Product | None:
    try:
        parsed = UUID(str(product_id))
    except ValueError:
        return None
    return await db.scalar(
        select(Product).where(Product.id == parsed).options(*product_load_options())
        .execution_options(populate_existing=True)
    )


def _loaded(obj, attribute: str) -> list:
    """A relationship's loaded rows, never triggering an (async-unsafe) lazy load."""
    return list(obj.__dict__.get(attribute) or [])


def _iso(value) -> str | None:
    return value.isoformat() if value else None


def _serialize_prop(prop: ProductProp, product: Product) -> tuple[dict, int, int, Decimal]:
    stocks = _loaded(prop, "merchant_stocks")
    named = [(stock, stock.__dict__.get("merchant")) for stock in stocks]
    allocations = [
        {"merchant_id": str(stock.merchant_id), "merchant_name": merchant.name if merchant else None,
         "quantity": max(int(stock.quantity or 0), 0)}
        for stock, merchant in sorted(named, key=lambda pair: pair[1].name if pair[1] else "")
    ]
    price = Decimal(str(prop.price or Decimal("0.00")))
    quantity = max(int(prop.quantity or 0), 0)
    allocated = sum(item["quantity"] for item in allocations)
    total = (price * quantity).quantize(Decimal("0.01"))
    sku_rows = _loaded(prop, "sku_rel")
    media = _loaded(prop, "media")
    barcode = next(iter(_loaded(prop, "barcodes")), None)
    source = product.__dict__.get("merchant_from")
    data = {
        "id": str(prop.id),
        "price": format(price, ".2f"),
        "quantity": quantity,
        "merchant_id": str(product.merchant_id) if product.merchant_id else None,
        "merchant_from": source.name if source else None,
        "allocated_quantity": allocated,
        "unassigned_quantity": max(quantity - allocated, 0),
        "batch_total_value": format(total, ".2f"),
        "currency": str(prop.currency or settings.product_currency).upper(),
        "color_name": prop.color_name,
        "color_hex": prop.color_hex,
        "description_ar": prop.description_ar,
        "description_en": prop.description_en,
        "set_of": prop.set_of,
        "shape": prop.shape, "material": prop.material, "style": prop.style,
        "label": prop.label,
        "size": prop.size,
        "fn_sku": prop.fn_sku,
        "source_url": prop.source_url,  # the store page it was imported from (Add store)
        "photo_url": media_url(prop.photo_path) if prop.photo_path and Path(prop.photo_path).is_file() else None,
        # Every photo and video of the variant (the cover photo is the first photo), and the variant's own barcode.
        "photos": media_list(media, "photo"),
        "videos": media_list(media, "video"),
        # Made by the AI assistant for this variant (kept apart from its own photos and videos).
        "generated_photos": media_list(media, "photo", generated=True),
        "generated_videos": media_list(media, "video", generated=True),
        "barcode": barcode.value if barcode else None,
        "barcode_image": f"/api/v1/products/{product.id}/props/{prop.id}/barcode.svg" if barcode else None,
        "created_by_user_id": str(getattr(prop, "created_by_user_id", None) or "") or None,
        "sku": first_sku(sku_rows),
        "merchant_skus": serialize_merchant_skus(sku_rows),
        "created_at": _iso(prop.created_at),
        "updated_at": _iso(prop.updated_at),
        "merchant_stocks": allocations,
    }
    return data, quantity, allocated, total


def serialize_product(product: Product, confidence: float | None = None) -> dict:
    """API shape of a product. Price, quantity, colour and SKU are summaries of its variants."""
    barcodes = _loaded(product, "barcodes")
    primary = next((item for item in barcodes if item.is_primary), None)
    images = []
    for image in sorted(_loaded(product, "images"), key=lambda item: (item.image_type != "original", item.variant or "", str(item.id))):
        url = media_url(image.image_path)
        if url and Path(image.image_path).is_file():
            images.append({"id": str(image.id), "url": url, "variant": image.variant or image.image_type, "image_type": image.image_type})
    original_image = next((item for item in images if item["image_type"] == "original"), None)
    props = sorted(_loaded(product, "product_props"), key=lambda item: (item.created_at, str(item.id)))
    serialized_props, value_by_currency = [], defaultdict(lambda: Decimal("0.00"))
    total_quantity = allocated_quantity = 0
    for prop in props:
        data, quantity, allocated, value = _serialize_prop(prop, product)
        serialized_props.append(data)
        total_quantity += quantity
        allocated_quantity += allocated
        value_by_currency[data["currency"]] += value
    available_quantity = max(total_quantity - allocated_quantity, 0)
    latest = serialized_props[-1] if serialized_props else None
    value_rows = [
        {"currency": currency, "amount": format(amount.quantize(Decimal("0.01")), ".2f")}
        for currency, amount in sorted(value_by_currency.items())
    ]
    single_currency = value_rows[0] if len(value_rows) == 1 else None  # never add different currencies
    result = {
        "id": str(product.id),
        "product_id": str(product.id),
        "name": product.name,
        "name_ar": product.name_ar,
        "brand": product.brand,
        "category_id": str(product.category_id),
        "category": product.category,
        "manufacturer_id": str(product.manufacturer_id) if product.manufacturer_id else None,
        "manufacturer_name": getattr(product.__dict__.get("manufacturer"), "name", None),
        "subcategory_id": str(product.subcategory_id) if product.subcategory_id else None,
        "subcategory_name": getattr(product.__dict__.get("subcategory"), "name", None),
        "product_length": format(product.product_length.normalize(), "f") if product.product_length is not None else None,
        "product_length_unit": product.product_length_unit,
        "product_width": format(product.product_width.normalize(), "f") if product.product_width is not None else None,
        "product_width_unit": product.product_width_unit,
        "product_height": format(product.product_height.normalize(), "f") if product.product_height is not None else None,
        "product_height_unit": product.product_height_unit,
        "product_weight": format(product.product_weight.normalize(), "f") if product.product_weight is not None else None,
        "product_weight_unit": product.product_weight_unit,
        "packaging_length": format(product.packaging_length.normalize(), "f") if product.packaging_length is not None else None,
        "packaging_length_unit": product.packaging_length_unit,
        "packaging_width": format(product.packaging_width.normalize(), "f") if product.packaging_width is not None else None,
        "packaging_width_unit": product.packaging_width_unit,
        "packaging_height": format(product.packaging_height.normalize(), "f") if product.packaging_height is not None else None,
        "packaging_height_unit": product.packaging_height_unit,
        "packaging_weight": format(product.packaging_weight.normalize(), "f") if product.packaging_weight is not None else None,
        "packaging_weight_unit": product.packaging_weight_unit,
        "packaging_type": product.packaging_type, "units_per_carton": product.units_per_carton,
        "fragile": product.fragile,
        "finish_type": product.finish_type,
        "country_of_origin": product.country_of_origin,
        "recommended_use": product.recommended_use,
        "special_features": product.special_features,
        "included_components": product.included_components,
        "care_instructions": product.care_instructions,
        "assembly_required": product.assembly_required,
        "attributes": [{"attribute_id": str(row.attribute_id), "name": row.attribute.name, "value": row.value}
                       for row in _loaded(product, "attributes")],
        "fn_sku": product.fn_sku,
        "description_ar": product.description_ar,
        "description_en": product.description_en,
        "bullets_ar": product.bullets_ar or [],
        "bullets_en": product.bullets_en or [],
        # Summaries of the newest variant (kept for older clients and the chat assistant).
        "price": latest["price"] if latest else "0.00",
        "currency": latest["currency"] if latest else settings.product_currency.upper(),
        "color_name": latest["color_name"] if latest else None,
        "color_hex": latest["color_hex"] if latest else None,
        "sku": next((item["sku"] for item in serialized_props if item["sku"]), None),
        # quantity = units available in the warehouse (not yet allocated to a merchant).
        "quantity": available_quantity,
        "total_quantity": total_quantity,
        "available_quantity": available_quantity,
        "allocated_quantity": allocated_quantity,
        "status": product.status,
        "stock_status": "in_stock" if available_quantity > 0 else "sold_out",
        "created_at": _iso(product.created_at),
        "updated_at": _iso(product.updated_at),
        "barcode": primary.value if primary else None,
        "barcode_format": primary.symbology if primary else None,
        "barcode_image": f"/api/v1/products/{product.id}/barcode.svg" if primary else None,
        "images": images,
        "videos": media_list([item for item in _loaded(product, "media") if item.product_prop_id is None], "video"),
        "original_image": original_image,
        "product_props": serialized_props,
        "inventory_value": single_currency["amount"] if single_currency else None,
        "inventory_value_currency": single_currency["currency"] if single_currency else None,
        "inventory_value_by_currency": value_rows,
    }
    # The product's photo is its first variant's first photo (an older product without one keeps its own photo).
    cover = cover_path(props)
    cover_url = media_url(cover) if cover else (original_image["url"] if original_image else None)
    result["cover_url"] = cover_url
    result["photo_count"] = sum(len(item["photos"]) for item in serialized_props)
    result["image"] = cover_url
    if confidence is not None:
        result["confidence"] = confidence
        result["similarity_score"] = confidence
        result["score_percent"] = round(float(confidence) * 100.0, 2)
    return result


async def serialize_products_priced(db: AsyncSession, products: list[Product]) -> list[dict]:
    """serialize_product for a page of products, plus the averages taken from their stock-ins (services/stock_pricing.py)."""
    from app.services.stock_pricing import apply_averages, stock_in_averages

    serialized = [serialize_product(product) for product in products]
    apply_averages(serialized, await stock_in_averages(db, [product.id for product in products]))
    return serialized


async def serialize_product_priced(db: AsyncSession, product: Product | None, confidence: float | None = None) -> dict | None:
    """One product with its stock-in averages (``avg_price_by_currency``; ``avg_price`` on each variant)."""
    if product is None:
        return None
    from app.services.stock_pricing import apply_averages, stock_in_averages

    serialized = serialize_product(product, confidence)
    apply_averages([serialized], await stock_in_averages(db, [product.id]))
    return serialized


def media_url(stored_path: str) -> str:
    path = Path(stored_path)
    try:
        relative = path.resolve().relative_to(settings.media_dir.resolve())
    except ValueError:
        # Stored records should always point inside media_dir. Fail closed.
        return ""
    return "/media/" + relative.as_posix()


async def set_audit_actor(db: AsyncSession, actor_user_id: str | None) -> None:
    """Attach the authenticated actor to PostgreSQL audit-trigger events."""
    if actor_user_id:
        await db.execute(
            text("SELECT set_config('app.actor_user_id', :actor_id, true)"),
            {"actor_id": str(actor_user_id)},
        )


def _validated_price(value: Decimal | str | int | float | None) -> Decimal:
    if value is None:
        raise FieldValueError("Product price is required; zero must be entered explicitly when intended.", field="price", reason="price_invalid")
    try:
        result = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise FieldValueError("Product price must be a valid non-negative number.", field="price", reason="price_invalid") from exc
    if not result.is_finite() or result < 0 or result > Decimal("9999999999.99"):
        raise FieldValueError("Product price must fit NUMERIC(12,2) and cannot be negative.", field="price", reason="price_invalid")
    return result


def _validated_price_delta(value: Decimal | str | int | float | None) -> Decimal:
    """Validate a signed absolute money adjustment (not a percentage)."""
    if value is None:
        raise ValueError("Price change is required.")
    try:
        result = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Price change must be a valid money amount.") from exc
    if not result.is_finite() or result == 0 or abs(result) > Decimal("9999999999.99"):
        raise ValueError("Price change must be non-zero and fit NUMERIC(12,2).")
    return result


def _validated_quantity(value: int | None) -> int:
    if value is None:
        raise FieldValueError("Product quantity is required; zero must be entered explicitly when intended.", field="quantity", reason="quantity_invalid")
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 2_147_483_647:
        raise FieldValueError("Product quantity must be a non-negative integer.", field="quantity", reason="quantity_invalid")
    return value


def apply_quantity_delta(current_quantity: int, quantity_delta: int) -> int:
    """Return a validated new stock value for a relative add/remove operation."""
    if not isinstance(quantity_delta, int) or isinstance(quantity_delta, bool) or quantity_delta == 0:
        raise ValueError("Quantity change must be a non-zero integer.")
    if not isinstance(current_quantity, int) or isinstance(current_quantity, bool) or current_quantity < 0:
        raise ValueError("Current product quantity is invalid.")
    updated_quantity = current_quantity + quantity_delta
    if not 0 <= updated_quantity <= 2_147_483_647:
        raise ValueError(
            f"Quantity change would produce {updated_quantity}; the allowed range is 0 to 2,147,483,647."
        )
    return updated_quantity


async def update_product_price_quantity(
    db: AsyncSession,
    product_id: str,
    *,
    actor_role: str,
    price: Decimal | str | int | float | None = None,
    price_delta: Decimal | str | int | float | None = None,
    quantity: int | None = None,
    quantity_delta: int | None = None,
    product_prop_id: str | None = None,
    color_name: str | None = None,
    color_hex: str | None = None,
    currency: str | None = None,
    merchant_id: str | None = None,
    actor_user_id: str | None = None,
) -> Product | None:
    """Apply merchant-scoped stock movements; never edit ProductProp fields.

    Price/color/currency values may identify an existing batch for a stock
    movement, but this chatbot service never changes a batch's commercial data.
    Commercial edits are either a new ProductProp batch from chat or an
    Admin/Dev-only dashboard operation.
    """
    if not can_write_products(actor_role):
        raise PermissionError("Your role is read-only; you cannot update products.")
    if all(value is None for value in (price, price_delta, quantity, quantity_delta, color_name, color_hex, currency)):
        raise ValueError("Provide a stock quantity change.")
    if price is not None and price_delta is not None:
        raise ValueError("Price values cannot be combined with a relative price change.")
    if price_delta is not None:
        raise ValueError("Chatbot stock commands cannot change a batch price. Use a dashboard batch edit or create a new batch.")
    if quantity is not None and quantity_delta is not None:
        raise ValueError("Provide an exact quantity OR a relative quantity change, not both.")
    if (quantity is not None or quantity_delta is not None) and not can_manage_stock(actor_role):
        raise ValueError("Only Admin/Dev may change stock or assign a merchant balance.")
    stock_requested = quantity is not None or quantity_delta is not None
    if not stock_requested:
        raise ValueError(
            "Chatbot commands cannot edit an existing batch. Provide exact price and quantity to create a new batch; existing batches can only be edited from the dashboard by Admin/Dev."
        )
    if not merchant_id:
        raise ValueError("Select a merchant/receiving merchant for every stock change.")

    try:
        parsed_id = UUID(str(product_id))
    except (ValueError, TypeError):
        return None
    price_value = _validated_price(price) if price is not None else None
    price_delta_value = _validated_price_delta(price_delta) if price_delta is not None else None
    quantity_value = _validated_quantity(quantity) if quantity is not None else None
    if quantity_delta is not None and (not isinstance(quantity_delta, int) or isinstance(quantity_delta, bool) or quantity_delta == 0):
        raise ValueError("Quantity change must be a non-zero integer.")

    product = await db.scalar(
        select(Product).where(Product.id == parsed_id).with_for_update()
        .options(selectinload(Product.product_props))
    )
    if product is None:
        return None
    await set_audit_actor(db, actor_user_id)
    from app.services.inventory import (
        allocate_unassigned_stock, apply_merchant_stock_delta, find_matching_product_prop,
        get_product_prop,
    )

    stock_operation_result = None
    prop = None
    batch_selectors_supplied = any(value is not None for value in (price_value, color_name, color_hex, currency))

    if product_prop_id:
        try:
            prop = await get_product_prop(db, product.id, UUID(str(product_prop_id)), for_update=True)
        except ValueError:
            prop = None
        if prop is None:
            raise ValueError("The selected price/color batch does not belong to this product.")
        if price_value is not None and Decimal(str(prop.price)) != price_value:
            raise ValueError("The supplied price does not match the selected batch. No batch fields were changed.")
        if color_name is not None and str(prop.color_name or "").casefold() != str(color_name).casefold():
            raise ValueError("The supplied color does not match the selected batch. No batch fields were changed.")
        if color_hex is not None and str(prop.color_hex or "").upper() != str(color_hex).upper():
            raise ValueError("The supplied color code does not match the selected batch. No batch fields were changed.")
        if currency is not None and str(prop.currency or "").upper() != str(currency).upper():
            raise ValueError("The supplied currency does not match the selected batch. No batch fields were changed.")
    elif stock_requested and batch_selectors_supplied:
        if price_delta_value is not None:
            raise ValueError("A relative price change cannot also select a stock batch. Select a ProductProp ID or use an exact price/color.")
        prop = await find_matching_product_prop(
            db, product.id, price=price_value, color_name=color_name,
            color_hex=color_hex, currency=currency, for_update=True,
        )
        if prop is None:
            raise ValueError("No existing ProductProp matches the supplied price/color/currency. Say 'create a new batch' to add a new receipt, or omit batch attributes to use FIFO.")
    elif stock_requested:
        # No batch attributes supplied: the stock service deliberately applies FIFO.
        prop = None
    # Price/color/currency are only selectors for stock movements here.
    # This chatbot-facing service intentionally never calls update_product_prop_fields.
    if quantity_value is not None:
        from app.services.inventory import set_merchant_stock_balance
        stock_operation_result = await set_merchant_stock_balance(
            db, product, merchant_identifier=merchant_id, quantity=quantity_value,
            product_prop_id=prop.id if prop else None,
            actor_user_id=actor_user_id,
            note="Merchant batch balance updated through catalog command.",
            price=Decimal(price) if price else None
        )
    elif quantity_delta is not None:
        if quantity_delta > 0:
            stock_operation_result = await allocate_unassigned_stock(
                db, product, merchant_identifier=merchant_id, quantity=quantity_delta,
                product_prop_id=prop.id if prop else None, actor_user_id=actor_user_id,
                note="Allocated unassigned batch stock to merchant.",
            )
        else:
            stock_operation_result = await apply_merchant_stock_delta(
                db, product, merchant_identifier=merchant_id, quantity_delta=quantity_delta,
                product_prop_id=prop.id if prop else None, actor_user_id=actor_user_id,
                note="Merchant batch stock changed through catalog command.",
                movement_type="stock_adjustment",
            )
    await db.commit()
    refreshed = await get_product(db, str(product.id))
    if refreshed is not None and stock_operation_result is not None:
        # Transient response metadata: not a mapped DB column. Allows the graph
        # to tell the user precisely which ProductProp FIFO/selector updated.
        setattr(refreshed, "_catalog_stock_result", stock_operation_result)
    return refreshed


async def create_draft_product(
    db: AsyncSession,
    *,
    name: str,
    description: str,
    source_image: Path,
    generated: list[dict],
    actor_role: str,
    price: Decimal | str | int | float | None = None,
    quantity: int | None = None,
    color_name: str | None = None,
    color_hex: str | None = None,
    currency: str | None = None,
    actor_user_id: str | None = None,
    commit: bool = True,
) -> Product:
    """Create a draft product; optionally leave commit to the caller for atomic workflows."""
    if not can_write_products(actor_role):
        raise PermissionError("Your role is read-only; you cannot create products.")
    # AI-generated product records must never receive invented zero defaults.
    # Validate both monetary and integer bounds before any rows or files are written.
    if price is None or quantity is None:
        raise ValueError("Both product price and quantity are required before creating a product.")
    price_value = _validated_price(price)
    quantity_value = _validated_quantity(quantity)
    if not name.strip() or not description.strip():
        raise ValueError("A product name and description are required before creating a product.")
    if not color_name or not color_name.strip():
        raise ValueError("Product color is required before creating a product.")
    if not color_hex or not __import__("re").fullmatch(r"#[0-9A-Fa-f]{6}", color_hex.strip()):
        raise ValueError("Choose a valid product color (hex format #RRGGBB).")
    if quantity and not can_manage_stock(actor_role):
        raise PermissionError("Only Admin/Dev may set a positive initial product quantity; merchant allocation happens later when stocking.")
    description_ar, description_en = split_bilingual_description(description)
    if not (description_ar and description_en):
        raise ValueError(
            "AI-generated product descriptions must contain Arabic first and English second."
        )
    if not source_image.is_file():
        raise ValueError("The original product image is missing; the product cannot be created.")
    if len(generated) != 3:
        raise ValueError("Exactly three generated product images are required.")
    variant_names = [str(item.get("variant") or "").strip() for item in generated]
    if any(not item for item in variant_names) or len(set(variant_names)) != 3:
        raise ValueError("Generated image variants must have three distinct names.")
    if any(not Path(str(item.get("path") or "")).is_file() for item in generated):
        raise ValueError("A generated product image is missing; the product cannot be created.")

    from app.services.storage import copy_into_product_media
    from app.services.barcodes import new_internal_barcode, write_code128_svg

    await set_audit_actor(db, actor_user_id)
    # Price, quantity and colour belong to the first variant (ProductProp), created below.
    product = Product(
        name=name[:255] or "New product", description_ar=description_ar, description_en=description_en, merchant_id=None, status="draft",
    )
    db.add(product)
    await db.flush()
    from app.services.inventory import create_product_prop_batch
    variant = await create_product_prop_batch(
        db, product, price=price_value, quantity=quantity_value,
        color_name=color_name, color_hex=color_hex,
        currency=currency or settings.product_currency.upper(),
        actor_user_id=actor_user_id,
        note="Initial ProductProp batch created from image-search workflow.",
        movement_type="initial_stock",
    )

    barcode_value = new_internal_barcode()
    barcode_path = write_code128_svg(barcode_value, str(product.id))
    db.add(ProductBarcode(
        product_id=product.id,
        value=barcode_value,
        symbology="CODE_128",
        source="internal",
        is_primary=True,
        file_path=str(barcode_path),
    ))

    image_records: list[ProductImage] = []
    original_dest = copy_into_product_media(source_image, str(product.id), "original.jpg")
    image_records.append(ProductImage(
        product_id=product.id,
        image_path=str(original_dest),
        image_type="original",
        variant="original",
    ))

    db.add_all(image_records)
    await db.flush()
    # The photo is the variant's own (so it is the product's photo: its first variant's first photo, the same file);
    # the AI-generated images belong to the variant too, shown apart from its own photos.
    from app.services.media import add_media
    await add_media(db, product.id, variant, kind="photo", path=Path(original_dest), actor_user_id=actor_user_id)
    for item in generated:
        destination = copy_into_product_media(Path(item["path"]), str(product.id), f"{item['variant']}.png")
        await add_media(db, product.id, variant, kind="photo", path=Path(destination), content_type="image/png",
                        actor_user_id=actor_user_id, generated=True)
    if commit:
        await db.commit()
    product_result = await get_product(db, str(product.id))
    if product_result is None:
        raise RuntimeError("Created product could not be reloaded")
    if commit:
        await index_product_images(db, product_result)
    return product_result


async def index_product_images(
    db: AsyncSession, product: Product, *, image_ids: list[str] | None = None, actor_user_id=None,
) -> str | None:
    """Queue the image-search indexing of a product's photos (after the owning transaction committed).

    Runs in the background worker, so saving a product never waits for the vision model or Qdrant.
    """
    if not product.images and not image_ids:
        return None
    from app.services.background_jobs import enqueue_job
    kwargs = {"product_id": str(product.id)}
    if image_ids:
        kwargs["image_ids"] = [str(item) for item in image_ids]
    return await enqueue_job(db, "products.index_images", kwargs, resource=("product", product.id), actor_user_id=actor_user_id)
