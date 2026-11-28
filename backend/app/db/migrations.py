"""Small idempotent upgrade steps for existing starter installations.

For long-lived production deployments, these statements should be converted
into versioned Alembic revisions. Keeping this idempotent here lets existing
Docker volumes upgrade without deleting their PostgreSQL data.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def upgrade_roles_and_product_inventory(connection: AsyncConnection) -> None:
    await connection.execute(text("ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS mode VARCHAR(16)"))
    await connection.execute(text("ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS barcode VARCHAR(160)"))

    await connection.execute(text(
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(20) NOT NULL DEFAULT 'normal'"
    ))
    await connection.execute(text(
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS price NUMERIC(12, 2) NOT NULL DEFAULT 0.00"
    ))
    await connection.execute(text(
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS quantity INTEGER NOT NULL DEFAULT 0"
    ))
    # Add it nullable first so legacy rows can inherit their historical
    # creation timestamp instead of being misleadingly stamped with migration time.
    await connection.execute(text(
        "ALTER TABLE products ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ"
    ))
    await connection.execute(text(
        "UPDATE products SET updated_at = created_at WHERE updated_at IS NULL AND created_at IS NOT NULL"
    ))
    await connection.execute(text(
        "UPDATE products SET updated_at = now() WHERE updated_at IS NULL"
    ))
    await connection.execute(text(
        "ALTER TABLE products ALTER COLUMN updated_at SET DEFAULT now()"
    ))
    await connection.execute(text(
        "ALTER TABLE products ALTER COLUMN updated_at SET NOT NULL"
    ))

    # Normalize legacy role values before enforcing the new role constraint.
    # Unknown legacy roles fail closed to normal rather than gaining privileges.
    await connection.execute(text(
        "UPDATE users SET role = lower(role) WHERE role IS NOT NULL AND role <> lower(role)"
    ))
    await connection.execute(text(
        "UPDATE users SET role = 'normal' WHERE role IS NULL OR role NOT IN ('admin', 'dev', 'moderator', 'normal')"
    ))
    await connection.execute(text(
        "ALTER TABLE users ALTER COLUMN role SET DEFAULT 'normal'"
    ))
    await connection.execute(text(
        "ALTER TABLE users ALTER COLUMN role SET NOT NULL"
    ))

    # Preserve the product invariants if these columns pre-existed as nullable.
    await connection.execute(text(
        "UPDATE products SET price = 0.00 WHERE price IS NULL"
    ))
    await connection.execute(text(
        "UPDATE products SET quantity = 0 WHERE quantity IS NULL"
    ))
    await connection.execute(text(
        "ALTER TABLE products ALTER COLUMN price DROP DEFAULT"
    ))
    await connection.execute(text(
        "ALTER TABLE products ALTER COLUMN price SET NOT NULL"
    ))
    await connection.execute(text(
        "ALTER TABLE products ALTER COLUMN quantity DROP DEFAULT"
    ))
    await connection.execute(text(
        "ALTER TABLE products ALTER COLUMN quantity SET NOT NULL"
    ))

    # Add checks only when upgrading an older database that did not have them.
    await connection.execute(text("""
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_users_role_allowed' AND conrelid = 'users'::regclass
            ) THEN
                ALTER TABLE users ADD CONSTRAINT ck_users_role_allowed
                    CHECK (role IN ('admin', 'dev', 'moderator', 'normal'));
            END IF;
        END $$;
    """))
    await connection.execute(text("""
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_products_price_nonnegative' AND conrelid = 'products'::regclass
            ) THEN
                ALTER TABLE products ADD CONSTRAINT ck_products_price_nonnegative CHECK (price >= 0);
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint WHERE conname = 'ck_products_quantity_nonnegative' AND conrelid = 'products'::regclass
            ) THEN
                ALTER TABLE products ADD CONSTRAINT ck_products_quantity_nonnegative CHECK (quantity >= 0);
            END IF;
        END $$;
    """))


    # Durable per-user notifications. PostgreSQL triggers are used deliberately:
    # every product creation and stock reduction is captured regardless of
    # whether the write came from REST, the LangGraph agent, SQL tools, or the
    # Starlette-Admin ORM panel.
    await connection.execute(text("""
        CREATE OR REPLACE FUNCTION catalogai_notify_product_change()
        RETURNS TRIGGER AS $$
        DECLARE
            event_name VARCHAR(60);
            notification_title VARCHAR(180);
            notification_message TEXT;
            event_payload JSON;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                event_name := 'product.created';
                notification_title := 'New product added';
                notification_message := format('A new product was added: %s', NEW.name);
                event_payload := json_build_object(
                    'product_name', NEW.name,
                    'quantity', NEW.quantity,
                    'stock_status', CASE WHEN NEW.quantity > 0 THEN 'in_stock' ELSE 'sold_out' END
                );
            ELSIF TG_OP = 'UPDATE' AND NEW.quantity <> OLD.quantity THEN
                IF OLD.quantity > 0 AND NEW.quantity = 0 THEN
                    event_name := 'product.out_of_stock';
                    notification_title := 'Product is out of stock';
                    notification_message := format('%s has reached zero stock.', NEW.name);
                    event_payload := json_build_object(
                        'product_name', NEW.name,
                        'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity,
                        'stock_status', 'sold_out'
                    );
                ELSIF OLD.quantity = 0 AND NEW.quantity > 0 THEN
                    event_name := 'product.restocked';
                    notification_title := 'Product is back in stock';
                    notification_message := format('%s is back in stock with %s unit(s).', NEW.name, NEW.quantity);
                    event_payload := json_build_object(
                        'product_name', NEW.name,
                        'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity,
                        'stock_status', 'in_stock'
                    );
                ELSIF NEW.quantity < OLD.quantity THEN
                    event_name := 'product.sold';
                    notification_title := 'Product stock decreased';
                    notification_message := format(
                        'Stock for %s decreased by %s unit(s). Remaining: %s.',
                        NEW.name, OLD.quantity - NEW.quantity, NEW.quantity
                    );
                    event_payload := json_build_object(
                        'product_name', NEW.name,
                        'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity,
                        'units_removed', OLD.quantity - NEW.quantity,
                        'stock_status', 'in_stock'
                    );
                ELSE
                    event_name := 'product.stock_increased';
                    notification_title := 'Product stock increased';
                    notification_message := format(
                        'Stock for %s increased by %s unit(s). Available: %s.',
                        NEW.name, NEW.quantity - OLD.quantity, NEW.quantity
                    );
                    event_payload := json_build_object(
                        'product_name', NEW.name,
                        'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity,
                        'units_added', NEW.quantity - OLD.quantity,
                        'stock_status', 'in_stock'
                    );
                END IF;
            ELSE
                RETURN NEW;
            END IF;

            INSERT INTO admin_notifications (
                id, recipient_user_id, event_type, title, message,
                resource_type, resource_id, payload, created_at
            )
            SELECT
                gen_random_uuid(), users.id, event_name, notification_title,
                notification_message, 'product', NEW.id, event_payload, now()
            FROM users
            WHERE users.role IN ('admin', 'dev', 'moderator', 'normal');

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """))
    await connection.execute(text("DROP TRIGGER IF EXISTS trg_catalogai_product_notifications ON products"))
    await connection.execute(text("""
        CREATE TRIGGER trg_catalogai_product_notifications
        AFTER INSERT OR UPDATE OF quantity ON products
        FOR EACH ROW EXECUTE FUNCTION catalogai_notify_product_change();
    """))


async def upgrade_product_audit_reports(connection: AsyncConnection) -> None:
    """Install durable audit triggers for product lifecycle and inventory changes.

    The ORM metadata creates product_audit_events/generated_reports before this
    function runs. PostgreSQL triggers capture writes from REST, chat agents,
    direct admin tooling, and SQLAlchemy admin views uniformly.
    """
    await connection.execute(text("""
        CREATE OR REPLACE FUNCTION catalogai_audit_product_change()
        RETURNS TRIGGER AS $$
        DECLARE
            audit_actor UUID;
            actor_value TEXT;
            event_details JSON;
        BEGIN
            actor_value := NULLIF(current_setting('app.actor_user_id', true), '');
            IF actor_value IS NOT NULL THEN
                BEGIN
                    audit_actor := actor_value::uuid;
                EXCEPTION WHEN invalid_text_representation THEN
                    audit_actor := NULL;
                END;
            END IF;

            IF TG_OP = 'INSERT' THEN
                event_details := json_build_object('operation', 'insert');
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.created',
                    NULL, NEW.quantity, NULL, NEW.price, NULL, NEW.status,
                    audit_actor, event_details, now()
                );
                IF NEW.quantity > 0 THEN
                    INSERT INTO product_audit_events (
                        id, product_id, product_name, sku, event_type,
                        quantity_before, quantity_after, price_before, price_after,
                        status_before, status_after, actor_user_id, details, created_at
                    ) VALUES (
                        gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.in_stock',
                        0, NEW.quantity, NULL, NEW.price, NULL, NEW.status,
                        audit_actor, json_build_object('operation', 'initial_stock'), now()
                    );
                END IF;
                RETURN NEW;
            ELSIF TG_OP = 'DELETE' THEN
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), NULL, OLD.name, OLD.sku, 'product.deleted',
                    OLD.quantity, NULL, OLD.price, NULL, OLD.status, NULL,
                    audit_actor, json_build_object('operation', 'delete', 'deleted_product_id', OLD.id), now()
                );
                RETURN OLD;
            END IF;

            IF NEW.quantity IS DISTINCT FROM OLD.quantity THEN
                IF OLD.quantity = 0 AND NEW.quantity > 0 THEN
                    INSERT INTO product_audit_events (
                        id, product_id, product_name, sku, event_type,
                        quantity_before, quantity_after, price_before, price_after,
                        status_before, status_after, actor_user_id, details, created_at
                    ) VALUES (
                        gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.restocked',
                        OLD.quantity, NEW.quantity, OLD.price, NEW.price, OLD.status, NEW.status,
                        audit_actor, json_build_object('units_added', NEW.quantity - OLD.quantity), now()
                    );
                ELSIF OLD.quantity > 0 AND NEW.quantity = 0 THEN
                    INSERT INTO product_audit_events (
                        id, product_id, product_name, sku, event_type,
                        quantity_before, quantity_after, price_before, price_after,
                        status_before, status_after, actor_user_id, details, created_at
                    ) VALUES (
                        gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.out_of_stock',
                        OLD.quantity, NEW.quantity, OLD.price, NEW.price, OLD.status, NEW.status,
                        audit_actor, json_build_object('units_removed', OLD.quantity), now()
                    );
                ELSE
                    INSERT INTO product_audit_events (
                        id, product_id, product_name, sku, event_type,
                        quantity_before, quantity_after, price_before, price_after,
                        status_before, status_after, actor_user_id, details, created_at
                    ) VALUES (
                        gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.stock_adjusted',
                        OLD.quantity, NEW.quantity, OLD.price, NEW.price, OLD.status, NEW.status,
                        audit_actor, json_build_object('quantity_delta', NEW.quantity - OLD.quantity), now()
                    );
                END IF;
            END IF;

            IF NEW.price IS DISTINCT FROM OLD.price THEN
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.price_changed',
                    OLD.quantity, NEW.quantity, OLD.price, NEW.price, OLD.status, NEW.status,
                    audit_actor, json_build_object('price_delta', NEW.price - OLD.price), now()
                );
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.status_changed',
                    OLD.quantity, NEW.quantity, OLD.price, NEW.price, OLD.status, NEW.status,
                    audit_actor, json_build_object('status_before', OLD.status, 'status_after', NEW.status), now()
                );
            END IF;

            IF NEW.name IS DISTINCT FROM OLD.name
               OR NEW.sku IS DISTINCT FROM OLD.sku
               OR NEW.description IS DISTINCT FROM OLD.description
               OR NEW.brand IS DISTINCT FROM OLD.brand THEN
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), NEW.id, NEW.name, NEW.sku, 'product.details_changed',
                    OLD.quantity, NEW.quantity, OLD.price, NEW.price, OLD.status, NEW.status,
                    audit_actor, json_build_object(
                        'name_before', OLD.name, 'name_after', NEW.name,
                        'sku_before', OLD.sku, 'sku_after', NEW.sku,
                        'description_changed', NEW.description IS DISTINCT FROM OLD.description,
                        'brand_before', OLD.brand, 'brand_after', NEW.brand
                    ), now()
                );
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """))
    await connection.execute(text("DROP TRIGGER IF EXISTS trg_catalogai_product_audit ON products"))
    await connection.execute(text("""
        CREATE TRIGGER trg_catalogai_product_audit
        AFTER INSERT OR UPDATE OR DELETE
        ON products FOR EACH ROW EXECUTE FUNCTION catalogai_audit_product_change();
    """))
    await connection.execute(text("""
        CREATE OR REPLACE FUNCTION catalogai_audit_product_prop_change()
        RETURNS TRIGGER AS $$
        DECLARE
            parent_product products%ROWTYPE;
            audit_actor UUID;
            actor_value TEXT;
            audit_type VARCHAR(60);
            details JSON;
        BEGIN
            actor_value := NULLIF(current_setting('app.actor_user_id', true), '');
            IF actor_value IS NOT NULL THEN
                BEGIN
                    audit_actor := actor_value::uuid;
                EXCEPTION WHEN invalid_text_representation THEN
                    audit_actor := NULL;
                END;
            END IF;

            SELECT * INTO parent_product FROM products WHERE id = NEW.product_id;
            IF NOT FOUND THEN
                RETURN NEW;
            END IF;

            IF TG_OP = 'INSERT' THEN
                audit_type := 'product.batch_created';
                details := json_build_object(
                    'product_prop_id', NEW.id,
                    'price', NEW.price,
                    'quantity', NEW.quantity,
                    'color_name', NEW.color_name,
                    'color_hex', NEW.color_hex,
                    'currency', NEW.currency,
                    'fifo_position', 'created_at_ascending'
                );
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), parent_product.id, parent_product.name, parent_product.sku,
                    audit_type, NULL, NEW.quantity, NULL, NEW.price,
                    parent_product.status, parent_product.status, audit_actor, details, now()
                );
                RETURN NEW;
            END IF;

            IF NEW.price IS DISTINCT FROM OLD.price
               OR NEW.color_name IS DISTINCT FROM OLD.color_name
               OR NEW.color_hex IS DISTINCT FROM OLD.color_hex
               OR NEW.currency IS DISTINCT FROM OLD.currency THEN
                audit_type := 'product.batch_updated';
                details := json_build_object(
                    'product_prop_id', NEW.id,
                    'price_before', OLD.price, 'price_after', NEW.price,
                    'color_before', OLD.color_name, 'color_after', NEW.color_name,
                    'color_hex_before', OLD.color_hex, 'color_hex_after', NEW.color_hex,
                    'currency_before', OLD.currency, 'currency_after', NEW.currency
                );
                INSERT INTO product_audit_events (
                    id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after,
                    status_before, status_after, actor_user_id, details, created_at
                ) VALUES (
                    gen_random_uuid(), parent_product.id, parent_product.name, parent_product.sku,
                    audit_type, OLD.quantity, NEW.quantity, OLD.price, NEW.price,
                    parent_product.status, parent_product.status, audit_actor, details, now()
                );
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """))
    await connection.execute(text("DROP TRIGGER IF EXISTS trg_catalogai_product_prop_audit ON product_props"))
    await connection.execute(text("""
        CREATE TRIGGER trg_catalogai_product_prop_audit
        AFTER INSERT OR UPDATE OF price, color_name, color_hex, currency
        ON product_props FOR EACH ROW EXECUTE FUNCTION catalogai_audit_product_prop_change();
    """))


async def upgrade_product_brand(connection: AsyncConnection) -> None:
    """Add an optional normalized brand field for catalog filtering/search."""
    await connection.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS brand VARCHAR(160)"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_products_brand ON products (brand)"))


async def upgrade_product_props(connection: AsyncConnection, default_currency: str = "EGP") -> None:
    """Upgrade single price/quantity/color products to one-to-many ProductProp batches.

    Existing product values are copied into one legacy batch per product. Existing
    merchant balances and movements are linked to that batch, preserving stock
    totals and historical rows. This migration is idempotent.
    """
    currency = (default_currency or "EGP").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        currency = "EGP"

    await connection.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS color_name VARCHAR(80)"))
    await connection.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS color_hex VARCHAR(7)"))

    await connection.execute(text(f"""
        CREATE TABLE IF NOT EXISTS product_props (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            product_id UUID NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            price NUMERIC(12,2) NOT NULL CHECK (price >= 0),
            quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
            color_name VARCHAR(80) NOT NULL,
            color_hex VARCHAR(7) NOT NULL CHECK (color_hex ~ '^#[0-9A-Fa-f]{{6}}$'),
            currency VARCHAR(3) NOT NULL DEFAULT '{currency}' CHECK (currency ~ '^[A-Z]{{3}}$'),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_product_props_product_id ON product_props(product_id)"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_product_props_product_created ON product_props(product_id, created_at, id)"))

    # Add nullable columns first for rolling upgrades of existing databases.
    await connection.execute(text("ALTER TABLE product_merchant_stocks ADD COLUMN IF NOT EXISTS product_prop_id UUID"))
    await connection.execute(text("ALTER TABLE stock_movements ADD COLUMN IF NOT EXISTS product_prop_id UUID"))

    # A product's pre-batch price/color/quantity becomes its first legacy batch.
    await connection.execute(text(f"""
        INSERT INTO product_props (
            id, product_id, price, quantity, color_name, color_hex, currency, created_at, updated_at
        )
        SELECT gen_random_uuid(), p.id, p.price, p.quantity,
               COALESCE(NULLIF(BTRIM(p.color_name), ''), 'Unknown'),
               COALESCE(p.color_hex, '#808080'), '{currency}',
               COALESCE(p.created_at, now()), COALESCE(p.updated_at, p.created_at, now())
        FROM products p
        WHERE NOT EXISTS (SELECT 1 FROM product_props pp WHERE pp.product_id = p.id)
    """))

    # Link old merchant balances and stock movements to the product's original
    # batch. The one-product-one-batch legacy state is preserved exactly.
    await connection.execute(text("""
        UPDATE product_merchant_stocks s
        SET product_prop_id = (
            SELECT pp.id FROM product_props pp
            WHERE pp.product_id = s.product_id
            ORDER BY pp.created_at ASC, pp.id ASC LIMIT 1
        )
        WHERE s.product_prop_id IS NULL
    """))
    await connection.execute(text("""
        UPDATE stock_movements sm
        SET product_prop_id = (
            SELECT pp.id FROM product_props pp
            WHERE pp.product_id = sm.product_id
            ORDER BY pp.created_at ASC, pp.id ASC LIMIT 1
        )
        WHERE sm.product_prop_id IS NULL
    """))

    # Keep the original aggregate quantity as the minimum opening balance.
    # If old merchant allocations already exist and exceed it, preserve the
    # larger allocated total. The merchant upgrade below places any remainder
    # into Legacy / Unassigned instead of silently discarding it.
    await connection.execute(text("""
        UPDATE product_props pp
        SET quantity = GREATEST(pp.quantity, COALESCE(totals.qty, 0)), updated_at = now()
        FROM (
            SELECT product_prop_id, SUM(quantity)::INTEGER AS qty
            FROM product_merchant_stocks
            WHERE product_prop_id IS NOT NULL
            GROUP BY product_prop_id
        ) totals
        WHERE pp.id = totals.product_prop_id
    """))
    await connection.execute(text("""
        UPDATE products p
        SET quantity = totals.qty
        FROM (
            SELECT product_id, SUM(quantity)::INTEGER AS qty
            FROM product_props GROUP BY product_id
        ) totals
        WHERE p.id = totals.product_id
    """))

    # Repair the old per-product/merchant uniqueness to allow the same product
    # and merchant to hold multiple price/color batches simultaneously.
    await connection.execute(text("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname='uq_product_merchant_stock' AND conrelid='product_merchant_stocks'::regclass) THEN
                ALTER TABLE product_merchant_stocks DROP CONSTRAINT uq_product_merchant_stock;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='uq_product_prop_merchant_stock' AND conrelid='product_merchant_stocks'::regclass) THEN
                ALTER TABLE product_merchant_stocks ADD CONSTRAINT uq_product_prop_merchant_stock UNIQUE (product_prop_id, merchant_id);
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_product_merchant_stocks_product_prop' AND conrelid='product_merchant_stocks'::regclass) THEN
                ALTER TABLE product_merchant_stocks ADD CONSTRAINT fk_product_merchant_stocks_product_prop
                    FOREIGN KEY (product_prop_id) REFERENCES product_props(id) ON DELETE CASCADE;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='fk_stock_movements_product_prop' AND conrelid='stock_movements'::regclass) THEN
                ALTER TABLE stock_movements ADD CONSTRAINT fk_stock_movements_product_prop
                    FOREIGN KEY (product_prop_id) REFERENCES product_props(id) ON DELETE CASCADE;
            END IF;
        END $$;
    """))
    await connection.execute(text("ALTER TABLE product_merchant_stocks ALTER COLUMN product_prop_id SET NOT NULL"))
    await connection.execute(text("ALTER TABLE stock_movements ALTER COLUMN product_prop_id SET NOT NULL"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_product_merchant_stocks_product_prop_id ON product_merchant_stocks(product_prop_id)"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_stock_movements_product_prop_id ON stock_movements(product_prop_id)"))



async def upgrade_merchants_and_product_colors(connection: AsyncConnection) -> None:
    """Add product color, merchant directory, per-merchant balances and stock ledger.

    Existing aggregate product quantities are preserved in a non-selectable
    Legacy / Unassigned merchant because their historical destination is unknown.
    """
    await connection.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS color_name VARCHAR(80)"))
    await connection.execute(text("ALTER TABLE products ADD COLUMN IF NOT EXISTS color_hex VARCHAR(7)"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_products_color_name ON products (color_name)"))
    await connection.execute(text("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_products_color_hex_format' AND conrelid = 'products'::regclass) THEN
                ALTER TABLE products ADD CONSTRAINT ck_products_color_hex_format
                CHECK (color_hex IS NULL OR color_hex ~ '^#[0-9A-Fa-f]{6}$');
            END IF;
        END $$;
    """))

    # Base.metadata.create_all creates the new merchant/stock tables before
    # this upgrade runs. Default rows are stable and idempotent by slug.
    await connection.execute(text("""
        INSERT INTO merchants (id, name, slug, merchant_type, is_active, is_system, created_at, updated_at)
        SELECT gen_random_uuid(), seed.name, seed.slug, seed.merchant_type, seed.is_active, seed.is_system, now(), now()
        FROM (VALUES
            ('Amazon Egypt', 'amazon-egypt', 'marketplace', TRUE, FALSE),
            ('Noon', 'noon', 'marketplace', TRUE, FALSE),
            ('Jumia', 'jumia', 'marketplace', TRUE, FALSE),
            ('Website', 'website', 'website', TRUE, FALSE),
            ('Legacy / Unassigned', 'legacy-unassigned', 'legacy', FALSE, TRUE)
        ) AS seed(name, slug, merchant_type, is_active, is_system)
        WHERE NOT EXISTS (SELECT 1 FROM merchants existing WHERE existing.slug = seed.slug)
    """))

    # Preserve any pre-batch stock that was not assigned to a known merchant.
    # Unlike the previous one-row migration, this runs per ProductProp so every
    # migrated batch retains its own price/color/currency identity.
    await connection.execute(text("""
        INSERT INTO product_merchant_stocks (
            id, product_id, product_prop_id, merchant_id, quantity, created_at, updated_at
        )
        SELECT gen_random_uuid(), pp.product_id, pp.id, m.id,
               GREATEST(pp.quantity - COALESCE(known.allocated, 0), 0), now(), now()
        FROM product_props pp
        CROSS JOIN merchants m
        LEFT JOIN LATERAL (
            SELECT SUM(s.quantity)::INTEGER AS allocated
            FROM product_merchant_stocks s
            WHERE s.product_prop_id = pp.id AND s.merchant_id <> m.id
        ) known ON TRUE
        WHERE m.slug = 'legacy-unassigned'
          AND GREATEST(pp.quantity - COALESCE(known.allocated, 0), 0) > 0
        ON CONFLICT (product_prop_id, merchant_id)
        DO UPDATE SET quantity = EXCLUDED.quantity, updated_at = now()
    """))
    await connection.execute(text("""
        INSERT INTO stock_movements (id, product_id, product_prop_id, merchant_id, quantity_delta, quantity_before, quantity_after, movement_type, note, actor_user_id, created_at)
        SELECT gen_random_uuid(), s.product_id, s.product_prop_id, s.merchant_id, s.quantity, 0, s.quantity,
               'migration_opening_balance', 'Legacy stock preserved; original merchant was not recorded.', NULL, now()
        FROM product_merchant_stocks s JOIN merchants m ON m.id = s.merchant_id
        WHERE m.slug = 'legacy-unassigned' AND s.quantity > 0
          AND NOT EXISTS (SELECT 1 FROM stock_movements mv WHERE mv.product_id = s.product_id AND mv.merchant_id = s.merchant_id AND mv.movement_type = 'migration_opening_balance')
    """))


async def upgrade_account_wide_sessions(connection: AsyncConnection) -> None:
    """Create the single active encrypted JWT row per account."""
    await connection.execute(text("""
        CREATE TABLE IF NOT EXISTS account_sessions (
            user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            session_id UUID NOT NULL UNIQUE,
            token_ciphertext TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            revoked_at TIMESTAMPTZ NULL
        )
    """))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_account_sessions_session_id ON account_sessions(session_id)"))
    await connection.execute(text("CREATE INDEX IF NOT EXISTS ix_account_sessions_expires_at ON account_sessions(expires_at)"))
