"""Rebuild product audit/notification triggers for the variant model.

Revision 0f1a5cedf60d dropped products.price, quantity, sku and colour (they now live on
product_props and prop_merchant_sku) but left the 0004 trigger functions in place. Those
functions read NEW.quantity / NEW.price / NEW.sku, so every INSERT/UPDATE/DELETE on
products, and every new variant, failed. The stock notification trigger was dropped and
never replaced.

After this revision:

* products  -> aiwarehouse_audit_product_change(): created / deleted / status / details events,
               plus the "New product added" notification.
* product_props -> aiwarehouse_track_product_prop_change(): variant created/updated events and
               product-level stock events (initial stock, restocked, out of stock, adjusted)
               computed from SUM(product_props.quantity), with the matching notifications.

PostgreSQL trigger functions are procedural code, so they stay as SQL executed through Alembic.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261208_0014"
down_revision = "0f1a5cedf60d"
branch_labels = None
depends_on = None

# Shared PL/pgSQL fragments.
_ACTOR = r"""
            actor_value := NULLIF(current_setting('app.actor_user_id', true), '');
            IF actor_value IS NOT NULL THEN
                BEGIN
                    audit_actor := actor_value::uuid;
                EXCEPTION WHEN invalid_text_representation THEN
                    audit_actor := NULL;
                END;
            END IF;"""

_NOTIFY = r"""
            IF notify_event IS NOT NULL AND current_setting('app.suppress_product_notifications', true) IS DISTINCT FROM 'on' THEN
                INSERT INTO admin_notifications (id, recipient_user_id, event_type, title, message,
                    resource_type, resource_id, payload, created_at)
                SELECT gen_random_uuid(), users.id, notify_event, notify_title, notify_message,
                    'product', product_ref, notify_payload, now()
                FROM users WHERE users.role IN ('admin', 'dev', 'moderator', 'normal');
            END IF;"""

PRODUCT_FUNCTION = r"""CREATE OR REPLACE FUNCTION aiwarehouse_audit_product_change()
        RETURNS TRIGGER AS $$
        DECLARE
            audit_actor UUID;
            actor_value TEXT;
            product_ref UUID;
            product_sku VARCHAR(100);
            notify_event VARCHAR(60);
            notify_title VARCHAR(180);
            notify_message TEXT;
            notify_payload JSON;
        BEGIN""" + _ACTOR + r"""
            IF TG_OP = 'DELETE' THEN
                INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                    actor_user_id, details, created_at)
                VALUES (gen_random_uuid(), NULL, OLD.name, NULL, 'product.deleted', NULL, NULL, NULL, NULL,
                    OLD.status, NULL, audit_actor,
                    json_build_object('operation', 'delete', 'deleted_product_id', OLD.id), now());
                RETURN OLD;
            END IF;

            product_ref := NEW.id;
            SELECT min(sku) INTO product_sku FROM prop_merchant_sku WHERE product_id = NEW.id;
            IF TG_OP = 'INSERT' THEN
                INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                    actor_user_id, details, created_at)
                VALUES (gen_random_uuid(), NEW.id, NEW.name, product_sku, 'product.created', NULL, 0, NULL, NULL,
                    NULL, NEW.status, audit_actor, json_build_object('operation', 'insert'), now());
                notify_event := 'product.created';
                notify_title := 'New product added';
                notify_message := format('A new product was added: %s', NEW.name);
                notify_payload := json_build_object('product_name', NEW.name, 'quantity', 0, 'stock_status', 'sold_out');""" + _NOTIFY + r"""
                RETURN NEW;
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                    actor_user_id, details, created_at)
                VALUES (gen_random_uuid(), NEW.id, NEW.name, product_sku, 'product.status_changed', NULL, NULL,
                    NULL, NULL, OLD.status, NEW.status, audit_actor,
                    json_build_object('status_before', OLD.status, 'status_after', NEW.status), now());
            END IF;
            IF NEW.name IS DISTINCT FROM OLD.name
               OR NEW.description IS DISTINCT FROM OLD.description
               OR NEW.brand IS DISTINCT FROM OLD.brand THEN
                INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                    actor_user_id, details, created_at)
                VALUES (gen_random_uuid(), NEW.id, NEW.name, product_sku, 'product.details_changed', NULL, NULL,
                    NULL, NULL, OLD.status, NEW.status, audit_actor,
                    json_build_object('name_before', OLD.name, 'name_after', NEW.name,
                        'description_changed', NEW.description IS DISTINCT FROM OLD.description,
                        'brand_before', OLD.brand, 'brand_after', NEW.brand), now());
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;"""

PROP_FUNCTION = r"""CREATE OR REPLACE FUNCTION aiwarehouse_track_product_prop_change()
        RETURNS TRIGGER AS $$
        DECLARE
            audit_actor UUID;
            actor_value TEXT;
            row_ref product_props%ROWTYPE;
            parent_product products%ROWTYPE;
            product_ref UUID;
            product_sku VARCHAR(100);
            quantity_change INTEGER;
            total_after INTEGER;
            total_before INTEGER;
            stock_event VARCHAR(60);
            notify_event VARCHAR(60);
            notify_title VARCHAR(180);
            notify_message TEXT;
            notify_payload JSON;
        BEGIN""" + _ACTOR + r"""
            IF TG_OP = 'DELETE' THEN row_ref := OLD; ELSE row_ref := NEW; END IF;
            -- A product being deleted cascades to its variants: its row is already gone, record nothing.
            SELECT * INTO parent_product FROM products WHERE id = row_ref.product_id;
            IF NOT FOUND THEN
                RETURN row_ref;
            END IF;
            product_ref := parent_product.id;
            SELECT min(sku) INTO product_sku FROM prop_merchant_sku WHERE product_id = parent_product.id;

            IF TG_OP = 'INSERT' THEN
                INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                    actor_user_id, details, created_at)
                VALUES (gen_random_uuid(), parent_product.id, parent_product.name, product_sku, 'product.batch_created',
                    NULL, NEW.quantity, NULL, NEW.price, parent_product.status, parent_product.status, audit_actor,
                    json_build_object('product_prop_id', NEW.id, 'price', NEW.price, 'quantity', NEW.quantity,
                        'color_name', NEW.color_name, 'color_hex', NEW.color_hex, 'currency', NEW.currency,
                        'fifo_position', 'created_at_ascending'), now());
            ELSIF TG_OP = 'UPDATE' AND (NEW.price IS DISTINCT FROM OLD.price
                   OR NEW.color_name IS DISTINCT FROM OLD.color_name
                   OR NEW.color_hex IS DISTINCT FROM OLD.color_hex
                   OR NEW.currency IS DISTINCT FROM OLD.currency) THEN
                INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                    quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                    actor_user_id, details, created_at)
                VALUES (gen_random_uuid(), parent_product.id, parent_product.name, product_sku, 'product.batch_updated',
                    OLD.quantity, NEW.quantity, OLD.price, NEW.price, parent_product.status, parent_product.status,
                    audit_actor, json_build_object('product_prop_id', NEW.id,
                        'price_before', OLD.price, 'price_after', NEW.price,
                        'color_before', OLD.color_name, 'color_after', NEW.color_name,
                        'color_hex_before', OLD.color_hex, 'color_hex_after', NEW.color_hex,
                        'currency_before', OLD.currency, 'currency_after', NEW.currency), now());
            END IF;

            quantity_change := CASE TG_OP
                WHEN 'INSERT' THEN COALESCE(NEW.quantity, 0)
                WHEN 'DELETE' THEN -COALESCE(OLD.quantity, 0)
                ELSE COALESCE(NEW.quantity, 0) - COALESCE(OLD.quantity, 0) END;
            IF quantity_change = 0 THEN
                RETURN row_ref;
            END IF;
            -- AFTER ROW: the SUM already includes this change.
            SELECT COALESCE(SUM(quantity), 0) INTO total_after FROM product_props WHERE product_id = parent_product.id;
            total_before := total_after - quantity_change;

            IF total_before = 0 AND total_after > 0 THEN
                -- The very first stock of a product is its initial stock; later 0 -> N is a restock.
                IF EXISTS (SELECT 1 FROM product_audit_events WHERE product_id = parent_product.id
                           AND event_type IN ('product.in_stock', 'product.restocked', 'product.out_of_stock', 'product.stock_adjusted')) THEN
                    stock_event := 'product.restocked';
                    notify_event := 'product.restocked';
                    notify_title := 'Product is back in stock';
                    notify_message := format('%s is back in stock with %s unit(s).', parent_product.name, total_after);
                ELSE
                    stock_event := 'product.in_stock';  -- covered by the "New product added" notification
                END IF;
            ELSIF total_before > 0 AND total_after = 0 THEN
                stock_event := 'product.out_of_stock';
                notify_event := 'product.out_of_stock';
                notify_title := 'Product is out of stock';
                notify_message := format('%s has reached zero stock.', parent_product.name);
            ELSE
                stock_event := 'product.stock_adjusted';
                IF quantity_change < 0 THEN
                    notify_event := 'product.sold';
                    notify_title := 'Product stock decreased';
                    notify_message := format('Stock for %s decreased by %s unit(s). Remaining: %s.',
                        parent_product.name, -quantity_change, total_after);
                ELSE
                    notify_event := 'product.stock_increased';
                    notify_title := 'Product stock increased';
                    notify_message := format('Stock for %s increased by %s unit(s). Available: %s.',
                        parent_product.name, quantity_change, total_after);
                END IF;
            END IF;

            INSERT INTO product_audit_events (id, product_id, product_name, sku, event_type,
                quantity_before, quantity_after, price_before, price_after, status_before, status_after,
                actor_user_id, details, created_at)
            VALUES (gen_random_uuid(), parent_product.id, parent_product.name, product_sku, stock_event,
                total_before, total_after, NULL, NULL, parent_product.status, parent_product.status, audit_actor,
                json_build_object('product_prop_id', row_ref.id, 'quantity_delta', quantity_change), now());
            notify_payload := json_build_object('product_name', parent_product.name, 'quantity_before', total_before,
                'quantity_after', total_after,
                'units_added', GREATEST(quantity_change, 0), 'units_removed', GREATEST(-quantity_change, 0),
                'stock_status', CASE WHEN total_after > 0 THEN 'in_stock' ELSE 'sold_out' END);""" + _NOTIFY + r"""
            RETURN row_ref;
        END;
        $$ LANGUAGE plpgsql;"""


def upgrade() -> None:
    # Older databases created sale_price as an unbounded NUMERIC; match the model (money, 2 decimals).
    op.alter_column("product_merchant_stocks", "sale_price", existing_type=sa.Numeric(),
                    type_=sa.Numeric(12, 2), existing_nullable=False, postgresql_using="round(sale_price, 2)")
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_notifications ON products"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_audit ON products"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_prop_audit ON product_props"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_notify_product_change()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_audit_product_prop_change()"))
    op.execute(sa.text(PRODUCT_FUNCTION))
    op.execute(sa.text(PROP_FUNCTION))
    op.execute(sa.text(r"""CREATE TRIGGER trg_aiwarehouse_product_audit
        AFTER INSERT OR UPDATE OR DELETE ON products
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_audit_product_change();"""))
    op.execute(sa.text(r"""CREATE TRIGGER trg_aiwarehouse_product_prop_tracking
        AFTER INSERT OR DELETE OR UPDATE OF quantity, price, color_name, color_hex, currency ON product_props
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_track_product_prop_change();"""))


def downgrade() -> None:
    # The pre-0014 functions read columns that no longer exist at 0f1a5cedf60d, so they are not restored.
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_prop_tracking ON product_props"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_audit ON products"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_track_product_prop_change()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_audit_product_change()"))
