"""A variant's label: what tells it apart besides its colour, style and size ("2" of a store's "Number of Items")."""
import sqlalchemy as sa

from alembic import op

revision = "20261222_0031"
down_revision = "20261221_0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_props", sa.Column("label", sa.String(80), nullable=True))


def downgrade() -> None:
    op.drop_column("product_props", "label")
