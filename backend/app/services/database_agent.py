"""Role-aware natural-language product database assistant.

LangChain's SQLDatabaseToolkit is used for safe database discovery and read
queries (list tables, inspect schema, check SQL, execute SELECT). Its built-in
query executor is replaced with a SELECT-only executor. Writes are exposed as
narrow ORM tools for product creation and updates only.

The agent intentionally has NO tool for DELETE, CREATE/DROP/ALTER TABLE,
CREATE DATABASE, database-user/role management, or arbitrary SQL writes.
"""

from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, select, text, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from langchain.agents import create_agent
from langchain.tools import tool
from langchain_community.agent_toolkits.sql.toolkit import SQLDatabaseToolkit
from langchain_community.utilities import SQLDatabase

from app.ai.factory import get_chat_model
from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.entities import PRODUCT_STATUSES, Product, ProductBarcode, ProductProp, ProductPropsMerchantsSku, initial_product_status
from app.services.product_identity import ensure_new_product_identity
from app.services.product_aggregates import product_by_sku_statement, product_total_quantity
from app.services.catalog import set_audit_actor
from app.services.inventory import (
    allocate_unassigned_stock, apply_merchant_stock_delta, set_merchant_stock_balance, create_product_prop_batch,
    update_product_prop_fields, get_product_prop, find_matching_product_prop, sell_unassigned_stock_to_merchant,
)
from app.services.product_descriptions import resolve_bilingual_description, split_bilingual_description
from app.services.barcodes import new_internal_barcode, write_code128_svg
from app.services.sql_policy import SAFE_SQL_TABLES, validate_read_query
from app.core.permissions import (
    PRODUCT_EDITOR_ROLES, PRIVILEGED_ROLES, database_agent_capabilities,
    database_write_tool_names, normalize_role,
)

logger = logging.getLogger(__name__)

# User roles are loaded from PostgreSQL by FastAPI and passed into this module.
ALLOWED_PRODUCT_STATUSES = set(PRODUCT_STATUSES)


def _sync_database_url() -> str:
    """Build the synchronous URI required by LangChain SQLDatabase."""
    configured_url = settings.sql_agent_database_url.strip()
    if settings.app_env.lower() == "production" and not configured_url:
        raise RuntimeError(
            "SQL_AGENT_DATABASE_URL must be configured in production with a dedicated "
            "PostgreSQL account that has SELECT-only grants on the catalog tables."
        )
    url = configured_url or settings.langgraph_database_url.strip()
    if not url:
        raise RuntimeError(
            "SQL_AGENT_DATABASE_URL or LANGGRAPH_DATABASE_URL is required"
        )
    url = url.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


@lru_cache(maxsize=1)
def _sync_engine():
    return create_engine(
        _sync_database_url(),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={
            "options": (
                f"-c statement_timeout={int(settings.sql_agent_statement_timeout_ms)}"
            )
        },
    )


def _allowed_tables() -> set[str]:
    configured = {
        item.strip().lower()
        for item in settings.sql_agent_allowed_tables.split(",")
        if item.strip()
    }
    allowed = configured & SAFE_SQL_TABLES
    if not allowed:
        raise RuntimeError(
            "SQL_AGENT_ALLOWED_TABLES must include at least one of: "
            + ", ".join(sorted(SAFE_SQL_TABLES))
        )
    return allowed


def _build_sql_database(role: str) -> SQLDatabase:
    # All roles see the same catalog allowlist. Roles change available write
    # tools, never which internal database tables can be inspected.
    role = normalize_role(role)
    return SQLDatabase(
        engine=_sync_engine(),
        include_tables=sorted(_allowed_tables()),
        sample_rows_in_table_info=2,
        view_support=False,
    )


def _rows_to_json(result, max_rows: int) -> str:
    if not result.returns_rows:
        return json.dumps({"rowcount": result.rowcount}, default=str)

    rows = result.fetchmany(max_rows + 1)
    truncated = len(rows) > max_rows
    rows = rows[:max_rows]
    return json.dumps(
        {
            "columns": list(result.keys()),
            "rows": [dict(row._mapping) for row in rows],
            "truncated": truncated,
            "max_rows": max_rows,
        },
        default=str,
        ensure_ascii=False,
    )


def _read_only_query_tool(allowed_tables: set[str]):
    @tool("sql_db_query")
    def sql_db_query(query: str) -> str:
        """Execute one SELECT-only query on products, product_props, product_barcodes, product_images, merchants and inventory ledgers. Never writes data."""
        validate_read_query(query, allowed_tables)
        engine = _sync_engine()
        with engine.connect() as base_connection:
            connection = base_connection.execution_options(postgresql_readonly=True)
            with connection.begin():
                # Belt-and-suspenders: PostgreSQL enforces a read-only transaction
                # even if a future change accidentally weakens the SQL parser.
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql(
                    "SET LOCAL statement_timeout = "
                    f"'{int(settings.sql_agent_statement_timeout_ms)}ms'"
                )
                result = connection.execute(text(query))
                return _rows_to_json(result, settings.sql_agent_max_rows)

    return sql_db_query


def _decimal_price(value: float | int | str) -> Decimal:
    try:
        price = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Price must be a valid non-negative number.") from exc
    if not price.is_finite() or price < 0:
        raise ValueError("Price must be a finite non-negative number.")
    if price > Decimal("9999999999.99"):
        raise ValueError("Price exceeds the supported NUMERIC(12,2) range.")
    return price


