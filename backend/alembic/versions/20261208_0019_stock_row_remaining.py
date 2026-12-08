"""Stock rows keep what is left of them (remaining_quantity); withdrawals can name the row they took from.

Backfill: what a variant holds now is credited to its newest positive rows first (older stock left first), so a
fully withdrawn or sold row starts at 0 and disappears from the Stock In and Stock Out pages.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261208_0019"
down_revision = "20261208_0018"
branch_labels = None
depends_on = None

# What each variant holds now is credited to its newest positive rows first.
BACKFILL = """
        WITH lots AS (
            SELECT r.id, r.quantity, p.quantity AS held,
                   SUM(r.quantity) OVER (PARTITION BY r.product_prop_id ORDER BY r.created_at DESC, r.id DESC) AS newer_and_this
            FROM stock_receipts r JOIN product_props p ON p.id = r.product_prop_id
            WHERE r.quantity > 0
        )
        UPDATE stock_receipts s
        SET remaining_quantity = GREATEST(0, LEAST(l.quantity, l.held - (l.newer_and_this - l.quantity)))
        FROM lots l WHERE s.id = l.id
"""


def upgrade() -> None:
    op.add_column("stock_receipts", sa.Column("remaining_quantity", sa.Integer(), nullable=False, server_default="0"))
    op.execute(BACKFILL)
    op.create_check_constraint(
        "ck_stock_receipts_remaining_range", "stock_receipts",
        "remaining_quantity >= 0 AND (remaining_quantity = 0 OR remaining_quantity <= quantity)",
    )
    op.create_index(
        "ix_stock_receipts_open", "stock_receipts", ["product_prop_id", "created_at"],
        postgresql_where=sa.text("remaining_quantity > 0"),
    )
    op.add_column("merchant_stock_movements", sa.Column("stock_receipt_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "merchant_stock_movements_stock_receipt_id_fkey", "merchant_stock_movements", "stock_receipts",
        ["stock_receipt_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_merchant_stock_movements_stock_receipt_id", "merchant_stock_movements", ["stock_receipt_id"])


def downgrade() -> None:
    op.drop_index("ix_merchant_stock_movements_stock_receipt_id", table_name="merchant_stock_movements")
    op.drop_constraint("merchant_stock_movements_stock_receipt_id_fkey", "merchant_stock_movements", type_="foreignkey")
    op.drop_column("merchant_stock_movements", "stock_receipt_id")
    op.drop_index("ix_stock_receipts_open", table_name="stock_receipts")
    op.drop_constraint("ck_stock_receipts_remaining_range", "stock_receipts", type_="check")
    op.drop_column("stock_receipts", "remaining_quantity")
