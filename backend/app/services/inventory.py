"""Batch-aware, merchant-scoped inventory operations.

A barcode identifies one Product. Every distinct price/color/currency batch
is represented by ProductProp. ProductProp.quantity stores the batch's total
units, whether unassigned or allocated. Merchant balances and stock movements
reference a ProductProp only after an explicit stock allocation. A Product's total
quantity is derived (SUM of its variants, see product_aggregates); it is never stored.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.field_errors import FieldValueError
from app.db.repo import get_product_merchant_stock_forupdate
from app.models.entities import (
    Merchant, Product, ProductProp, ProductMerchantStock, ProductPropsMerchantsSku, StockMovement,
)
from app.services.color_matching import color_matches
from app.services.product_aggregates import (
    add_merchant_skus, check_quantity_range, product_total_quantity, validate_merchant_skus,
)
from app.services.product_command_rules import resolve_color_hex


def _text(value: str | None) -> str | None:
    """A description as stored: trimmed, and None when empty."""
    return (str(value).strip() or None) if value else None


def _user_uuid(value) -> UUID | None:
    """The acting user as a UUID; an unknown actor is simply not recorded (like the other inventory operations)."""
    try:
        return UUID(str(value)) if value else None
    except (TypeError, ValueError):
        return None


def _normalize_identifier(value: str) -> str:
    return " ".join((value or "").strip().casefold().split())


def serialize_inventory_value_totals(rows) -> list[dict[str, str]]:
    """Serialize aggregated on-hand values without mixing currencies.

    Each input row is (currency, SUM(price * remaining_quantity)). Decimal is
    retained through the calculation and output is always two fractional digits.
    """
    totals: dict[str, Decimal] = {}
    for currency, amount in rows:
        code = str(currency or "EGP").strip().upper()
        if not code:
            code = "EGP"
        value = Decimal(str(amount or 0))
        if not value.is_finite():
            raise ValueError(f"Invalid inventory value for currency {code}.")
        totals[code] = totals.get(code, Decimal("0.00")) + value
    return [
        {"currency": currency, "amount": format(amount.quantize(Decimal("0.01")), ".2f")}
        for currency, amount in sorted(totals.items())
    ]


def validate_price(value) -> Decimal:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Batch price must be a valid money amount.") from exc
    if not amount.is_finite() or amount < 0 or amount > Decimal("9999999999.99"):
        raise ValueError("Batch price must fit NUMERIC(12,2) and cannot be negative.")
    return amount


def validate_color(color_name: str, color_hex: str) -> tuple[str, str]:
    name = (color_name or "").strip()
    code = (color_hex or "").strip().upper()
    if not name or len(name) > 80:
        raise ValueError("Every ProductProp requires a color name (1-80 characters).")
    if not re.fullmatch(r"#[0-9A-F]{6}", code):
        raise ValueError("Every ProductProp requires a valid color hex value in #RRGGBB format.")
    return name, code


def validate_currency(currency: str) -> str:
    code = (currency or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError("Currency must be a three-letter ISO-style currency code, such as EGP.")
    return code


async def resolve_active_merchant(db: AsyncSession, identifier: str | UUID) -> Merchant | None:
    raw = str(identifier).strip()
    try:
        merchant_uuid = UUID(raw)
    except (ValueError, TypeError, AttributeError):
        merchant_uuid = None
    stmt = select(Merchant).where(Merchant.is_active.is_(True))
    if merchant_uuid:
        stmt = stmt.where(Merchant.id == merchant_uuid)
    else:
        normalized = _normalize_identifier(raw)
        if not normalized:
            return None
        stmt = stmt.where(
            (func.lower(Merchant.slug) == normalized.replace(" ", "-"))
            | (func.lower(Merchant.name) == normalized)
        )
    return await db.scalar(stmt)


async def get_product_prop(db: AsyncSession, product_id: UUID, prop_id: UUID, *, for_update: bool = False) -> ProductProp | None:
    statement = select(ProductProp).where(
        ProductProp.id == prop_id,
        ProductProp.product_id == product_id,
    )
    if for_update:
        statement = statement.with_for_update()
    return await db.scalar(statement)


async def oldest_product_prop(
    db: AsyncSession,
    product_id: UUID,
    *,
    merchant_id: UUID | None = None,
    available_only: bool = False,
    for_update: bool = False,
) -> ProductProp | None:
    """Return FIFO batch. When merchant is given, choose its oldest available batch."""
    statement = select(ProductProp).where(ProductProp.product_id == product_id)
    if merchant_id is not None:
        statement = statement.join(
            ProductMerchantStock,
            ProductMerchantStock.product_prop_id == ProductProp.id,
        ).where(ProductMerchantStock.merchant_id == merchant_id)
        if available_only:
            statement = statement.where(ProductMerchantStock.quantity > 0)
    statement = statement.order_by(ProductProp.created_at.asc(), ProductProp.id.asc()).limit(1)
    if for_update:
        statement = statement.with_for_update()
    return await db.scalar(statement)


async def find_matching_product_prop(
    db: AsyncSession,
    product_id: UUID,
    *,
    price=None,
    color_name: str | None = None,
    color_hex: str | None = None,
    currency: str | None = None,
    for_update: bool = False,
) -> ProductProp | None:
    """Find the oldest batch matching the attributes explicitly supplied by a stock command.

    At least one selector must be provided. If several receipts share identical
    attributes, FIFO chooses the oldest matching ProductProp.
    """
    if all(value is None for value in (price, color_name, color_hex, currency)):
        raise ValueError("Provide a price, color, currency or ProductProp ID to select a batch.")

    statement = select(ProductProp).where(ProductProp.product_id == product_id)
    if price is not None:
        statement = statement.where(ProductProp.price == validate_price(price))
    if color_hex is not None:
        code = str(color_hex).strip().upper()
        if not re.fullmatch(r"#[0-9A-F]{6}", code):
            raise ValueError("Color selector must be a valid #RRGGBB value.")
        statement = statement.where(func.upper(ProductProp.color_hex) == code)
    if color_name is not None:
        name = " ".join(str(color_name).strip().casefold().split())
        # extract_color_and_merchant uses the HEX token itself as a fallback
        # name when a user specifies only #RRGGBB. In that case HEX is the
        # complete selector; otherwise require both supplied name and HEX.
        if name.startswith("#") and color_hex is not None:
            name = ""
        if name:
            statement = statement.where(func.lower(func.trim(ProductProp.color_name)) == name)
        elif color_hex is None:
            raise ValueError("Color selector cannot be empty.")
    if currency is not None:
        statement = statement.where(ProductProp.currency == validate_currency(currency))

    statement = statement.order_by(ProductProp.created_at.asc(), ProductProp.id.asc()).limit(1)
    if for_update:
        statement = statement.with_for_update()
    return await db.scalar(statement)


async def _apply_single_batch_delta(
    db: AsyncSession,
    product: Product,
    prop: ProductProp,
    merchant: Merchant,
    quantity_delta: int,
    actor_user_id: str | UUID | None,
    note: str | None,
    movement_type: str,
    price: Decimal | None = None,
) -> dict:
    """creates productstockmerchant and stockmovement"""

    balance: ProductMerchantStock = await get_product_merchant_stock_forupdate(db, prop, merchant)
    before = int(balance.quantity) if balance else 0
    after = before + quantity_delta
    if after < 0:
        raise ValueError(
            f"Cannot remove {-quantity_delta} unit(s) from batch {prop.id} at {merchant.name}; only {before} are allocated there."
        )
    prop_after = int(prop.quantity or 0) + quantity_delta
    product_after = await product_total_quantity(db, product.id) + quantity_delta
    if prop_after < 0 or product_after < 0 or product_after > 2_147_483_647:
        raise ValueError("The resulting batch or product quantity is outside the supported range.")

    merchant_price = price or prop.price
    if balance is None:
        if quantity_delta < 0: raise ValueError(f"No inventory for this batch is allocated to {merchant.name}.")
        balance = ProductMerchantStock(
            product_id=product.id,
            product_prop_id=prop.id,
            merchant_id=merchant.id,
            quantity=after,
            sale_price=merchant_price
        )
        db.add(balance)
    else:
        balance.quantity = after
        balance.sale_price = merchant_price

    prop.quantity = prop_after
    if quantity_delta < 0:  # sold / removed units leave the oldest stock rows first
        from app.services.receipts import take_oldest
        await take_oldest(db, prop.id, -quantity_delta)

    actor_uuid = UUID(str(actor_user_id)) if actor_user_id else None
    movement = StockMovement(
        product_id=product.id,
        product_prop_id=prop.id,
        merchant_id=merchant.id,
        quantity_delta=quantity_delta,
        quantity_before=before,
        quantity_after=after,
        movement_type=movement_type,
        note=(note or "").strip()[:1000] or None,
        actor_user_id=actor_uuid,
    )
    db.add(movement)
    await db.flush()
    return {
        "product_id": str(product.id),
        "product_prop_id": str(prop.id),
        "merchant_id": str(merchant.id),
        "merchant_name": merchant.name,
        "price": format(merchant_price, ".2f"),
        "color_name": prop.color_name,
        "color_hex": prop.color_hex,
        "currency": prop.currency,
        "quantity_before": before,
        "quantity_after": after,
        "quantity_delta": quantity_delta,
        "batch_quantity": prop_after,
        "product_quantity": product_after,
        "movement_id": str(movement.id),
    }


_UNSET = object()


def optional_text(value) -> str | None:
    """An optional short text (style, size, label, FN SKU): spaces tidied, empty means none."""
    if value is None:
        return None
    return " ".join(str(value).split()) or None


def _set_of(value) -> int | None:
    """A variant's "Set of": empty, or a positive whole number."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 1_000_000:
        raise FieldValueError("\"Set of\" must be a positive whole number.", field="set_of", reason="set_of_invalid")
    return value


