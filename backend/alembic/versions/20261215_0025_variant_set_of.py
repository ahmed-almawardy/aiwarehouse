"""Variants get an optional "Set of" (how many pieces one unit holds): a positive whole number, or empty."""
from alembic import op
import sqlalchemy as sa

revision = "20261215_0025"
down_revision = "20261215_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_props", sa.Column("set_of", sa.Integer(), nullable=True))
    op.create_check_constraint("ck_product_props_set_of_positive", "product_props", "set_of IS NULL OR set_of > 0")


def downgrade() -> None:
    op.drop_constraint("ck_product_props_set_of_positive", "product_props", type_="check")
    op.drop_column("product_props", "set_of")