def _decimal_price_delta(value: float | int | str) -> Decimal:
    try:
        delta = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Price change must be a valid money amount.") from exc
    if not delta.is_finite() or delta == 0 or abs(delta) > Decimal("9999999999.99"):
        raise ValueError("Price change must be non-zero and fit NUMERIC(12,2).")
    return delta


def _create_product_tool(role: str, actor_user_id: str):
    @tool("create_product")
    async def create_product(
        name: str,
        price: str,
        quantity: int,
        sku: str | None = None,
        brand: str | None = None,
        description: str | None = None,
        description_ar: str | None = None,
        description_en: str | None = None,
        color_name: str | None = None,
        color_hex: str | None = None,
        currency: str | None = None,
        merchant_id: str | None = None,
    ) -> str:
        """Create a product and its first price/quantity/color batch. No merchant is selected during product creation; positive quantity stays unallocated until a separate Admin/Dev stock action. If a description is supplied, provide both Arabic and English."""
        if role not in PRODUCT_EDITOR_ROLES:
            raise PermissionError("Your role is read-only; you cannot create products.")
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 255:
            raise ValueError("Product name must contain 1-255 characters.")
        if quantity < 0 or quantity > 2_147_483_647:
            raise ValueError("Quantity must be between 0 and 2,147,483,647.")
        if not color_name or not color_name.strip():
            raise ValueError("Product color is required before creation.")
        import re
        if not color_hex or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color_hex.strip()):
            raise ValueError("Choose a product color with a valid #RRGGBB value.")
        if quantity > 0 and role not in PRIVILEGED_ROLES:
            raise PermissionError("Only Admin/Dev may set a positive initial quantity; merchant allocation is a separate stock action.")
        clean_sku = sku.strip() if sku else None
        if clean_sku and not merchant_id:
            raise ValueError("A SKU belongs to one merchant: give the merchant for this SKU, or omit the SKU.")
        clean_brand = brand.strip() if brand else None
        if clean_brand and len(clean_brand) > 160:
            raise ValueError("Brand must contain at most 160 characters.")
        clean_description = resolve_bilingual_description(
            description=description,
            description_ar=description_ar,
            description_en=description_en,
        )
        clean_ar, clean_en = split_bilingual_description(clean_description)
        currency_value = _normalize_catalog_currency(currency)
        if not re.fullmatch(r"[A-Z]{3}", currency_value):
            raise ValueError("Currency must be a three-letter code such as EGP, USD or EUR.")
        price_value = _decimal_price(price)
        barcode_path: Path | None = None

        async with AsyncSessionLocal() as session:
            # A product (name + brand) is added once; DuplicateProductError is a ValueError the agent reports.
            await ensure_new_product_identity(session, clean_name, clean_brand)
            await set_audit_actor(session, actor_user_id)
            # Price, quantity, colour and SKU belong to the first variant (ProductProp), created below.
            product = Product(
                name=clean_name, merchant_id=merchant_id, brand=clean_brand,
                description_ar=clean_ar, description_en=clean_en, status=initial_product_status(quantity),
            )
            session.add(product)
            try:
                await session.flush()
                product_prop = await create_product_prop_batch(
                    session, product, price=price_value, quantity=quantity,
                    color_name=color_name.strip(), color_hex=color_hex.strip().upper(),
                    currency=currency_value,
                    merchant_skus=[(merchant_id, clean_sku)] if clean_sku else None,
                    actor_user_id=actor_user_id,
                    note="Initial ProductProp batch created with unassigned quantity.",
                    movement_type="initial_batch",
                )
                barcode_value = new_internal_barcode()
                barcode_path = write_code128_svg(barcode_value, str(product.id))
                session.add(ProductBarcode(
                    product_id=product.id,
                    value=barcode_value,
                    symbology="CODE_128",
                    source="internal",
                    is_primary=True,
                    file_path=str(barcode_path),
                ))
                await session.commit()
                await session.refresh(product)
            except IntegrityError as exc:
                await session.rollback()
                if barcode_path:
                    barcode_path.unlink(missing_ok=True)
                raise ValueError(
                    "The SKU or generated barcode conflicts with an existing record. "
                    "Retry the product creation."
                ) from exc
            except Exception:
                await session.rollback()
                if barcode_path:
                    barcode_path.unlink(missing_ok=True)
                raise

            logger.info(
                "Database assistant created product_id=%s actor_id=%s role=%s",
                product.id,
                actor_user_id,
                role,
            )
            return json.dumps(
                {
                    "status": "created",
                    "product_id": str(product.id),
                    "sku": clean_sku,
                    "brand": product.brand,
                    "color_name": product_prop.color_name,
                    "color_hex": product_prop.color_hex,
                    "name": product.name,
                    "description_ar": product.description_ar,
                    "description_en": product.description_en,
                    "barcode": barcode_value,
                    "price": str(product_prop.price),
                    "currency": product_prop.currency,
                    "quantity": product_prop.quantity,
                    "product_prop_id": str(product_prop.id),
                    "product_props": [{
                        "id": str(product_prop.id), "price": str(product_prop.price),
                        "quantity": product_prop.quantity, "color_name": product_prop.color_name,
                        "color_hex": product_prop.color_hex, "currency": product_prop.currency,
                    }],
                    "status_value": product.status,
                },
                ensure_ascii=False,
            )

    return create_product