async def create_product_prop_batch(
    db: AsyncSession,
    product: Product,
    *,
    price,
    quantity: int,
    color_name: str,
    color_hex: str,
    currency: str = "EGP",
    merchant_identifier: str | UUID | None = None,
    actor_user_id: str | UUID | None = None,
    note: str | None = None,
    movement_type: str = "batch_received",
    description_ar: str | None = None,
    description_en: str | None = None,
    merchant_skus: list[tuple[UUID | str, str]] | None = None,
    photo_path: str | None = None,
    set_of: int | None = None,
    shape: str | None = None,
    material: str | None = None,
    style: str | None = None,
    size: str | None = None,
    fn_sku: str | None = None,
    label: str | None = None,
) -> ProductProp:
    """Create a batch (variant) without a merchant by default.

    Product/product-batch creation leaves its quantity unassigned. Only an
    explicit stock-receipt caller passes merchant_identifier to allocate the
    new batch directly to the receiving merchant. ``merchant_skus`` are the
    (merchant_id, sku) codes each merchant uses for this variant.
    """
    amount = validate_price(price)
    quantity = int(quantity)
    if quantity < 0 or quantity > 2_147_483_647:
        raise ValueError("Batch quantity must be a non-negative whole number.")
    name, color = validate_color(color_name, color_hex)
    currency_code = validate_currency(currency)
    sku_entries = await validate_merchant_skus(db, merchant_skus or [])
    # Product/batch creation is not a merchant stocking operation. Without a
    # merchant, the entered quantity remains unallocated and can be assigned
    # later from the dedicated stock workflow. When a merchant is supplied,
    # this helper is being used by an explicit stock receipt and allocates it.
    prop = ProductProp(
        product_id=product.id,
        price=amount,
        quantity=0,
        color_name=name,
        color_hex=color,
        currency=currency_code,
        description_ar=_text(description_ar),
        description_en=_text(description_en),
        photo_path=photo_path,
        set_of=_set_of(set_of),
        shape=optional_text(shape), material=optional_text(material),
        style=optional_text(style),
        size=optional_text(size),
        label=optional_text(label),
        fn_sku=optional_text(fn_sku),
        created_by_user_id=_user_uuid(actor_user_id),
    )
    db.add(prop)
    await db.flush()
    add_merchant_skus(db, prop, sku_entries)
    from app.services.barcodes import assign_variant_barcode
    await assign_variant_barcode(db, prop)  # every new variant gets its own barcode
    await db.flush()
    if quantity > 0 and merchant_identifier:
        # Explicit stock receipt: the newly created batch is allocated directly
        # to the receiving merchant and increases the catalog aggregate.
        await apply_merchant_stock_delta(
            db, product,
            merchant_identifier=merchant_identifier,
            quantity_delta=quantity,
            product_prop_id=prop.id,
            actor_user_id=actor_user_id,
            note=note or "Opening quantity received at merchant.",
            movement_type=movement_type,
            price=price
        )
    elif quantity > 0:
        # Catalog creation/batch metadata entry: keep the quantity on the batch
        # but do not assign it to a merchant until the user performs stocking.
        check_quantity_range(await product_total_quantity(db, product.id) + quantity)
        prop.quantity = quantity
    if quantity > 0:  # the opening stock is the variant's first stock-in (Received from merchants)
        from app.services.receipts import INITIAL, record_receipt
        first_merchant, first_sku = sku_entries[0] if sku_entries else (None, None)
        await record_receipt(db, product, prop, receipt_type=INITIAL, quantity=quantity, before=0, merchant=first_merchant,
                             sku=first_sku, actor_user_id=actor_user_id, find_merchant=False)  # `note` is a system note
    await db.flush()
    return prop


