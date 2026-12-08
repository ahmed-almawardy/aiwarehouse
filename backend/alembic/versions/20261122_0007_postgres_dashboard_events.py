"""Publish committed catalog and account changes to dashboard WebSockets.

PostgreSQL LISTEN/NOTIFY provides push delivery across API workers and replicas.
The payload contains only a table name, operation and audience. FastAPI pushes
permission-checked snapshots and exposes live data reads/mutations through the
authenticated WebSocket RPC channel; binary transfers remain HTTP streams.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261122_0007"
down_revision = "20261122_0006"
branch_labels = None
depends_on = None


_EVENT_TABLES = (
    "users",
    "products",
    "product_props",
    "product_merchant_stocks",
    "merchants",
    "product_images",
    "product_barcodes",
    "stock_movements",
    "product_creation_requests",
)


def upgrade() -> None:
    op.execute(sa.text(r"""
        CREATE OR REPLACE FUNCTION aiwarehouse_publish_dashboard_event()
        RETURNS TRIGGER AS $$
        DECLARE
            event_audience TEXT;
        BEGIN
            IF TG_TABLE_NAME = 'users' THEN
                event_audience := 'admins';
            ELSE
                event_audience := 'dashboard';
            END IF;

            PERFORM pg_notify(
                'aiwarehouse_dashboard_events',
                json_build_object(
                    'entity', TG_TABLE_NAME,
                    'operation', TG_OP,
                    'audience', event_audience,
                    'committed_at', transaction_timestamp()
                )::text
            );
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
    """))

    # Statement-level triggers publish one lightweight event per SQL statement,
    # not one event per changed row. This avoids event storms for bulk updates.
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table_name in _EVENT_TABLES:
        if table_name not in existing_tables:
            continue
        trigger_name = f"trg_aiwarehouse_dashboard_event_{table_name}"
        op.execute(sa.text(f'DROP TRIGGER IF EXISTS "{trigger_name}" ON "{table_name}"'))
        op.execute(sa.text(
            f'CREATE TRIGGER "{trigger_name}" '
            f'AFTER INSERT OR UPDATE OR DELETE ON "{table_name}" '
            "FOR EACH STATEMENT EXECUTE FUNCTION aiwarehouse_publish_dashboard_event()"
        ))


def downgrade() -> None:
    existing_tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table_name in _EVENT_TABLES:
        if table_name not in existing_tables:
            continue
        trigger_name = f"trg_aiwarehouse_dashboard_event_{table_name}"
        op.execute(sa.text(f'DROP TRIGGER IF EXISTS "{trigger_name}" ON "{table_name}"'))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_publish_dashboard_event()"))
