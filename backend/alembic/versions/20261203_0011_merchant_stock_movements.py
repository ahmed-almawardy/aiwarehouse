"""Withdrawal ledger: batches sent out of inventory to a merchant."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261203_0011"
down_revision = "38e967db297e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "merchant_stock_movements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("stock_movement_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("product_prop_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product_props.id", ondelete="SET NULL"), nullable=True),
        sa.Column("merchant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("movement_type", sa.String(40), nullable=False, server_default="withdrawal"),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("product_sku", sa.String(100), nullable=True),
        sa.Column("color_name", sa.String(80), nullable=True),
        sa.Column("color_hex", sa.String(7), nullable=True),
        sa.Column("batch_quantity_before", sa.Integer(), nullable=False),
        sa.Column("batch_quantity_after", sa.Integer(), nullable=False),
        sa.Column("product_quantity_before", sa.Integer(), nullable=False),
        sa.Column("product_quantity_after", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_merchant_stock_movements_quantity_positive"),
    )
    for column in ("stock_movement_id", "product_id", "product_prop_id", "merchant_id", "actor_user_id", "created_at"):
        op.create_index(f"ix_merchant_stock_movements_{column}", "merchant_stock_movements", [column])
    op.create_index("ix_merchant_stock_movements_merchant_created", "merchant_stock_movements", ["merchant_id", "created_at"])


def downgrade() -> None:
    op.drop_table("merchant_stock_movements")
