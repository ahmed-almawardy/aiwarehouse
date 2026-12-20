"""Optional physical measurements and variant attributes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ENUM

revision = "20261224_0033"
down_revision = "20261223_0032"
branch_labels = depends_on = None

PACKAGING = ENUM(*('Carton Box', 'Plastic Bag', 'Gift Box', 'Shrink Wrap', 'Other'), name="packaging_type", create_type=False)
FIELDS = ('product_length', 'product_width', 'product_height', 'product_weight', 'packaging_length', 'packaging_width', 'packaging_height', 'packaging_weight')


def upgrade():
    PACKAGING.create(op.get_bind(), checkfirst=True)
    units = op.create_table("measurement_units",
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("name", sa.String(40), primary_key=True),
        sa.CheckConstraint("kind IN ('length', 'weight')", name="ck_unit_kind"))
    op.bulk_insert(units, [dict(kind="length", name="cm"), dict(kind="length", name="meter"),
                           dict(kind="weight", name="grams"), dict(kind="weight", name="kilos")])
    for k in FIELDS:
        op.add_column("products", sa.Column(k, sa.Numeric(18, 6)))
        op.add_column("products", sa.Column(k + "_unit", sa.String(40)))
        op.create_check_constraint(f"ck_{k}_pair", "products", f"({k} IS NULL AND {k}_unit IS NULL) OR ({k} > 0 AND {k} IS NOT NULL AND {k}_unit IS NOT NULL AND btrim({k}_unit) <> '')")
    op.add_column("products", sa.Column("units_per_carton", sa.Integer()))
    op.create_check_constraint("ck_units_per_carton", "products", "units_per_carton > 0")
    op.add_column("products", sa.Column("packaging_type", PACKAGING))
    op.add_column("products", sa.Column("fragile", sa.Boolean()))
    for field in ("shape", "material"):
        op.add_column("product_props", sa.Column(field, sa.String(120)))


def downgrade():
    for field in ("shape", "material"):
        op.drop_column("product_props", field)
    for field in ("packaging_type", "units_per_carton", "fragile"):
        op.drop_column("products", field)
    for k in FIELDS:
        op.drop_column("products", k + "_unit")
        op.drop_column("products", k)
    op.drop_table("measurement_units")
    PACKAGING.drop(op.get_bind(), checkfirst=True)
