"""A stock-in's unit price may be negative (a credit); every other price stays 0 or more."""
from alembic import op

revision = "20261215_0027"
down_revision = "20261215_0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_stock_receipts_price_nonnegative", "stock_receipts", type_="check")


def downgrade() -> None:
    op.execute("UPDATE stock_receipts SET unit_price = 0 WHERE unit_price < 0")
    op.create_check_constraint("ck_stock_receipts_price_nonnegative", "stock_receipts", "unit_price >= 0")