async def allocate_unassigned_stock(
    db: AsyncSession,
    product: Product,
    *,
    merchant_identifier: str | UUID,
    quantity: int,
    actor_user_id: str | UUID | None,
    product_prop_id: str | UUID | None = None,
    note: str | None = None,
) -> dict:
    """Allocate already-recorded, unassigned batch quantity to a merchant.

    This operation changes merchant balances only. ProductProp.quantity (and so
    the product total) remains unchanged because the units were recorded when
    the product/batch was created. FIFO applies across oldest batches unless
    a specific ProductProp is selected.
    """
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0:
        raise ValueError("Stock allocation quantity must be a positive whole number.")
    merchant = await resolve_active_merchant(db, merchant_identifier)
    if merchant is None:
        raise ValueError("Select an active merchant/dealer before stocking the product.")

    if product_prop_id is not None:
        try:
            selected_id = UUID(str(product_prop_id))
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid ProductProp batch identifier.") from exc
        selected = await get_product_prop(db, product.id, selected_id, for_update=True)
        if selected is None:
            raise ValueError("The selected ProductProp batch does not belong to this product.")
        props = [selected]
    else:
        props = (await db.scalars(
            select(ProductProp).where(ProductProp.product_id == product.id)
            .order_by(ProductProp.created_at.asc(), ProductProp.id.asc())
            .with_for_update()
        )).all()

    # Build the allocation plan first so an insufficient unassigned balance
    # fails before any rows are mutated. Parent product locking in the API/chat
    # paths serializes allocations for the same product.
    remaining = quantity
    plan: list[tuple[ProductProp, int]] = []
    for prop in props:
        allocated = await db.scalar(
            select(func.coalesce(func.sum(ProductMerchantStock.quantity), 0))
            .where(ProductMerchantStock.product_prop_id == prop.id)
        )
        unassigned = max(int(prop.quantity or 0) - int(allocated or 0), 0)
        take = min(unassigned, remaining)
        if take > 0:
            plan.append((prop, take))
            remaining -= take
        if remaining == 0:
            break
    if remaining > 0:
        available = quantity - remaining
        raise ValueError(
            f"Only {available} unassigned unit(s) are available for this product/batch; "
            f"{quantity} were requested. Create a new batch when receiving new stock."
        )

    product_quantity = await product_total_quantity(db, product.id)
    items: list[dict] = []
    for prop, take in plan:
        balance = await db.scalar(
            select(ProductMerchantStock)
            .where(
                ProductMerchantStock.product_prop_id == prop.id,
                ProductMerchantStock.merchant_id == merchant.id,
            )
            .with_for_update()
        )
        before = int(balance.quantity) if balance else 0
        after = before + take
        if balance is None:
            balance = ProductMerchantStock(
                product_id=product.id, product_prop_id=prop.id,
                merchant_id=merchant.id, quantity=after, sale_price=prop.price
            )
            db.add(balance)
        else:
            balance.quantity = after
            balance.sale_price = prop.price
        try:
            actor_uuid = UUID(str(actor_user_id)) if actor_user_id else None
        except (ValueError, TypeError):
            actor_uuid = None
        movement = StockMovement(
            product_id=product.id, product_prop_id=prop.id, merchant_id=merchant.id,
            quantity_delta=take, quantity_before=before, quantity_after=after,
            movement_type="stock_allocation",
            note=(note or "Allocated previously unassigned product quantity to merchant.").strip()[:1000],
            actor_user_id=actor_uuid,
        )
        db.add(movement)
        items.append({
            "product_id": str(product.id), "product_prop_id": str(prop.id),
            "merchant_id": str(merchant.id), "merchant_name": merchant.name,
            "price": format(prop.price, ".2f"), "color_name": prop.color_name,
            "color_hex": prop.color_hex, "currency": prop.currency,
            "quantity_before": before, "quantity_after": after,
            "quantity_delta": take, "batch_quantity": int(prop.quantity or 0),
            "product_quantity": product_quantity,
            "unassigned_quantity_after": int(prop.quantity or 0) - (int(allocated or 0) + take),
            "movement_id": str(movement.id),
        })

    await db.flush()
    return {
        "product_id": str(product.id), "merchant_id": str(merchant.id),
        "merchant_name": merchant.name, "quantity_delta": quantity,
        "product_quantity": product_quantity,
        "fifo_applied": product_prop_id is None, "items": items,
        **(items[0] if len(items) == 1 else {}),
    }


