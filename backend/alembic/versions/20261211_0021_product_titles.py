"""Products get an Arabic title (name_ar) next to their English title (name).

Descriptions need no column: the Arabic and English descriptions of a product or a variant are stored together in
`description`, in the canonical bilingual format of app/services/product_descriptions.py.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261211_0021"
down_revision = "20261210_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("name_ar", sa.String(length=255), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "name_ar")
