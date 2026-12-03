"""Persist descriptions and optional photos on individual product batches."""
from alembic import op
import sqlalchemy as sa

revision = "20261201_0010"
down_revision = "839356f996d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_props", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("product_props", sa.Column("photo_path", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("product_props", "photo_path")
    op.drop_column("product_props", "description")