async def sell_unassigned_stock_to_merchant(
    db: AsyncSession,
    product: Product,
    *,
    merchant_identifier: str | UUID,
    quantity: int | None = None,
    color_name: str | None = None,
    color_hex: str | None = None,
    price=None,
    currency: str | None = None,
    actor_user_id: str | UUID | None = None,
    note: str | None = None,
) -> dict:
    """Move unassigned product batches to a merchant using deterministic FIFO.

    Semantics:
    - No quantity/no colour: move the oldest batch with unassigned stock in full.
    - No quantity/colour: move all unassigned batches matching that colour.
    - Quantity supplied: move exactly that amount FIFO, optionally colour-filtered.
    - Price supplied: update the price on each affected batch; omitted currency
      defaults to EGP. Without a new price, existing batch prices/currencies stay.

    Product and ProductProp quantities remain the catalog aggregate; only the
    merchant balance and append-only stock ledger record the allocation.
    The caller owns the transaction and must commit only after success.
    """
    locked_product = await db.scalar(
        select(Product).where(Product.id == product.id).with_for_update()
    )
    if locked_product is None:
        raise ValueError("Product was not found; no stock was moved.")

    merchant = await resolve_active_merchant(db, merchant_identifier)
    if merchant is None:
        raise ValueError("The requested merchant is not present or is inactive. No stock was moved.")

    if quantity is not None and (
        not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0
    ):
        raise ValueError("Sell quantity must be a positive whole number.")

    requested_price = validate_price(price) if price is not None else None
    requested_currency = validate_currency(currency or "EGP") if requested_price is not None else None
    wanted_color = " ".join((color_name or "").strip().casefold().split()) or None
    wanted_hex = (color_hex or "").strip().upper() or None
    if wanted_hex and not re.fullmatch(r"#[0-9A-F]{6}", wanted_hex):
        raise ValueError("The requested colour code is invalid. No stock was moved.")
    if wanted_hex and wanted_color:
        canonical_hex = resolve_color_hex(wanted_color)
        if canonical_hex and canonical_hex != wanted_hex:
            raise ValueError(
                "The requested colour name and HEX code conflict. Clarify the intended colour; no stock was moved."
            )

    props = (await db.scalars(
        select(ProductProp).where(ProductProp.product_id == locked_product.id)
        .order_by(ProductProp.created_at.asc(), ProductProp.id.asc())
        .with_for_update()
    )).all()
    if not props:
        raise ValueError("This product has no inventory batches. No stock was moved.")

    inventory: list[tuple[ProductProp, int]] = []
    available_colors: dict[str, str] = {}
    for prop in props:
        allocated = await db.scalar(
            select(func.coalesce(func.sum(ProductMerchantStock.quantity), 0))
            .where(ProductMerchantStock.product_prop_id == prop.id)
        )
        unassigned = max(int(prop.quantity or 0) - int(allocated or 0), 0)
        if unassigned > 0:
            inventory.append((prop, unassigned))
            label = (prop.color_name or "Unknown").strip()
            key = (prop.color_hex or label).strip().upper()
            available_colors.setdefault(key, label)

    def matches_color(prop: ProductProp) -> bool:
        # An explicitly requested colour name takes priority, so an incorrectly extracted HEX value
        # cannot reject a batch whose name matches. Same rules as chat sales (Arabic, whole words).
        if wanted_color:
            return color_matches(prop, wanted_color, None)
        if wanted_hex:
            return (prop.color_hex or "").strip().upper() == wanted_hex
        return True

    matching = [(prop, free) for prop, free in inventory if matches_color(prop)]
    color_label = color_name or color_hex
    if color_label and not matching:
        choices = ", ".join(sorted(available_colors.values(), key=str.casefold)) or "none"
        raise ValueError(
            f"No unassigned stock is available in colour '{color_label}'. "
            f"Available colours: {choices}. No stock was moved."
        )

    if quantity is None:
        # An unqualified sell targets only the oldest available batch, not every
        # batch. A colour-qualified sell consumes every available matching batch.
        selected = matching if color_label else matching[:1]
        plan = [(prop, free) for prop, free in selected if free > 0]
        total_to_move = sum(take for _prop, take in plan)
    else:
        available = sum(free for _prop, free in matching)
        if available < quantity:
            scope = f" in colour '{color_label}'" if color_label else ""
            raise ValueError(
                f"Only {available} unassigned unit(s) are available{scope}; "
                f"you requested {quantity}. No stock was moved."
            )
        remaining = quantity
        plan: list[tuple[ProductProp, int]] = []
        for prop, free in matching:
            take = min(free, remaining)
            if take:
                plan.append((prop, take))
                remaining -= take
            if remaining == 0:
                break
        total_to_move = quantity

    if not plan or total_to_move <= 0:
        raise ValueError("No unassigned stock is available to move to this merchant.")

    unassigned_by_prop = {prop.id: free for prop, free in inventory}
    items: list[dict] = []
    for prop, take in plan:
        if requested_price is not None:
            prop.price = requested_price
            prop.currency = requested_currency

        balance = await db.scalar(
            select(ProductMerchantStock).where(
                ProductMerchantStock.product_prop_id == prop.id,
                ProductMerchantStock.merchant_id == merchant.id,
            ).with_for_update()
        )
        before = int(balance.quantity) if balance else 0
        after = before + take
        if balance is None:
            balance = ProductMerchantStock(
                product_id=locked_product.id, product_prop_id=prop.id,
                merchant_id=merchant.id, quantity=after,
            )
            db.add(balance)
        else:
            balance.quantity = after

        try:
            actor_uuid = UUID(str(actor_user_id)) if actor_user_id else None
        except (ValueError, TypeError):
            actor_uuid = None
        movement = StockMovement(
            product_id=locked_product.id, product_prop_id=prop.id,
            merchant_id=merchant.id, quantity_delta=take,
            quantity_before=before, quantity_after=after,
            movement_type="marketplace_sale",
            note=(note or "Allocated unassigned batch stock to merchant through sell command.").strip()[:1000],
            actor_user_id=actor_uuid,
        )
        db.add(movement)
        items.append({
            "product_id": str(locked_product.id),
            "product_prop_id": str(prop.id),
            "merchant_id": str(merchant.id), "merchant_name": merchant.name,
            "quantity_delta": take, "merchant_quantity_before": before,
            "merchant_quantity_after": after,
            "batch_quantity": int(prop.quantity or 0),
            "unassigned_quantity_after": unassigned_by_prop[prop.id] - take,
            "price": format(prop.price, ".2f"),
            "currency": prop.currency, "color_name": prop.color_name,
            "color_hex": prop.color_hex,
            "movement_id": str(movement.id),
        })

    await db.flush()
    return {
        "status": "sold", "action": "sell_to_merchant",
        "product_id": str(locked_product.id),
        "product_name": locked_product.name,
        "merchant_id": str(merchant.id), "merchant_name": merchant.name,
        "quantity_moved": total_to_move,
        "batch_selection": "color_all_fifo" if color_label and quantity is None else (
            "oldest_batch" if quantity is None else "fifo"
        ),
        "price_updated": requested_price is not None,
        "price": format(requested_price, ".2f") if requested_price is not None else None,
        "currency": requested_currency,
        "items": items,
    }


