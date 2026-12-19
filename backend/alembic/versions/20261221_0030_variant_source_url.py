"""A variant's page in the store it was imported from (Add store): kept to open the original product."""
import sqlalchemy as sa

from alembic import op

revision = "20261221_0030"
down_revision = "20261220_0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_props", sa.Column("source_url", sa.String(1000), nullable=True))


def downgrade() -> None:
    op.drop_column("product_props", "source_url")
