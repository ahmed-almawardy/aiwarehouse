"""Indexes for the product list ordering and the dashboard analytics date range."""
from alembic import op

revision = "20261204_0012"
down_revision = "20261203_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_products_created_id", "products", ["created_at", "id"])
    op.create_index("ix_stock_movements_created_at", "stock_movements", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_stock_movements_created_at", table_name="stock_movements")
    op.drop_index("ix_products_created_id", table_name="products")