def _update_product_tool(role: str, actor_user_id: str):
    @tool("update_product")
    async def update_product(
        product_identifier: str,
        name: str | None = None,
        sku: str | None = None,
        brand: str | None = None,
        description: str | None = None,
        description_ar: str | None = None,
        description_en: str | None = None,
        color_name: str | None = None,
        color_hex: str | None = None,
        price: str | None = None,
        price_delta: str | None = None,
        quantity: int | None = None,
        quantity_delta: int | None = None,
        merchant_identifier: str | None = None,
        product_prop_id: str | None = None,
        create_new_batch: bool = False,
        status: str | None = None,
        currency: str | None = None,
        currency_explicit: bool = False,
    ) -> str:
        """Update a product by UUID or SKU. create_new_batch creates a batch without choosing a merchant; merchant_identifier is mandatory only for actual stock allocations. Admin/Dev/Moderator may edit product fields; only Admin/Dev may change inventory."""
        if role not in PRODUCT_EDITOR_ROLES:
            raise PermissionError("Your role is read-only; you cannot update products.")
        identifier = product_identifier.strip()
        if not identifier:
            raise ValueError("A product UUID or SKU is required.")
        if name is not None and (not name.strip() or len(name.strip()) > 255):
            raise ValueError("Product name must contain 1-255 characters.")
        if brand is not None and len(brand.strip()) > 160:
            raise ValueError("Brand must contain at most 160 characters.")
        if price is not None:
            price = _decimal_price(price)
        if price_delta is not None:
            price_delta = _decimal_price_delta(price_delta)
        if price is not None and price_delta is not None:
            raise ValueError("Provide an exact price OR price_delta, not both.")
        currency_value = _normalize_catalog_currency(currency)
        if (price is not None or price_delta is not None or currency is not None) and not __import__("re").fullmatch(r"[A-Z]{3}", currency_value):
            raise ValueError("Currency must be a three-letter code such as EGP, USD or EUR.")
        if create_new_batch:
            if price is None or quantity is None or not color_name or not color_name.strip():
                raise ValueError("A new ProductProp batch requires explicit price, quantity and color.")
            import re
            if not color_hex or not re.fullmatch(r"#[0-9A-Fa-f]{6}", color_hex.strip()):
                raise ValueError("A new ProductProp batch requires a valid color #RRGGBB.")
            if quantity > 0 and role not in PRIVILEGED_ROLES:
                raise PermissionError("Only Admin/Dev may receive positive stock.")
        if product_prop_id and create_new_batch:
            raise ValueError("Select an existing batch OR create a new batch, not both.")
        if quantity is not None and not 0 <= quantity <= 2_147_483_647:
            raise ValueError("Quantity must be between 0 and 2,147,483,647.")
        if (quantity is not None or quantity_delta is not None) and role not in PRIVILEGED_ROLES:
            raise PermissionError("Only Admin/Dev may receive or adjust merchant stock.")
        if (quantity is not None or quantity_delta is not None) and not create_new_batch and not merchant_identifier:
            raise ValueError("Select the merchant/dealer receiving the stock. Stock allocation cannot proceed without a merchant.")
        if quantity is not None and quantity_delta is not None:
            raise ValueError("Provide an exact quantity OR quantity_delta, not both.")
        if quantity_delta is not None and (
            not isinstance(quantity_delta, int) or isinstance(quantity_delta, bool) or quantity_delta == 0
        ):
            raise ValueError("quantity_delta must be a non-zero integer.")
        if status is not None and status not in ALLOWED_PRODUCT_STATUSES:
            raise ValueError(
                "Status must be one of: " + ", ".join(sorted(ALLOWED_PRODUCT_STATUSES))
            )
        clean_description = resolve_bilingual_description(
            description=description,
            description_ar=description_ar,
            description_en=description_en,
        ) if (description is not None or description_ar is not None or description_en is not None) else None

        async with AsyncSessionLocal() as session:
            try:
                parsed_uuid = UUID(identifier)
            except ValueError:
                parsed_uuid = None

            statement = select(Product).options(
                selectinload(Product.barcodes),
                selectinload(Product.images),
            ).with_for_update()
            if parsed_uuid:
                statement = statement.where(Product.id == parsed_uuid)
            else:
                statement = statement.where(Product.id.in_(product_by_sku_statement(identifier).with_only_columns(Product.id)))

            product = await session.scalar(statement)
            if product is None:
                return json.dumps({
                    "status": "not_found",
                    "product_identifier": identifier,
                })

            await set_audit_actor(session, actor_user_id)
            if sku is not None:
                raise ValueError(
                    "SKUs belong to a variant and a merchant; edit them from the dashboard's Add Inventory page."
                )
            if name is not None:
                product.name = name.strip()
            if brand is not None:
                product.brand = brand.strip() or None
            if description is not None or description_ar is not None or description_en is not None:
                product.description_ar, product.description_en = split_bilingual_description(clean_description)
            selected_prop = None
            if product_prop_id:
                try:
                    selected_prop = await get_product_prop(session, product.id, UUID(product_prop_id), for_update=True)
                except ValueError:
                    selected_prop = None
                if selected_prop is None:
                    raise ValueError("The selected ProductProp batch does not belong to this product.")

            if create_new_batch:
                new_price = _decimal_price(price)
                selected_prop = await create_product_prop_batch(
                    session, product, price=new_price, quantity=quantity,
                    color_name=color_name.strip(), color_hex=color_hex.strip().upper(),
                    currency=currency_value,
                    # A new ProductProp is created without a merchant. Its quantity
                    # remains unassigned until a separate stock allocation action.
                    actor_user_id=actor_user_id,
                    note="New ProductProp batch created through Database Assistant.",
                    movement_type="chat_new_batch",
                )
            else:
                stock_requested = quantity is not None or quantity_delta is not None
                has_batch_fields = any(value is not None for value in (price, price_delta, color_name, color_hex)) or currency_explicit
                currency_selector = currency if currency_explicit else None
                selectors_supplied = any(value is not None for value in (price, color_name, color_hex, currency_selector))
                selector_match = False

                if stock_requested and selected_prop is None and selectors_supplied:
                    if price_delta is not None:
                        raise ValueError("A relative price edit cannot select a stock batch. Supply a ProductProp ID or exact price/color attributes.")
                    selected_prop = await find_matching_product_prop(
                        session, product.id, price=price, color_name=color_name,
                        color_hex=color_hex, currency=currency_selector, for_update=True,
                    )
                    if selected_prop is None:
                        raise ValueError("No existing ProductProp matches the supplied price/color/currency. Say 'create a new batch' to add a receipt, or omit batch attributes to use FIFO.")
                    selector_match = True
                elif not stock_requested and has_batch_fields and selected_prop is None:
                    # Metadata-only edits without a batch identifier target the newest batch.
                    selected_prop = await session.scalar(
                        select(ProductProp).where(ProductProp.product_id == product.id)
                        .order_by(ProductProp.created_at.desc(), ProductProp.id.desc()).limit(1)
                        .with_for_update()
                    )

                # In a stock request, exact price/color/currency are selectors and
                # must not silently rewrite a ProductProp's defining attributes.
                if has_batch_fields and not selector_match:
                    if stock_requested and selected_prop is None and price_delta is not None:
                        raise ValueError("A relative price change requires an explicit ProductProp ID when combined with a stock change.")
                    if selected_prop is None and not stock_requested:
                        raise ValueError("This product has no ProductProp batch. Create a batch first.")
                    if selected_prop is not None and (not stock_requested or product_prop_id):
                        next_price = price if price is not None else (
                            _decimal_price(Decimal(str(selected_prop.price)) + price_delta)
                            if price_delta is not None else None
                        )
                        if next_price is not None or color_name is not None or color_hex is not None or currency is not None:
                            selected_prop = await update_product_prop_fields(
                                session, product, selected_prop.id,
                                price=next_price, color_name=color_name, color_hex=color_hex,
                                currency=currency_value if currency_explicit and currency is not None else None,
                            )

                if quantity is not None:
                    await set_merchant_stock_balance(
                        session, product, merchant_identifier=merchant_identifier, quantity=quantity,
                        product_prop_id=selected_prop.id if selected_prop else None,
                        price=Decimal(price) if price else None,
                        actor_user_id=actor_user_id, note="Merchant batch balance updated through Database Assistant.",
                    )
                elif quantity_delta is not None:
                    if quantity_delta > 0:
                        await allocate_unassigned_stock(
                            session, product, merchant_identifier=merchant_identifier, quantity=quantity_delta,
                            product_prop_id=selected_prop.id if selected_prop else None,
                            actor_user_id=actor_user_id, note="Allocated unassigned stock through Database Assistant.",
                        )
                    else:
                        await apply_merchant_stock_delta(
                            session, product, merchant_identifier=merchant_identifier, quantity_delta=quantity_delta,
                            product_prop_id=selected_prop.id if selected_prop else None,
                            actor_user_id=actor_user_id, note="Merchant stock changed through Database Assistant.",
                            movement_type="stock_adjustment",
                        )
            if status is not None:
                product.status = status

            try:
                await session.commit()
                await session.refresh(product)
            except IntegrityError as exc:
                await session.rollback()
                raise ValueError("Product update conflicts with existing catalog data.") from exc

            logger.info(
                "Database assistant updated product_id=%s actor_id=%s role=%s",
                product.id,
                actor_user_id,
                role,
            )
            return json.dumps(
                {
                    "status": "updated",
                    "product_id": str(product.id),
                    "sku": await session.scalar(
                        select(func.min(ProductPropsMerchantsSku.sku)).where(ProductPropsMerchantsSku.product_id == product.id)
                    ),
                    "name": product.name,
                    "brand": product.brand,
                    "description_ar": product.description_ar,
                    "description_en": product.description_en,
                    "price": str(selected_prop.price) if selected_prop is not None else None,
                    "price_delta": str(price_delta) if price_delta is not None else None,
                    "currency": selected_prop.currency if selected_prop is not None else currency_value,
                    "product_prop_id": str(selected_prop.id) if selected_prop is not None else None,
                    "color_name": selected_prop.color_name if selected_prop is not None else None,
                    "color_hex": selected_prop.color_hex if selected_prop is not None else None,
                    "quantity": await product_total_quantity(session, product.id),
                    "quantity_delta": quantity_delta,
                    "merchant_identifier": merchant_identifier if (quantity is not None or quantity_delta is not None) else None,
                    "status_value": product.status,
                },
                ensure_ascii=False,
            )

    return update_product