async def apply_merchant_stock_delta(
    db: AsyncSession,
    product: Product,
    *,
    merchant_identifier: str | UUID,
    quantity_delta: int,
    actor_user_id: str | UUID | None,
    product_prop_id: str | UUID | None = None,
    note: str | None = None,
    movement_type: str = "stock_adjustment",
    price: Decimal | None = None
) -> dict:
    """Apply stock to one batch or use FIFO when no ProductProp was specified.

    Positive receipt: increments the explicitly selected batch or oldest batch.
    Negative removal: consumes from the oldest available batch(es) at that merchant.
    A specified ProductProp is always honored and never silently replaced.
    """
    if not isinstance(quantity_delta, int) or isinstance(quantity_delta, bool) or quantity_delta == 0:
        raise ValueError("Stock movement must be a non-zero whole number.")
    merchant = await resolve_active_merchant(db, merchant_identifier)
    if merchant is None: raise ValueError("Select an active merchant/dealer before changing stock.")

    if product_prop_id is not None:
        try:
            parsed_prop_id = UUID(str(product_prop_id))
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid ProductProp batch identifier.") from exc
        prop = await get_product_prop(db, product.id, parsed_prop_id, for_update=True)
        if prop is None: raise ValueError("The selected ProductProp batch does not belong to this product.")
        items = [await _apply_single_batch_delta(
            db, product, prop, merchant, quantity_delta, actor_user_id, note, movement_type, price
        )]
    elif quantity_delta > 0:
        prop = await oldest_product_prop(db, product.id, for_update=True)
        if prop is None:
            raise ValueError("This product has no ProductProp batch. Create a price/quantity/color batch first.")
        items = [await _apply_single_batch_delta(
            db, product, prop, merchant, quantity_delta, actor_user_id, note, movement_type, price
        )]
    else:
        # FIFO outflow from the oldest batch with stock at the selected merchant.
        stock_rows = (await db.scalars(
            select(ProductMerchantStock)
            .where(
                ProductMerchantStock.product_id == product.id,
                ProductMerchantStock.merchant_id == merchant.id,
                ProductMerchantStock.quantity > 0,
            )
            .order_by(ProductMerchantStock.product_prop_id.asc())
            .with_for_update()
        )).all()
        balances = {row.product_prop_id: int(row.quantity) for row in stock_rows}
        props = (await db.scalars(
            select(ProductProp)
            .where(ProductProp.id.in_(list(balances.keys())))
            .order_by(ProductProp.created_at.asc(), ProductProp.id.asc())
            .with_for_update()
        )).all() if balances else []
        remaining = -quantity_delta
        total_available = sum(balances.values())
        if total_available < remaining:
            raise ValueError(
                f"Cannot remove {remaining} unit(s) from {merchant.name}; only {total_available} are available across its batches."
            )
        items = []
        for prop in props:
            if remaining <= 0:
                break
            available = balances.get(prop.id, 0)
            take = min(available, remaining)
            if take:
                items.append(await _apply_single_batch_delta(
                    db, product, prop, merchant, -take, actor_user_id, note,
                    movement_type if len(props) == 1 else "fifo_" + movement_type,
                ))
                remaining -= take
    await db.flush()
    return {
        "merchant_id": str(merchant.id),
        "merchant_name": merchant.name,
        "quantity_delta": quantity_delta,
        "product_quantity": await product_total_quantity(db, product.id),
        "fifo_applied": product_prop_id is None and quantity_delta < 0,
        "items": items,
        **(items[0] if len(items) == 1 else {}),
    }


