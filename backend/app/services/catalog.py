from decimal import Decimal, InvalidOperation
from collections import defaultdict
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.permissions import can_manage_stock, can_write_products
from app.models.entities import Product, ProductProp, ProductBarcode, ProductImage, ProductMerchantStock, Merchant
from app.services.storage import public_media_url
from app.services.product_descriptions import split_bilingual_description


async def get_product_by_barcode(db: AsyncSession, value: str) -> Product | None:
    statement = (
        select(Product)
        .join(ProductBarcode)
        .where(ProductBarcode.value == value.strip())
        .options(
            selectinload(Product.barcodes), selectinload(Product.images),
            selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
        )
    )
    return await db.scalar(statement)


async def get_product(db: AsyncSession, product_id: str) -> Product | None:
    try:
        parsed = UUID(product_id)
    except ValueError:
        return None
    return await db.scalar(
        select(Product)
        .where(Product.id == parsed)
        .options(
            selectinload(Product.barcodes), selectinload(Product.images),
            selectinload(Product.product_props).selectinload(ProductProp.merchant_stocks).selectinload(ProductMerchantStock.merchant),
        )
    )


def serialize_product(product: Product, confidence: float | None = None) -> dict:
    primary = next((item for item in product.barcodes if item.is_primary), None)

    ordered_images = sorted(
        product.images,
        key=lambda image: (
            image.image_type != "original",
            image.variant or "",
            str(image.id),
        ),
    )

    serialized_images = []

    for image in ordered_images:
        url = media_url(image.image_path)

        if not url or not Path(image.image_path).is_file():
            continue

        serialized_images.append({
            "id": str(image.id),
            "url": url,
            "variant": image.variant or image.image_type,
            "image_type": image.image_type,
        })

    original_image = next(
        (item for item in serialized_images if item["image_type"] == "original"),
        None,
    )

    description_ar, description_en = split_bilingual_description(
        product.description
    )

    props = sorted(
        list(getattr(product, "product_props", []) or []),
        key=lambda item: (item.created_at, str(item.id)),
    )

    serialized_props = []

    product_value_by_currency: dict[str, Decimal] = defaultdict(
        lambda: Decimal("0.00")
    )

    # Product-level inventory totals.
    product_total_quantity = 0
    product_allocated_quantity = 0
    product_available_quantity = 0

    for prop in props:
        merchant_stocks = list(prop.merchant_stocks or [])

        allocations = []

        for stock in sorted(
            merchant_stocks,
            key=lambda item: (
                item.merchant.name if item.merchant else ""
            ),
        ):
            stock_quantity = max(int(stock.quantity or 0), 0)

            allocations.append({
                "merchant_id": str(stock.merchant_id),
                "merchant_name": (
                    stock.merchant.name if stock.merchant else None
                ),
                "quantity": stock_quantity,
            })

        batch_price = Decimal(str(prop.price or Decimal("0.00")))
        batch_quantity = max(int(prop.quantity or 0), 0)

        # Quantities already allocated to merchants.
        allocated_quantity = sum(
            max(int(stock.quantity or 0), 0)
            for stock in merchant_stocks
        )

        # Remaining stock available in this batch.
        unassigned_quantity = max(
            batch_quantity - allocated_quantity,
            0,
        )

        # Aggregate quantities across all batches.
        product_total_quantity += batch_quantity
        product_allocated_quantity += allocated_quantity
        product_available_quantity += unassigned_quantity

        batch_currency = str(
            prop.currency or settings.product_currency.upper()
        ).upper()

        batch_total = (
            batch_price * Decimal(batch_quantity)
        ).quantize(Decimal("0.01"))

        product_value_by_currency[batch_currency] += batch_total
        product_merchant_name = ''
        serialized_props.append({
            "id": str(prop.id),
            "price": format(batch_price, ".2f"),
            "quantity": batch_quantity,
            "merchant_id":   product.merchant_id,
            "merchant_from": product.merchant_from.name if product.merchant_from else None,
            "allocated_quantity": allocated_quantity,
            "unassigned_quantity": unassigned_quantity,
            # "unassigned_quantity": prop.quantity,
            "batch_total_value": format(batch_total, ".2f"),
            "currency": batch_currency,
            "color_name": prop.color_name,
            "color_hex": prop.color_hex,
            "description": prop.description,
            "photo_url": (
                media_url(prop.photo_path)
                if prop.photo_path and Path(prop.photo_path).is_file()
                else None
            ),
            "created_at": (
                prop.created_at.isoformat() if prop.created_at else None
            ),
            "updated_at": (
                prop.updated_at.isoformat() if prop.updated_at else None
            ),
            "merchant_stocks": allocations,
        })

    # Backward compatibility for products without ProductProp batches.
    if not props:
        product_total_quantity = max(
            int(product.quantity or 0),
            0,
        )
        product_available_quantity = product_total_quantity
        product_allocated_quantity = 0

    latest_prop = props[-1] if props else None

    currency = (
        latest_prop.currency
        if latest_prop
        else settings.product_currency.upper()
    )

    inventory_value_by_currency = [
        {
            "currency": value_currency,
            "amount": format(amount.quantize(Decimal("0.01")), ".2f"),
        }
        for value_currency, amount in sorted(
            product_value_by_currency.items()
        )
    ]

    # Never combine values from different currencies.
    inventory_value = (
        inventory_value_by_currency[0]["amount"]
        if len(inventory_value_by_currency) == 1
        else None
    )

    inventory_value_currency = (
        inventory_value_by_currency[0]["currency"]
        if len(inventory_value_by_currency) == 1
        else None
    )

    result = {
        "id": str(product.id),
        "product_id": str(product.id),
        "sku": product.sku,
        "name": product.name,
        "brand": product.brand,

        # Legacy summary fields.
        "color_name": (
            latest_prop.color_name
            if latest_prop
            else product.color_name
        ),
        "color_hex": (
            latest_prop.color_hex
            if latest_prop
            else product.color_hex
        ),

        "description": product.description,
        "description_ar": description_ar,
        "description_en": description_en,

        "price": format(
            (
                latest_prop.price
                if latest_prop
                else product.price
            ) or Decimal("0.00"),
            ".2f",
        ),

        "currency": currency,

        # IMPORTANT:
        # quantity now represents AVAILABLE warehouse stock.
        # Older frontend components using product.quantity
        # will therefore display the remaining available quantity.
        # "quantity": product_available_quantity,
        "quantity": product.quantity,

        # Explicit inventory totals.
        "total_quantity": product_total_quantity,
        # "available_quantity": product_available_quantity,
        "available_quantity": product.quantity,
        "allocated_quantity": product_allocated_quantity,

        "status": product.status,

        "stock_status": (
            "in_stock"
            if product_available_quantity > 0
            else "sold_out"
        ),

        "created_at": (
            product.created_at.isoformat()
            if product.created_at
            else None
        ),
        "updated_at": (
            product.updated_at.isoformat()
            if product.updated_at
            else None
        ),

        "barcode": primary.value if primary else None,
        "barcode_format": primary.symbology if primary else None,
        "barcode_image": (
            f"/api/v1/products/{product.id}/barcode.svg"
            if primary
            else None
        ),

        "images": serialized_images,
        "original_image": original_image,
        "product_props": serialized_props,

        "inventory_value": inventory_value,
        "inventory_value_currency": inventory_value_currency,
        "inventory_value_by_currency": inventory_value_by_currency,
    }

    if original_image:
        result["image"] = original_image["url"]

    if confidence is not None:
        result["confidence"] = confidence
        result["similarity_score"] = confidence
        result["score_percent"] = round(
            float(confidence) * 100.0,
            2,
        )

    return result