def _sell_product_stock_tool(role: str, actor_user_id: str):
    @tool("sell_to_merchant")
    async def sell_to_merchant(
        product_identifier: str,
        merchant_identifier: str,
        quantity: int | None = None,
        color_name: str | None = None,
        color_hex: str | None = None,
        price: str | None = None,
        currency: str | None = None,
    ) -> str:
        """Execute a real stock transfer/sale from unassigned product batches to an active merchant. Use only after identifying exactly one product by UUID, SKU, barcode or exact name. If quantity is omitted and no colour is supplied, transfer the oldest available batch in full. If quantity is omitted but a colour is supplied, transfer all unassigned batches of that colour. If quantity is supplied, transfer exactly that many units FIFO across oldest batches, restricted to the requested colour if present. If price is supplied, set the price on each affected batch; currency defaults to EGP unless explicitly supplied. This tool commits the stock balances and stock ledger; never claim pending or success until its result says status=sold. Admin/Dev only."""
        if role not in PRIVILEGED_ROLES:
            raise PermissionError("Only Admin/Dev may sell or allocate merchant stock.")
        identifier = (product_identifier or "").strip()
        merchant_name = (merchant_identifier or "").strip()
        if not identifier:
            raise ValueError("A product UUID, SKU, barcode or exact product name is required.")
        if not merchant_name:
            raise ValueError("A receiving merchant is required.")
        if quantity is not None and (not isinstance(quantity, int) or isinstance(quantity, bool) or quantity <= 0):
            raise ValueError("Sell quantity must be a positive whole number.")
        if price is not None:
            price = _decimal_price(price)
            currency = _normalize_catalog_currency(currency or "EGP")
        else:
            currency = None

        async with AsyncSessionLocal() as session:
            try:
                try:
                    product_uuid = UUID(identifier)
                except ValueError:
                    product_uuid = None

                product = None
                if product_uuid:
                    product = await session.scalar(select(Product).where(Product.id == product_uuid))
                else:
                    product = await session.scalar(product_by_sku_statement(identifier))
                    if product is None:
                        exact_name_matches = (await session.scalars(
                            select(Product).where(func.lower(Product.name) == identifier.casefold())
                            .order_by(Product.created_at.asc(), Product.id.asc()).limit(6)
                        )).all()
                        if len(exact_name_matches) > 1:
                            return json.dumps({
                                "status": "needs_clarification",
                                "message": "More than one product has this exact name. Ask the user to choose by SKU or barcode before moving stock.",
                                "matches": [
                                    {"name": item.name, "sku": item.sku, "product_id": str(item.id)}
                                    for item in exact_name_matches
                                ],
                            }, ensure_ascii=False)
                        product = exact_name_matches[0] if exact_name_matches else None
                    if product is None:
                        product = await session.scalar(
                            select(Product).join(ProductBarcode).where(ProductBarcode.value == identifier)
                        )
                    if product is None:
                        candidates = (await session.scalars(
                            select(Product).where(Product.name.ilike(f"%{identifier}%"))
                            .order_by(Product.name.asc()).limit(6)
                        )).all()
                        if len(candidates) > 1:
                            choices = [
                                {"name": item.name, "sku": item.sku, "product_id": str(item.id)}
                                for item in candidates
                            ]
                            return json.dumps({
                                "status": "needs_clarification",
                                "message": "More than one product matches. Ask the user to choose one before moving stock.",
                                "matches": choices,
                            }, ensure_ascii=False)
                        product = candidates[0] if candidates else None
                if product is None:
                    return json.dumps({
                        "status": "not_found",
                        "message": "Product was not found. No stock was moved.",
                    }, ensure_ascii=False)

                locked_product = await session.scalar(
                    select(Product).where(Product.id == product.id).with_for_update()
                )
                await set_audit_actor(session, actor_user_id)
                sale = await sell_unassigned_stock_to_merchant(
                    session, locked_product,
                    merchant_identifier=merchant_name,
                    quantity=quantity,
                    color_name=color_name,
                    color_hex=color_hex,
                    price=price,
                    currency=currency,
                    actor_user_id=actor_user_id,
                    note="Marketplace sale/stock allocation executed through database assistant.",
                )
                await session.commit()
                return json.dumps(sale, ensure_ascii=False, default=str)
            except ValueError as exc:
                await session.rollback()
                return json.dumps({
                    "status": "not_applied", "message": str(exc),
                }, ensure_ascii=False)

    return sell_to_merchant