async def set_merchant_stock_balance(
    db: AsyncSession,
    product: Product,
    *,
    merchant_identifier: str | UUID,
    quantity: int,
    actor_user_id: str | UUID | None,
    product_prop_id: str | UUID | None = None,
    note: str | None = None,
    price: Decimal | None = None
) -> dict:
    if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
        raise ValueError("Merchant stock quantity must be a non-negative whole number.")
    merchant = await resolve_active_merchant(db, merchant_identifier)
    if merchant is None:
        raise ValueError("Select an active merchant/dealer before changing stock.")
    if product_prop_id is not None:
        prop = await get_product_prop(db, product.id, UUID(str(product_prop_id)), for_update=True)
    else:
        prop = await oldest_product_prop(db, product.id, for_update=True)
    if prop is None:
        raise ValueError("This product has no batch to assign stock to. Create a ProductProp first.")
    existing = await db.scalar(select(ProductMerchantStock).where(
        ProductMerchantStock.product_prop_id == prop.id,
        ProductMerchantStock.merchant_id == merchant.id,
    ).with_for_update())
    current = int(existing.quantity) if existing else 0
    delta = quantity - current
    if delta == 0:
        return {
            "product_id": str(product.id), "product_prop_id": str(prop.id),
            "merchant_id": str(merchant.id), "merchant_name": merchant.name,
            "quantity_before": current, "quantity_after": current,
            "quantity_delta": 0, "batch_quantity": int(prop.quantity or 0),
            "product_quantity": await product_total_quantity(db, product.id), "movement_id": None,
        }
    if delta > 0:
        return await allocate_unassigned_stock(
            db, product, merchant_identifier=merchant.id, quantity=delta,
            product_prop_id=prop.id, actor_user_id=actor_user_id, note=note,
        )
    return await apply_merchant_stock_delta(
        db, product, merchant_identifier=merchant.id, product_prop_id=prop.id,
        quantity_delta=delta, actor_user_id=actor_user_id,
        note=note, movement_type="balance_adjustment", price=price
    )


