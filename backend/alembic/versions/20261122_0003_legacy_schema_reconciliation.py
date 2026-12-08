"""Reconcile legacy AI Warehouse schemas using Alembic + SQLAlchemy Core.

The original application startup migration bundle has been decomposed into
versioned Alembic operations. DDL uses Alembic Operations with SQLAlchemy
column/type/constraint objects. Data repair uses SQLAlchemy Core expressions.
"""
from uuid import uuid4

from alembic import op
import sqlalchemy as sa
from sqlalchemy import func, select, update, insert, literal, exists, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert

revision = "20261122_0003"
down_revision = "20261122_0002"
branch_labels = None
depends_on = None


def _inspector():
    return sa.inspect(op.get_bind())


def _columns(table_name: str) -> set[str]:
    return {item["name"] for item in _inspector().get_columns(table_name)}


def _ensure_column(table_name: str, column: sa.Column) -> None:
    if column.name not in _columns(table_name):
        op.add_column(table_name, column)


def _ensure_check(table_name: str, name: str, condition: str) -> None:
    names = {item.get("name") for item in _inspector().get_check_constraints(table_name)}
    if name not in names:
        op.create_check_constraint(name, table_name, condition)


def _ensure_index(table_name: str, name: str, columns: list[str], unique: bool = False) -> None:
    if any(item["name"] == name for item in _inspector().get_indexes(table_name)):
        return
    if set(columns).issubset(_columns(table_name)):
        op.create_index(name, table_name, columns, unique=unique)


def _ensure_foreign_key(table_name: str, name: str, column_name: str, target_table: str, target_column: str, ondelete: str) -> None:
    foreign_keys = _inspector().get_foreign_keys(table_name)
    if any(
        item.get("name") == name
        or (item.get("constrained_columns") == [column_name]
            and item.get("referred_table") == target_table
            and item.get("referred_columns") == [target_column])
        for item in foreign_keys
    ):
        return
    op.create_foreign_key(name, table_name, target_table, [column_name], [target_column], ondelete=ondelete)


