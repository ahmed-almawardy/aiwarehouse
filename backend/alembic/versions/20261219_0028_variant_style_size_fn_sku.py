"""Optional variant style and size, and an optional FN SKU (Amazon's fulfilment code) on products and variants."""
import sqlalchemy as sa

from alembic import op

revision = "20261219_0028"
down_revision = "20261215_0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_props", sa.Column("style", sa.String(80), nullable=True))
    op.add_column("product_props", sa.Column("size", sa.String(40), nullable=True))
    op.add_column("product_props", sa.Column("fn_sku", sa.String(40), nullable=True))
    op.add_column("products", sa.Column("fn_sku", sa.String(40), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "fn_sku")
    op.drop_column("product_props", "fn_sku")
    op.drop_column("product_props", "size")
    op.drop_column("product_props", "style")