async def update_product_prop_fields(
    db: AsyncSession,
    product: Product,
    prop_id: UUID,
    *,
    price=None,
    color_name: str | None = None,
    color_hex: str | None = None,
    currency: str | None = None,
    quantity: int | None = None,
    description_ar: str | None = None,
    description_en: str | None = None,
    merchant_skus: list[tuple[UUID | str, str]] | None = None,
    actor_user_id: str | UUID | None = None,
    set_of=_UNSET,
    shape=_UNSET, material=_UNSET,
    style=_UNSET,
    size=_UNSET,
    fn_sku=_UNSET,
    label=_UNSET,
) -> ProductProp:
    """Edit one variant.  ``set_of``: a positive whole number, or None to clear it (left out: unchanged). ``merchant_skus`` (when given) replaces the variant's merchant SKU codes.

    A quantity change is logged as a signed ``adjustment`` stock receipt.
    """
    prop = await get_product_prop(db, product.id, prop_id, for_update=True)
    if prop is None:
        raise ValueError("ProductProp batch not found for this product.")
    quantity_before = int(prop.quantity or 0)
    if quantity is not None:
        # The product total follows the batch; units held by merchant balances cannot be removed here.
        allocated = int(await db.scalar(
            select(func.coalesce(func.sum(ProductMerchantStock.quantity), 0))
            .where(ProductMerchantStock.product_prop_id == prop.id)
        ) or 0)
        if quantity < allocated:
            raise FieldValueError(
                f"This batch has {allocated} unit(s) allocated to merchants; its quantity cannot go below that.", field="quantity", reason="quantity_below_allocated",
            )
        check_quantity_range(await product_total_quantity(db, product.id) + quantity - int(prop.quantity or 0))
        prop.quantity = quantity
    if merchant_skus is not None:
        entries = await validate_merchant_skus(db, merchant_skus, exclude_prop_id=prop.id)
        await db.execute(delete(ProductPropsMerchantsSku).where(ProductPropsMerchantsSku.prop_id == prop.id))
        add_merchant_skus(db, prop, entries)
    if description_ar is not None:
        prop.description_ar = _text(description_ar)
    if description_en is not None:
        prop.description_en = _text(description_en)
    if price is not None:
        prop.price = validate_price(price)
    if color_name is not None or color_hex is not None:
        prop.color_name, prop.color_hex = validate_color(
            color_name if color_name is not None else prop.color_name,
            color_hex if color_hex is not None else prop.color_hex,
        )
    if currency is not None:
        prop.currency = validate_currency(currency)
    if set_of is not _UNSET:
        prop.set_of = _set_of(set_of)
    for field, value in (("shape", shape), ("material", material), ("style", style), ("size", size), ("label", label), ("fn_sku", fn_sku)):
        if value is not _UNSET:
            setattr(prop, field, optional_text(value))
    prop.updated_at = datetime.now(timezone.utc)
    await db.flush()
    if quantity is not None and quantity != quantity_before:
        from app.services.receipts import ADJUSTMENT, record_receipt
        await record_receipt(db, product, prop, receipt_type=ADJUSTMENT, quantity=quantity - quantity_before,
                             before=quantity_before, actor_user_id=actor_user_id)
    return prop


