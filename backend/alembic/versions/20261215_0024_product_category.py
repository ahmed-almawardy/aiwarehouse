"""Products get a category (required). Every product that existed before is put under "Other"."""
from alembic import op
import sqlalchemy as sa

revision = "20261215_0024"
down_revision = "20261212_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("category", sa.String(length=80), nullable=False, server_default="Other"))
    op.execute("UPDATE products SET category = 'Other' WHERE category IS NULL OR trim(category) = ''")
    op.create_check_constraint("ck_products_category_not_blank", "products", "trim(category) <> ''")
    op.create_index("ix_products_category", "products", ["category"])


def downgrade() -> None:
    op.drop_index("ix_products_category", table_name="products")
    op.drop_constraint("ck_products_category_not_blank", "products", type_="check")
    op.drop_column("products", "category")