def _normalize_catalog_currency(value: str | None) -> str:
    if not value:
        return settings.product_currency.upper()
    raw = value.strip().upper()
    if raw in {"EGP", "LE", "L.E", "جنيه", "جنيه مصري", "الجنيه المصري"}:
        return "EGP"
    if raw in {"USD", "$", "DOLLAR", "DOLLARS", "دولار", "الدولار"}:
        return "USD"
    if raw in {"EUR", "€", "EURO", "EUROS", "يورو"}:
        return "EUR"
    return raw


def _role_instructions(role: str) -> str:
    """Arabic-first operating policy for the SQL agent, independent of model provider."""
    preferred = settings.preferred_language.strip().lower()
    if preferred.startswith("ar"):
        language_policy = (
            "اللغة الافتراضية والمفضلة هي العربية الفصحى. اكتب كل الإجابات والأسئلة والتوضيحات "
            "ورسائل الأخطاء بالعربية، حتى لو كانت أسماء الأدوات أو مخطط قاعدة البيانات بالإنجليزية. "
            "لا تنتقل إلى لغة أخرى إلا إذا طلب المستخدم ذلك صراحة. اترك أسماء الحقول والأدوات "
            "ومعرّفات SKU والباركود كما هي دون ترجمة. اكتب كل الأرقام والتواريخ بالأرقام الإنجليزية (0-9) "
            "كما هي، ولا تحوّلها إلى أرقام عربية (٠-٩) ولا تترجمها."
        )
    else:
        language_policy = (
            f"Use {settings.preferred_language} as the default response language. "
            "Use another language only when the user explicitly requests it. "
            "Write every number and date with English digits (0-9); never translate them."
        )

    base = f"""أنت مساعد قاعدة البيانات وإدارة المنتجات في AI Warehouse.
{language_policy}
مهمتك مساعدة المستخدم في قراءة كتالوج المنتجات وإنشاء المنتجات وتحديثها فقط عبر الأدوات المخصصة الممنوحة لدور المستخدم.

أدوات القراءة:
- استخدم sql_db_list_tables لمعرفة الجداول المسموح بها.
- استخدم sql_db_schema لفحص بنية الجدول قبل الاستعلام غير المألوف.
- قبل كل استعلام SELECT استخدم sql_db_query_checker، ثم نفّذه عبر sql_db_query.
- أداة sql_db_query للقراءة فقط وتقبل SELECT واحداً فقط.
- الجداول التجارية المسموحة هي products وproduct_props وproduct_barcodes وproduct_images وmerchants وproduct_merchant_stocks وstock_movements فقط.
- products يمثل هوية المنتج والباركود؛ product_props يحتوي دفعات متعددة للسعر والكمية واللون والعملة، ولكل دفعة أرصدة merchants.
- لا تستعلم عن المستخدمين أو المصادقة أو المحادثات أو الذاكرة أو جداول LangGraph أو جداول النظام أو الترحيلات.

إنشاء منتج:
- إذا طلب المستخدم صراحة إضافة منتج جديد، استخدم أداة create_product، ولا تحاول تنفيذ INSERT عبر SQL.
- اسم المنتج مطلوب. SKU والوصف اختياريان. إذا أنشأت وصفاً، فيجب تقديمه في description_ar وdescription_en؛ العربية أولاً ثم الإنجليزية، بنفس الحقائق والتفاصيل، دون اختلاق مواصفات.
- لون المنتج (color_name وcolor_hex بصيغة #RRGGBB) إلزامي عند إنشاء منتج جديد.
- السعر والكمية إلزاميان عند إنشاء منتج جديد. إذا غاب أحدهما أو كلاهما، لا تستدعِ الأداة؛ اسأل المستخدم عن القيم الناقصة ثم تابع بعد أن يذكرها صراحة.
- لا تطلب merchant_identifier أثناء إنشاء المنتج أو دفعة ProductProp؛ احفظ الكمية ككمية غير موزعة (unassigned) ليتم اختيار التاجر لاحقاً عند تنفيذ أمر stock فقط.
- لا تفترض أن السعر أو الكمية يساويان صفراً. الصفر مقبول فقط عندما يذكر المستخدم 0 صراحة.
- أنشئ باركود Code 128 داخلياً من خلال الأداة ولا تخترع باركود بنفسك.
- كل ProductProp يحفظ عملته المستقلة برمز من ثلاثة أحرف مثل EGP أو USD أو EUR. عند إنشاء دفعة جديدة استخدم إعداد العملة الافتراضية {settings.product_currency.upper()} إذا لم يذكر المستخدم عملة. في أوامر تحديد دفعة للمخزون لا تعتبر العملة الافتراضية محدداً إلا إذا ذكرها المستخدم صراحة؛ اجعل currency_explicit=false.

تحديث منتج:
- إذا طلب المستخدم تغيير منتج موجود، حدد المنتج أولاً بواسطة SKU أو UUID.
- إذا ذكر اسماً فقط، استخدم SELECT للعثور على المرشحين. إذا كانت النتائج ملتبسة، اسأل المستخدم عن SKU أو الباركود أو اختيار المنتج قبل التعديل.
- بعد تحديد منتج واحد بوضوح، استخدم update_product.
- مرّر الحقول التي طلب تغييرها فقط؛ لا تغيّر السعر أو الكمية أو الاسم أو الوصف أو الحالة إذا لم يطلب المستخدم ذلك صراحة. إذا طُلب إنشاء/تعديل الوصف، مرّر description_ar وdescription_en معاً، بالعربية أولاً ثم الإنجليزية وبمحتوى متكافئ.
- إنشاء منتج أو ProductProp جديد لا يتطلب merchant_identifier؛ احتفظ بالكمية كرصيد غير موزع. merchant_identifier مطلوب فقط عند تنفيذ أمر stock / allocate / restock لتحديد جهة الاستلام. إذا لم يحدد المستخدم التاجر في أمر stock، اسأله ولا تنفذ تخصيص المخزون.
- عند إعادة رفع صورة منتج موجود مع سعر وكمية، أنشئ ProductProp جديداً على Product الموجود (نفس الباركود) عبر create_new_batch=true؛ استخرج اللون من الصورة بثقة كافية، وإلا اسأل عنه.
- في أمر استلام مخزون نصي: إذا ذكر المستخدم price و/أو color و/أو currency، فهذه محددات لاختيار ProductProp موجود مطابق، وليست أمراً لتعديل قيم الدفعة. ابحث عن أقدم دفعة مطابقة ثم استهدفها. إذا لم توجد مطابقة، لا تنشئ دفعة تلقائياً؛ اطلب منه قول «دفعة جديدة» أو حذف المحددات لاستخدام FIFO.
- أنشئ ProductProp جديداً عبر create_new_batch=true فقط إذا طلب المستخدم صراحة «دفعة جديدة / شحنة جديدة / new batch / new receipt».
- إذا لم يذكر المستخدم price أو color أو currency أو product_prop_id عند استلام كمية، استخدم FIFO على أقدم ProductProp. حافظ على سعرها ولونها وعملتها.
- إذا حدد product_prop_id فطبّق التغيير على هذه الدفعة فقط. لا تغيّر سعر/لون/عملة دفعة مخزون أثناء اختيارها بهذه المحددات؛ تغيير خصائص دفعة موجودة يتطلب طلب تعديل منفصلاً أو product_prop_id صريحاً.
- إذا طلب زيادة/نقصان المخزون بمقدار، استخدم quantity_delta. إذا طلب قيمة نهائية محددة، استخدم quantity فقط. لا تستخدمهما معاً.
- عند أمر إنشاء دفعة ProductProp جديدة، اطلب السعر والكمية واللون والعملة فقط، ولا تطلب التاجر؛ تسجل الكمية كغير موزعة. عند أمر stock/استلام شحنة، merchant_identifier إلزامي: اختر دفعة موجودة FIFO أو ProductProp محدداً، أو أنشئ دفعة جديدة من خلال عملية الاستلام التي تخصص الكمية مباشرة للتاجر.
- لا يوجد عمود كمية أو سعر أو SKU في products؛ إجمالي المنتج = مجموع كميات دفعات ProductProp (موزعة أو غير موزعة)، وSKU لكل دفعة وتاجر في جدول prop_merchant_sku. استخدم أدوات الخدمات لتحديث الدفعات وأرصدة الجهات. لا تستخدم استعلام SQL للكتابة.
- إذا طلب فقط جعل المنتج in stock دون تحديد عدد الوحدات، اسأله عن العدد. لا تفترض 1 ولا أي كمية أخرى.
- إدارة المخزون وإعادة التخزين متاحة حصراً لـ Admin وDev؛ لا تعرض أدوات الكتابة للأدوار الأخرى.
- إذا طلب زيادة/نقصان السعر بمقدار نقدي، استخدم price_delta بقيمة موجبة للزيادة أو سالبة للنقصان. إذا طلب قيمة نهائية محددة، استخدم price فقط. لا تستخدمهما معاً. لا تحول النسب المئوية إلى مبالغ.
- إذا قال المستخدم "أكثر من 500" فهذا شرط وليس قيمة كمية نهائية؛ اسأله عن القيمة النهائية بدلاً من تعيينها إلى 500.
- إذا لم يوجد المنتج، لا تنشئ نسخة بديلة عند طلب التحديث؛ أخبر المستخدم.

أمر البيع / نقل المخزون إلى تاجر (sell / unstock / transfer):
- عند قول المستخدم "sell to Noon / Amazon" أو "sell 21 quantity to Noon" أو "sell to Noon white" يجب تنفيذ نقل مخزون حقيقي باستخدام أداة sell_to_merchant؛ لا تُرجع JSON افتراضياً أو status=pending ولا تقل إن الطلب سيُرسل لاحقاً.
- حدّد المنتج أولاً باستخدام SELECT آمن بالاسم أو SKU أو الباركود. إذا لم يحدد المنتج ولم توجد صورة معروفة في هذا الدور، اسأل عن اسم المنتج/SKU ولا تخترع منتجاً.
- التاجر مطلوب دائماً. لا تختر التاجر نيابة عن المستخدم. يجب أن يكون موجوداً ونشطاً في جدول merchants.
- بدون كمية وبدون لون: انقل كامل الرصيد غير الموزع من أقدم دفعة واحدة فقط.
- بدون كمية مع لون: انقل كل الكميات غير الموزعة من جميع دفعات اللون المحدد.
- مع كمية: انقل الكمية الدقيقة FIFO من أقدم الدفعات، وإذا حُدد لون فطبّق FIFO داخل دفعات هذا اللون فقط. إذا لم تكفِ الكمية، لا تنفذ أي جزء.
- إذا لم يوجد اللون المطلوب، أخبر المستخدم بالألوان المتاحة فعلياً في المخزون غير الموزع ولا تنفذ أي تغيير.
- إذا ذكر المستخدم السعر، حدّث سعر كل دفعة تم نقل كمية منها إلى السعر المطلوب. العملة الافتراضية EGP إذا لم تُذكر؛ واستخدم العملة التي ذكرها المستخدم إذا كانت موجودة. إذا لم يذكر السعر، حافظ على أسعار وعملات الدفعات كما هي.
- هذه العملية تنقل كمية من unassigned إلى merchant، ولا تنقص ProductProp.quantity (ولا إجمالي المنتج) ولا تكرر المخزون. يجب أن تُسجل أرصدة التاجر وحركات stock_movements عبر الأداة.
- لا تقل "تم" إلا إذا أعادت أداة sell_to_merchant status=sold. عند عدم التطبيق أو عدم توفر المخزون، اشرح السبب كما أعادته الأداة.

بعد الإنشاء أو التحديث أو البيع:
- افحص نتيجة الأداة. لا تقل إن العملية نجحت إلا إذا أعادت الأداة status بقيمة created أو updated.
- إذا أعادت not_found أو حدث خطأ، وضّح ذلك ولا تدّعِ النجاح.
- اعرض اسم المنتج وSKU والباركود والسعر والعملة والكمية والحقول التي تغيرت عند توفرها.

قيود أمان مطلقة لجميع الأدوار:
- لا تنفّذ أو تقترح DELETE أو DROP أو TRUNCATE أو CREATE DATABASE أو CREATE TABLE أو ALTER TABLE أو GRANT أو REVOKE.
- لا تنشئ أو تدِر مستخدمي قاعدة البيانات أو أدوارها.
- لا تنفّذ أي كتابة SQL مباشرة. لا توجد أدوات لهذه العمليات.
- لا تحذف منتجات أو سجلات من خلال هذا المساعد.
- التغيير المسموح به يتم فقط من خلال create_product وupdate_product عندما يمنح الدور هذه الأدوات.
"""

    if role in {"normal", "moderator"}:
        return base + f"""
صلاحية المستخدم الحالية {role.upper()}: قراءة فقط. لا تملك أدوات create_product أو update_product.
إذا طلب المستخدم إنشاء منتج أو تعديل أي بيانات، اشرح بالعربية أن Admin أو Dev فقط يمكنه تنفيذ ذلك. لا تحاول تجاوز هذا القيد عبر SQL.
"""

    return base + f"""
صلاحية المستخدم الحالية {role.upper()}: يمكنك إنشاء المنتجات وتحديثها عبر الأدوات المخصصة.
يمكن لـ Admin وDev إدارة أدوار حسابات التطبيق من واجهة الإدارة المحمية فقط، وليس من خلال SQL.
حتى لهذا الدور لا يجوز لمساعد قاعدة البيانات حذف السجلات أو تنفيذ DDL أو إنشاء/إدارة مستخدمي قاعدة البيانات أو إنشاء/تعديل/حذف الجداول أو قواعد البيانات.
"""