async def list_product_inventory(db: AsyncSession, product_id: UUID) -> list[dict]:
    rows = (await db.execute(
        select(ProductMerchantStock, Merchant, ProductProp)
        .join(Merchant, Merchant.id == ProductMerchantStock.merchant_id)
        .join(ProductProp, ProductProp.id == ProductMerchantStock.product_prop_id)
        .where(ProductMerchantStock.product_id == product_id)
        .order_by(ProductProp.created_at.asc(), Merchant.name.asc())
    )).all()
    return [
        {
            "product_prop_id": str(prop.id),
            "price": format(prop.price, ".2f"),
            "sale_price": format(stock.sale_price, ".2f"),
            "currency": prop.currency,
            "color_name": prop.color_name,
            "color_hex": prop.color_hex,
            "batch_created_at": prop.created_at.isoformat() if prop.created_at else None,
            "merchant_id": str(merchant.id),
            "merchant_name": merchant.name,
            "merchant_slug": merchant.slug,
            "merchant_type": merchant.merchant_type,
            "merchant_active": merchant.is_active,
            "quantity": int(stock.quantity),
            "updated_at": stock.updated_at.isoformat() if stock.updated_at else None,
        }
        for stock, merchant, prop in rows
    ]


def merchant_dict(merchant: Merchant) -> dict:
    return {
        "id": str(merchant.id),
        "name": merchant.name,
        "slug": merchant.slug,
        "merchant_type": merchant.merchant_type,
        "is_active": merchant.is_active,
        "is_system": merchant.is_system,
        "contact_name": merchant.contact_name,
        "contact_email": merchant.contact_email,
        "contact_phone": merchant.contact_phone,
        "notes": merchant.notes,
        "created_at": merchant.created_at.isoformat() if merchant.created_at else None,
        "updated_at": merchant.updated_at.isoformat() if merchant.updated_at else None,
    }
