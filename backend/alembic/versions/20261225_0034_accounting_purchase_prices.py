"""Accounting: the purchase price of a variant, typed by hand, from a month on."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261225_0034"
down_revision = "20261224_0033"
branch_labels = depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "accounting_purchase_prices",
        sa.Column("prop_id", UUID, sa.ForeignKey("product_props.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("starts_on", sa.Date(), primary_key=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column("updated_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("price >= 0", name="ck_accounting_purchase_prices_nonnegative"),
    )


def downgrade() -> None:
    op.drop_table("accounting_purchase_prices")