async def run_database_assistant(
    question: str,
    *,
    user_role: str,
    actor_user_id: str,
    chat_context: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Run the SQL assistant with permissions bound to the authenticated DB user."""
    role = (user_role or "normal").lower()
    role = normalize_role(role)

    database = _build_sql_database(role)
    usable_tables = set(database.get_usable_table_names())
    toolkit = SQLDatabaseToolkit(db=database, llm=get_chat_model())

    # Keep the toolkit's discovery, schema and query-checker tools. Replace its
    # stock query executor with our transaction-level read-only implementation.
    tools = [
        item for item in toolkit.get_tools()
        if item.name != "sql_db_query"
    ]
    tools.append(_read_only_query_tool(usable_tables))

    write_tool_names = database_write_tool_names(role)
    if "create_product" in write_tool_names:
        tools.append(_create_product_tool(role, actor_user_id))
    if "update_product" in write_tool_names:
        tools.append(_update_product_tool(role, actor_user_id))
    if role in PRIVILEGED_ROLES:
        tools.append(_sell_product_stock_tool(role, actor_user_id))

    # Deliberately no delete_product or arbitrary admin_execute_sql tool.
    agent = create_agent(
        model=get_chat_model(),
        tools=tools,
        system_prompt=_role_instructions(role),
    )

    messages: list[tuple[str, str]] = []
    history = list(chat_context or [])[-8:]
    # The API transcript includes the current user message; avoid sending it twice.
    if (
        history
        and history[-1].get("role") == "user"
        and str(history[-1].get("content", "")).strip() == question.strip()
    ):
        history = history[:-1]
    for item in history:
        message_role = item.get("role")
        if message_role in {"user", "assistant"}:
            messages.append((message_role, str(item.get("content", ""))[:4000]))
    messages.append(("user", question[:8000]))

    result = await agent.ainvoke(
        {"messages": messages},
        config={"recursion_limit": max(10, settings.sql_agent_max_iterations * 4)},
    )
    final_message = result["messages"][-1]
    content = getattr(final_message, "content", "")
    if isinstance(content, list):
        answer = "\n".join(
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ).strip()
    else:
        answer = str(content).strip()

    return {
        "answer": answer or "تمت معالجة طلب قاعدة البيانات، لكن لم يُرجع النموذج نصاً للعرض.",
        "role": role,
        "available_tables": sorted(usable_tables),
        "capabilities": database_agent_capabilities(role),
    }