def upgrade() -> None:
    bind = op.get_bind()
    table_names = set(_inspector().get_table_names())
    required = {
        "users", "products", "chat_messages", "product_props",
        "product_merchant_stocks", "stock_movements", "merchants",
    }
    missing = required - table_names
    if missing:
        raise RuntimeError(
            "AI Warehouse baseline did not create required tables: " + ", ".join(sorted(missing))
        )

    # Role and product inventory columns from the former startup migration.
    _ensure_column("chat_messages", sa.Column("mode", sa.String(16), nullable=True))
    _ensure_column("chat_messages", sa.Column("barcode", sa.String(160), nullable=True))
    _ensure_column(
        "users",
        sa.Column("role", sa.String(20), nullable=False, server_default=sa.text("'normal'")),
    )
    _ensure_column("products", sa.Column("price", sa.Numeric(12, 2), nullable=True))
    _ensure_column("products", sa.Column("quantity", sa.Integer(), nullable=True))
    _ensure_column("products", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
    _ensure_column("products", sa.Column("brand", sa.String(160), nullable=True))
    _ensure_column("products", sa.Column("color_name", sa.String(80), nullable=True))
    _ensure_column("products", sa.Column("color_hex", sa.String(7), nullable=True))

    users = sa.table("users", sa.column("role", sa.String(20)))
    products = sa.table(
        "products",
        sa.column("id", sa.UUID()),
        sa.column("price", sa.Numeric(12, 2)),
        sa.column("quantity", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    allowed_roles = ("admin", "dev", "moderator", "normal")
    bind.execute(
        update(users).where(users.c.role.is_not(None), users.c.role != func.lower(users.c.role))
        .values(role=func.lower(users.c.role))
    )
    bind.execute(
        update(users).where(or_(users.c.role.is_(None), ~users.c.role.in_(allowed_roles)))
        .values(role="normal")
    )
    bind.execute(update(products).where(products.c.price.is_(None)).values(price=0))
    bind.execute(update(products).where(products.c.quantity.is_(None)).values(quantity=0))
    bind.execute(
        update(products).where(products.c.updated_at.is_(None)).values(
            updated_at=func.coalesce(products.c.created_at, func.now())
        )
    )
    op.alter_column("users", "role", existing_type=sa.String(20), nullable=False, server_default=sa.text("'normal'"))
    op.alter_column("products", "price", existing_type=sa.Numeric(12, 2), nullable=False, server_default=None)
    op.alter_column("products", "quantity", existing_type=sa.Integer(), nullable=False, server_default=None)
    op.alter_column("products", "updated_at", existing_type=sa.DateTime(timezone=True), nullable=False, server_default=None)

    _ensure_check("users", "ck_users_role_allowed", "role IN ('admin', 'dev', 'moderator', 'normal')")
    _ensure_check("products", "ck_products_price_nonnegative", "price >= 0")
    _ensure_check("products", "ck_products_quantity_nonnegative", "quantity >= 0")
    _ensure_check(
        "products", "ck_products_color_hex_format",
        "color_hex IS NULL OR color_hex ~ '^#[0-9A-Fa-f]{6}$'",
    )

    # Batch inventory: use Core INSERT..SELECT and UPDATE expressions to retain
    # legacy product balances and attach old merchant movements to their first batch.
    _ensure_column("product_merchant_stocks", sa.Column("product_prop_id", sa.UUID(), nullable=True))
    _ensure_column("stock_movements", sa.Column("product_prop_id", sa.UUID(), nullable=True))

    props = sa.table(
        "product_props",
        sa.column("id", sa.UUID()), sa.column("product_id", sa.UUID()),
        sa.column("price", sa.Numeric(12, 2)), sa.column("quantity", sa.Integer()),
        sa.column("color_name", sa.String(80)), sa.column("color_hex", sa.String(7)),
        sa.column("currency", sa.String(3)), sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    product_source = sa.table(
        "products", sa.column("id", sa.UUID()), sa.column("price", sa.Numeric(12, 2)),
        sa.column("quantity", sa.Integer()), sa.column("color_name", sa.String(80)),
        sa.column("color_hex", sa.String(7)), sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    missing_props = ~exists(select(1).select_from(props).where(props.c.product_id == product_source.c.id))
    bind.execute(
        insert(props).from_select(
            ["id", "product_id", "price", "quantity", "color_name", "color_hex", "currency", "created_at", "updated_at"],
            select(
                func.gen_random_uuid(), product_source.c.id, product_source.c.price,
                product_source.c.quantity,
                func.coalesce(func.nullif(func.btrim(product_source.c.color_name), ""), "Unknown"),
                func.coalesce(product_source.c.color_hex, "#808080"), literal("EGP"),
                func.coalesce(product_source.c.created_at, func.now()),
                func.coalesce(product_source.c.updated_at, product_source.c.created_at, func.now()),
            ).where(missing_props),
        )
    )

    merchant_stocks = sa.table(
        "product_merchant_stocks",
        sa.column("id", sa.UUID()), sa.column("product_id", sa.UUID()),
        sa.column("product_prop_id", sa.UUID()), sa.column("merchant_id", sa.UUID()),
        sa.column("quantity", sa.Integer()), sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    stock_movements = sa.table(
        "stock_movements",
        sa.column("id", sa.UUID()), sa.column("product_id", sa.UUID()),
        sa.column("product_prop_id", sa.UUID()), sa.column("merchant_id", sa.UUID()),
        sa.column("quantity_delta", sa.Integer()), sa.column("quantity_before", sa.Integer()),
        sa.column("quantity_after", sa.Integer()), sa.column("movement_type", sa.String(40)),
        sa.column("note", sa.Text()), sa.column("actor_user_id", sa.UUID()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    first_prop_id = (
        select(props.c.id).where(props.c.product_id == merchant_stocks.c.product_id)
        .order_by(props.c.created_at.asc(), props.c.id.asc()).limit(1).scalar_subquery()
    )
    bind.execute(
        update(merchant_stocks).where(merchant_stocks.c.product_prop_id.is_(None))
        .values(product_prop_id=first_prop_id)
    )
    first_movement_prop_id = (
        select(props.c.id).where(props.c.product_id == stock_movements.c.product_id)
        .order_by(props.c.created_at.asc(), props.c.id.asc()).limit(1).scalar_subquery()
    )
    bind.execute(
        update(stock_movements).where(stock_movements.c.product_prop_id.is_(None))
        .values(product_prop_id=first_movement_prop_id)
    )

    # Existing deployments may have used one product/merchant unique key. Batch
    # inventory requires one row per product-property/merchant pair.
    unique_constraints = _inspector().get_unique_constraints("product_merchant_stocks")
    if any(item.get("name") == "uq_product_merchant_stock" for item in unique_constraints):
        op.drop_constraint("uq_product_merchant_stock", "product_merchant_stocks", type_="unique")
        unique_constraints = _inspector().get_unique_constraints("product_merchant_stocks")
    has_product_prop_unique = any(
        item.get("column_names") == ["product_prop_id", "merchant_id"]
        for item in unique_constraints
    )
    if not has_product_prop_unique:
        op.create_unique_constraint(
            "uq_product_prop_merchant_stock", "product_merchant_stocks", ["product_prop_id", "merchant_id"]
        )
    _ensure_foreign_key(
        "product_merchant_stocks", "fk_product_merchant_stocks_product_prop",
        "product_prop_id", "product_props", "id", "CASCADE",
    )
    _ensure_foreign_key(
        "stock_movements", "fk_stock_movements_product_prop",
        "product_prop_id", "product_props", "id", "CASCADE",
    )
    missing_stock_links = bind.scalar(
        select(func.count()).select_from(merchant_stocks).where(merchant_stocks.c.product_prop_id.is_(None))
    )
    missing_movement_links = bind.scalar(
        select(func.count()).select_from(stock_movements).where(stock_movements.c.product_prop_id.is_(None))
    )
    if missing_stock_links or missing_movement_links:
        raise RuntimeError(
            "Cannot enforce product_prop_id NOT NULL: found orphan legacy stock rows "
            f"(merchant stocks={missing_stock_links}, stock movements={missing_movement_links})."
        )
    op.alter_column("product_merchant_stocks", "product_prop_id", existing_type=sa.UUID(), nullable=False)
    op.alter_column("stock_movements", "product_prop_id", existing_type=sa.UUID(), nullable=False)

    allocated = (
        select(func.coalesce(func.sum(merchant_stocks.c.quantity), 0))
        .where(merchant_stocks.c.product_prop_id == props.c.id)
        .scalar_subquery()
    )
    bind.execute(
        update(props).values(quantity=func.greatest(props.c.quantity, allocated), updated_at=func.now())
    )
    total_prop_quantity = (
        select(func.coalesce(func.sum(props.c.quantity), 0))
        .where(props.c.product_id == product_source.c.id).scalar_subquery()
    )
    bind.execute(update(product_source).values(quantity=total_prop_quantity))

    # Ensure canonical indexes exist for both fresh and adopted databases.
    index_specs = {
        'merchants': [
            ('ix_merchants_is_active', ['is_active'], False),
            ('ix_merchants_slug', ['slug'], False),
        ],
        'products': [
            ('ix_products_brand', ['brand'], False),
            ('ix_products_sku', ['sku'], True),
            ('ix_products_status', ['status'], False),
        ],
        'users': [
            ('ix_users_email', ['email'], True),
            ('ix_users_is_superadmin', ['is_superadmin'], False),
            ('ix_users_role', ['role'], False),
        ],
        'account_sessions': [
            ('ix_account_sessions_expires_at', ['expires_at'], False),
            ('ix_account_sessions_session_id', ['session_id'], True),
        ],
        'admin_notifications': [
            ('ix_admin_notifications_recipient_created', ['recipient_user_id', 'created_at'], False),
            ('ix_admin_notifications_recipient_unread', ['recipient_user_id', 'read_at'], False),
            ('ix_admin_notifications_recipient_user_id', ['recipient_user_id'], False),
            ('ix_admin_notifications_resource_id', ['resource_id'], False),
        ],
        'conversations': [
            ('ix_conversations_owner_updated', ['owner_user_id', 'updated_at'], False),
            ('ix_conversations_owner_user_id', ['owner_user_id'], False),
        ],
        'generated_reports': [
            ('ix_generated_reports_owner_created', ['owner_user_id', 'created_at'], False),
            ('ix_generated_reports_owner_user_id', ['owner_user_id'], False),
        ],
        'product_audit_events': [
            ('ix_product_audit_events_actor_user_id', ['actor_user_id'], False),
            ('ix_product_audit_events_created', ['created_at'], False),
            ('ix_product_audit_events_event_type', ['event_type'], False),
            ('ix_product_audit_events_product_created', ['product_id', 'created_at'], False),
            ('ix_product_audit_events_product_id', ['product_id'], False),
            ('ix_product_audit_events_type_created', ['event_type', 'created_at'], False),
        ],
        'product_barcodes': [
            ('ix_product_barcodes_product_id', ['product_id'], False),
            ('ix_product_barcodes_value', ['value'], True),
        ],
        'product_images': [
            ('ix_product_images_product_id', ['product_id'], False),
        ],
        'product_props': [
            ('ix_product_props_product_created', ['product_id', 'created_at', 'id'], False),
            ('ix_product_props_product_id', ['product_id'], False),
        ],
        'chat_messages': [
            ('ix_chat_messages_conversation_created', ['conversation_id', 'created_at'], False),
            ('ix_chat_messages_conversation_id', ['conversation_id'], False),
        ],
        'product_merchant_stocks': [
            ('ix_product_merchant_stocks_merchant_id', ['merchant_id'], False),
            ('ix_product_merchant_stocks_merchant_quantity', ['merchant_id', 'quantity'], False),
            ('ix_product_merchant_stocks_product_id', ['product_id'], False),
            ('ix_product_merchant_stocks_product_prop_id', ['product_prop_id'], False),
        ],
        'stock_movements': [
            ('ix_stock_movements_actor_user_id', ['actor_user_id'], False),
            ('ix_stock_movements_merchant_created', ['merchant_id', 'created_at'], False),
            ('ix_stock_movements_merchant_id', ['merchant_id'], False),
            ('ix_stock_movements_product_created', ['product_id', 'created_at'], False),
            ('ix_stock_movements_product_id', ['product_id'], False),
            ('ix_stock_movements_product_prop_id', ['product_prop_id'], False),
        ],
        'product_creation_requests': [
            ('ix_product_creation_requests_conversation_id', ['conversation_id'], False),
            ('ix_product_creation_requests_moderator_created', ['moderator_user_id', 'created_at'], False),
            ('ix_product_creation_requests_moderator_user_id', ['moderator_user_id'], False),
            ('ix_product_creation_requests_product_id', ['product_id'], False),
            ('ix_product_creation_requests_reviewer_user_id', ['reviewer_user_id'], False),
            ('ix_product_creation_requests_source_message_id', ['source_message_id'], False),
            ('ix_product_creation_requests_status', ['status'], False),
            ('ix_product_creation_requests_status_created', ['status', 'created_at'], False),
        ],
    }
    for table_name, specs in index_specs.items():
        for index_name, columns, unique in specs:
            _ensure_index(table_name, index_name, columns, unique)

    # Checks on batch/merchant tables are represented in SQLAlchemy metadata.
    _ensure_check("product_props", "ck_product_props_price_nonnegative", "price >= 0")
    _ensure_check("product_props", "ck_product_props_quantity_nonnegative", "quantity >= 0")
    _ensure_check("product_props", "ck_product_props_color_hex_format", "color_hex ~ '^#[0-9A-Fa-f]{6}$'")
    _ensure_check("product_props", "ck_product_props_currency_format", "currency ~ '^[A-Z]{3}$'")
    _ensure_check("product_merchant_stocks", "ck_product_merchant_stock_nonnegative", "quantity >= 0")
    _ensure_check("stock_movements", "ck_stock_movements_nonzero_delta", "quantity_delta <> 0")
    _ensure_check("merchants", "ck_merchants_type_allowed", "merchant_type IN ('marketplace', 'website', 'dealer', 'legacy', 'other')")

    # Stable merchant catalog seed data; INSERT..ON CONFLICT is SQLAlchemy Core,
    # not raw SQL, and can be safely replayed without duplicate merchants.
    merchants = sa.table(
        "merchants", sa.column("id", sa.UUID()), sa.column("name", sa.String(160)),
        sa.column("slug", sa.String(180)), sa.column("merchant_type", sa.String(30)),
        sa.column("is_active", sa.Boolean()), sa.column("is_system", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)), sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    for name, slug, merchant_type, active, system in (
        ("Amazon Egypt", "amazon-egypt", "marketplace", True, False),
        ("Noon", "noon", "marketplace", True, False),
        ("Jumia", "jumia", "marketplace", True, False),
        ("Website", "website", "website", True, False),
        ("Legacy / Unassigned", "legacy-unassigned", "legacy", False, True),
    ):
        bind.execute(
            pg_insert(merchants).values(
                id=uuid4(), name=name, slug=slug, merchant_type=merchant_type,
                is_active=active, is_system=system, created_at=func.now(), updated_at=func.now(),
            ).on_conflict_do_nothing(index_elements=["slug"])
        )

    legacy_merchant_id = select(merchants.c.id).where(merchants.c.slug == "legacy-unassigned").scalar_subquery()
    allocated_elsewhere = (
        select(func.coalesce(func.sum(merchant_stocks.c.quantity), 0))
        .where(merchant_stocks.c.product_prop_id == props.c.id)
        .where(merchant_stocks.c.merchant_id != legacy_merchant_id)
        .scalar_subquery()
    )
    unassigned_quantity = func.greatest(props.c.quantity - allocated_elsewhere, 0)
    unassigned_select = select(
        func.gen_random_uuid(), props.c.product_id, props.c.id, legacy_merchant_id,
        unassigned_quantity, func.now(), func.now(),
    ).where(unassigned_quantity > 0)
    stock_insert = pg_insert(merchant_stocks).from_select(
        ["id", "product_id", "product_prop_id", "merchant_id", "quantity", "created_at", "updated_at"],
        unassigned_select,
    )
    bind.execute(
        stock_insert.on_conflict_do_update(
            index_elements=["product_prop_id", "merchant_id"],
            set_={"quantity": stock_insert.excluded.quantity, "updated_at": func.now()},
        )
    )

    movement_exists = exists(
        select(1).select_from(stock_movements).where(
            stock_movements.c.product_id == merchant_stocks.c.product_id,
            stock_movements.c.merchant_id == merchant_stocks.c.merchant_id,
            stock_movements.c.movement_type == "migration_opening_balance",
        )
    )
    opening_movements = select(
        func.gen_random_uuid(), merchant_stocks.c.product_id, merchant_stocks.c.product_prop_id,
        merchant_stocks.c.merchant_id, merchant_stocks.c.quantity, literal(0), merchant_stocks.c.quantity,
        literal("migration_opening_balance"),
        literal("Legacy stock preserved; original merchant was not recorded."),
        literal(None, type_=sa.UUID()), func.now(),
    ).where(merchant_stocks.c.quantity > 0, merchant_stocks.c.merchant_id == legacy_merchant_id, ~movement_exists)
    bind.execute(
        insert(stock_movements).from_select(
            ["id", "product_id", "product_prop_id", "merchant_id", "quantity_delta", "quantity_before",
             "quantity_after", "movement_type", "note", "actor_user_id", "created_at"],
            opening_movements,
        )
    )


def downgrade() -> None:
    # This revision repairs and backfills customer data. Reversing it would
    # require deleting migrated inventory batch identities and is intentionally
    # not automated; restore from backup for a rollback.
    raise NotImplementedError("Legacy schema reconciliation is irreversible; restore a pre-migration backup.")
