"""Install PostgreSQL audit triggers for product and product-batch changes.

PostgreSQL trigger functions are procedural database code and therefore remain
PostgreSQL DDL executed through Alembic. All table/column/index migrations use
SQLAlchemy/Alembic operations in other revisions.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261122_0004"
down_revision = "20261122_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Reinstall the product dashboard notification trigger here as well as in
    # revision 0002. Earlier released 0002 revisions had the function but did
    # not create this trigger, and databases already stamped at 0002 will not
    # replay that revision. CREATE OR REPLACE + DROP/CREATE keeps this safe on
    # both upgraded databases and fresh installs.
    op.execute(sa.text(r"""CREATE OR REPLACE FUNCTION aiwarehouse_notify_product_change()
        RETURNS TRIGGER AS $$
        DECLARE
            event_name VARCHAR(60);
            notification_title VARCHAR(180);
            notification_message TEXT;
            event_payload JSON;
        BEGIN
            IF current_setting('app.suppress_product_notifications', true) = 'on' THEN
                RETURN NEW;
            END IF;
            IF TG_OP = 'INSERT' THEN
                event_name := 'product.created';
                notification_title := 'New product added';
                notification_message := format('A new product was added: %s', NEW.name);
                event_payload := json_build_object('product_name', NEW.name, 'quantity', NEW.quantity,
                    'stock_status', CASE WHEN NEW.quantity > 0 THEN 'in_stock' ELSE 'sold_out' END);
            ELSIF TG_OP = 'UPDATE' AND NEW.quantity <> OLD.quantity THEN
                IF OLD.quantity > 0 AND NEW.quantity = 0 THEN
                    event_name := 'product.out_of_stock';
                    notification_title := 'Product is out of stock';
                    notification_message := format('%s has reached zero stock.', NEW.name);
                    event_payload := json_build_object('product_name', NEW.name, 'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity, 'stock_status', 'sold_out');
                ELSIF OLD.quantity = 0 AND NEW.quantity > 0 THEN
                    event_name := 'product.restocked';
                    notification_title := 'Product is back in stock';
                    notification_message := format('%s is back in stock with %s unit(s).', NEW.name, NEW.quantity);
                    event_payload := json_build_object('product_name', NEW.name, 'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity, 'stock_status', 'in_stock');
                ELSIF NEW.quantity < OLD.quantity THEN
                    event_name := 'product.sold';
                    notification_title := 'Product stock decreased';
                    notification_message := format('Stock for %s decreased by %s unit(s). Remaining: %s.',
                        NEW.name, OLD.quantity - NEW.quantity, NEW.quantity);
                    event_payload := json_build_object('product_name', NEW.name, 'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity, 'units_removed', OLD.quantity - NEW.quantity,
                        'stock_status', 'in_stock');
                ELSE
                    event_name := 'product.stock_increased';
                    notification_title := 'Product stock increased';
                    notification_message := format('Stock for %s increased by %s unit(s). Available: %s.',
                        NEW.name, NEW.quantity - OLD.quantity, NEW.quantity);
                    event_payload := json_build_object('product_name', NEW.name, 'quantity_before', OLD.quantity,
                        'quantity_after', NEW.quantity, 'units_added', NEW.quantity - OLD.quantity,
                        'stock_status', 'in_stock');
                END IF;
            ELSE
                RETURN NEW;
            END IF;
            INSERT INTO admin_notifications (id, recipient_user_id, event_type, title, message,
                resource_type, resource_id, payload, created_at)
            SELECT gen_random_uuid(), users.id, event_name, notification_title, notification_message,
                'product', NEW.id, event_payload, now()
            FROM users WHERE users.role IN ('admin', 'dev', 'moderator', 'normal');
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;"""))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_notifications ON products"))
    op.execute(sa.text(r"""CREATE TRIGGER trg_aiwarehouse_product_notifications
        AFTER INSERT OR UPDATE OF quantity ON products
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_notify_product_change();"""))
    op.execute(sa.text(r"""CREATE OR REPLACE FUNCTION aiwarehouse_audit_product_change()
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
        $$ LANGUAGE plpgsql;"""))
    op.execute(sa.text(r"""DROP TRIGGER IF EXISTS trg_aiwarehouse_product_audit ON products"""))
    op.execute(sa.text(r"""CREATE TRIGGER trg_aiwarehouse_product_audit
        AFTER INSERT OR UPDATE OR DELETE
        ON products FOR EACH ROW EXECUTE FUNCTION aiwarehouse_audit_product_change();"""))
    op.execute(sa.text(r"""CREATE OR REPLACE FUNCTION aiwarehouse_audit_product_prop_change()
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
        $$ LANGUAGE plpgsql;"""))
    op.execute(sa.text(r"""DROP TRIGGER IF EXISTS trg_aiwarehouse_product_prop_audit ON product_props"""))
    op.execute(sa.text(r"""CREATE TRIGGER trg_aiwarehouse_product_prop_audit
        AFTER INSERT OR UPDATE OF price, color_name, color_hex, currency
        ON product_props FOR EACH ROW EXECUTE FUNCTION aiwarehouse_audit_product_prop_change();"""))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_notifications ON products"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_notify_product_change()"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_prop_audit ON product_props"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_product_audit ON products"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_audit_product_prop_change()"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_audit_product_change()"))