# def serialize_product(product: Product, confidence: float | None = None) -> dict:
#     primary = next((item for item in product.barcodes if item.is_primary), None)
#     ordered_images = sorted(
#         product.images,
#         key=lambda image: (image.image_type != "original", image.variant or "", str(image.id)),
#     )
#     serialized_images = []
#     for image in ordered_images:
#         url = media_url(image.image_path)
#         if not url or not Path(image.image_path).is_file():
#             continue
#         serialized_images.append({
#             "id": str(image.id), "url": url,
#             "variant": image.variant or image.image_type,
#             "image_type": image.image_type,
#         })
#     original_image = next((item for item in serialized_images if item["image_type"] == "original"), None)
#     description_ar, description_en = split_bilingual_description(product.description)
#
#     props = sorted(
#         list(getattr(product, "product_props", []) or []),
#         key=lambda item: (item.created_at, str(item.id)),
#     )
#     serialized_props = []
#     product_value_by_currency: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
#     for prop in props:
#         allocations = []
#         for stock in sorted(prop.merchant_stocks or [], key=lambda item: (item.merchant.name if item.merchant else "")):
#             allocations.append({
#                 "merchant_id": str(stock.merchant_id),
#                 "merchant_name": stock.merchant.name if stock.merchant else None,
#                 "quantity": int(stock.quantity or 0),
#             })
#         batch_price = Decimal(str(prop.price or Decimal("0.00")))
#         batch_quantity = int(prop.quantity or 0)
#         allocated_quantity = sum(int(stock.quantity or 0) for stock in (prop.merchant_stocks or []))
#         unassigned_quantity = max(batch_quantity - allocated_quantity, 0)
#         batch_currency = str(prop.currency or settings.product_currency.upper()).upper()
#         batch_total = (batch_price * Decimal(batch_quantity)).quantize(Decimal("0.01"))
#         product_value_by_currency[batch_currency] += batch_total
#         serialized_props.append({
#             "id": str(prop.id),
#             "price": format(batch_price, ".2f"),
#             "quantity": batch_quantity,
#             "allocated_quantity": allocated_quantity,
#             "unassigned_quantity": unassigned_quantity,
#             "batch_total_value": format(batch_total, ".2f"),
#             "currency": batch_currency,
#             "color_name": prop.color_name,
#             "color_hex": prop.color_hex,
#             "created_at": prop.created_at.isoformat() if prop.created_at else None,
#             "updated_at": prop.updated_at.isoformat() if prop.updated_at else None,
#             "merchant_stocks": allocations,
#         })
#
#     latest_prop = props[-1] if props else None
#     currency = latest_prop.currency if latest_prop else settings.product_currency.upper()
#     inventory_value_by_currency = [
#         {"currency": value_currency, "amount": format(amount.quantize(Decimal("0.01")), ".2f")}
#         for value_currency, amount in sorted(product_value_by_currency.items())
#     ]
#     # A scalar total is safe only when all batches use the same currency.
#     # Mixed-currency inventory is exposed as grouped totals and never summed together.
#     inventory_value = inventory_value_by_currency[0]["amount"] if len(inventory_value_by_currency) == 1 else None
#     inventory_value_currency = inventory_value_by_currency[0]["currency"] if len(inventory_value_by_currency) == 1 else None
#     result = {
#         "id": str(product.id), "product_id": str(product.id),
#         "sku": product.sku, "name": product.name, "brand": product.brand,
#         # Legacy summary fields retained for older clients; authoritative price,
#         # color and quantity live on ProductProp rows.
#         "color_name": latest_prop.color_name if latest_prop else product.color_name,
#         "color_hex": latest_prop.color_hex if latest_prop else product.color_hex,
#         "description": product.description,
#         "description_ar": description_ar, "description_en": description_en,
#         "price": format((latest_prop.price if latest_prop else product.price) or Decimal("0.00"), ".2f"),
#         "currency": currency,
#         "quantity": int(product.quantity or 0),
#         "status": product.status,
#         "stock_status": "in_stock" if int(product.quantity or 0) > 0 else "sold_out",
#         "created_at": product.created_at.isoformat() if product.created_at else None,
#         "updated_at": product.updated_at.isoformat() if product.updated_at else None,
#         "barcode": primary.value if primary else None,
#         "barcode_format": primary.symbology if primary else None,
#         "barcode_image": f"/api/v1/products/{product.id}/barcode.svg" if primary else None,
#         "images": serialized_images, "original_image": original_image,
#         "product_props": serialized_props,
#         "inventory_value": inventory_value,
#         "inventory_value_currency": inventory_value_currency,
#         "inventory_value_by_currency": inventory_value_by_currency,
#     }
#     if original_image:
#         result["image"] = original_image["url"]
#     if confidence is not None:
#         result["confidence"] = confidence
#         result["similarity_score"] = confidence
#         result["score_percent"] = round(float(confidence) * 100.0, 2)
#     return result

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
        raise ValueError("Product price is required; zero must be entered explicitly when intended.")
    try:
        result = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Product price must be a valid non-negative number.") from exc
    if not result.is_finite() or result < 0 or result > Decimal("9999999999.99"):
        raise ValueError("Product price must fit NUMERIC(12,2) and cannot be negative.")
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
        raise ValueError("Product quantity is required; zero must be entered explicitly when intended.")
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 2_147_483_647:
        raise ValueError("Product quantity must be a non-negative integer.")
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
    selector_match = False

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
        selector_match = True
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
    if not all(split_bilingual_description(description)):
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
    product = Product(
        name=name[:255] or "New product",
        description=description,
        merchant_id=None, # add parsers for the merchant
        color_name=color_name.strip()[:80],
        color_hex=color_hex.strip().upper(),
        price=price_value,
        quantity=0,
        status="draft",
    )
    db.add(product)
    await db.flush()
    from app.services.inventory import create_product_prop_batch
    await create_product_prop_batch(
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

    for variant in generated:
        source_path = Path(variant["path"])
        destination = copy_into_product_media(
            source_path, str(product.id), f"{variant['variant']}.png"
        )
        image_records.append(ProductImage(
            product_id=product.id,
            image_path=str(destination),
            image_type="generated",
            variant=variant["variant"],
        ))

    db.add_all(image_records)
    await db.flush()
    if commit:
        await db.commit()
    product_result = await get_product(db, str(product.id))
    if product_result is None:
        raise RuntimeError("Created product could not be reloaded")
    if commit:
        await index_product_images(product_result)
    return product_result


async def index_product_images(product: Product) -> None:
    """Best-effort vector indexing after the owning transaction commits."""
    import asyncio
    from app.services.vector_search import index_image
    for record in product.images:
        try:
            await asyncio.to_thread(
                index_image,
                image_id=str(record.id),
                product_id=str(product.id),
                image_path=record.image_path,
                image_type=record.image_type,
            )
        except Exception:
            # The relational product remains valid if Qdrant is temporarily down.
            continue
