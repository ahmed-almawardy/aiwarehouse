"""Stock-in ledger (Received from merchants).

Adds ``stock_receipts`` and back-fills one ``initial`` row per existing variant that holds or held stock:
its quantity is the current balance plus every unit withdrawn since, attributed to the variant's first
merchant SKU and to whoever created the variant (its first ``product.batch_created`` audit event).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261208_0015"
down_revision = "20261208_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "stock_receipts",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("product_id", uuid, sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("product_prop_id", uuid, sa.ForeignKey("product_props.id", ondelete="SET NULL"), nullable=True),
        sa.Column("merchant_id", uuid, sa.ForeignKey("merchants.id", ondelete="SET NULL"), nullable=True),
        sa.Column("receipt_type", sa.String(20), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("merchant_name", sa.String(160), nullable=True),
        sa.Column("sku", sa.String(100), nullable=True),
        sa.Column("color_name", sa.String(80), nullable=True),
        sa.Column("color_hex", sa.String(7), nullable=True),
        sa.Column("variant_quantity_before", sa.Integer(), nullable=False),
        sa.Column("variant_quantity_after", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("actor_user_id", uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity <> 0", name="ck_stock_receipts_nonzero_quantity"),
        sa.CheckConstraint("unit_price >= 0", name="ck_stock_receipts_price_nonnegative"),
        sa.CheckConstraint("receipt_type IN ('initial', 'stock_in', 'adjustment')", name="ck_stock_receipts_type_allowed"),
    )
    op.create_index("ix_stock_receipts_product_id", "stock_receipts", ["product_id"])
    op.create_index("ix_stock_receipts_merchant_id", "stock_receipts", ["merchant_id"])
    op.create_index("ix_stock_receipts_actor_user_id", "stock_receipts", ["actor_user_id"])
    op.create_index("ix_stock_receipts_created_id", "stock_receipts", ["created_at", "id"])
    op.create_index("ix_stock_receipts_prop_created", "stock_receipts", ["product_prop_id", "created_at"])

    op.execute(r"""
        INSERT INTO stock_receipts (id, product_id, product_prop_id, merchant_id, receipt_type, quantity, unit_price, currency,
                                    product_name, merchant_name, sku, color_name, color_hex,
                                    variant_quantity_before, variant_quantity_after, actor_user_id, created_at)
        SELECT gen_random_uuid(), p.id, pp.id, first_sku.merchant_id, 'initial', received.quantity, pp.price, pp.currency,
               p.name, m.name, first_sku.sku, pp.color_name, pp.color_hex, 0, received.quantity, creator.actor_user_id, pp.created_at
        FROM product_props pp
        JOIN products p ON p.id = pp.product_id
        CROSS JOIN LATERAL (
            SELECT pp.quantity + COALESCE((SELECT SUM(w.quantity) FROM merchant_stock_movements w WHERE w.product_prop_id = pp.id), 0) AS quantity
        ) received
        LEFT JOIN LATERAL (
            SELECT s.merchant_id, s.sku FROM prop_merchant_sku s WHERE s.prop_id = pp.id ORDER BY s.created_at, s.id LIMIT 1
        ) first_sku ON true
        LEFT JOIN merchants m ON m.id = first_sku.merchant_id
        LEFT JOIN LATERAL (
            SELECT e.actor_user_id FROM product_audit_events e
            WHERE e.event_type = 'product.batch_created' AND e.details ->> 'product_prop_id' = pp.id::text
            ORDER BY e.created_at LIMIT 1
        ) creator ON true
        WHERE received.quantity > 0
    """)


def downgrade() -> None:
    op.drop_table("stock_receipts")
