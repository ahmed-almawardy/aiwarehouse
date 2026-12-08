"""Add product_merchant_stocks.sale_price (the merchant's unit price for a batch).

Revision ID: 839356f996d9
Revises: 20261122_0009
Create Date: 2026-11-27 18:57:18.891962

Existing balances get their batch price, so the column can be NOT NULL on populated databases.
"""
from alembic import op
import sqlalchemy as sa

revision = '839356f996d9'
down_revision = '20261122_0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('product_merchant_stocks', sa.Column("sale_price", sa.Numeric(12, 2), nullable=True))
    op.execute(sa.text(
        """
        UPDATE product_merchant_stocks AS stock
        SET sale_price = prop.price
        FROM product_props AS prop
        WHERE prop.id = stock.product_prop_id
        """
    ))
    missing = op.get_bind().scalar(sa.text("SELECT count(*) FROM product_merchant_stocks WHERE sale_price IS NULL"))
    if missing:
        raise RuntimeError(f"Cannot migrate sale_price: {missing} merchant balance row(s) have no batch price to copy.")
    op.alter_column('product_merchant_stocks', 'sale_price', existing_type=sa.Numeric(12, 2), nullable=False)


def downgrade() -> None:
    op.drop_column('product_merchant_stocks', 'sale_price')
