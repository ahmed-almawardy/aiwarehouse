"""Features (four short texts and "assembly required") and attributes (a name every product shares, and this product's value)."""
from alembic import op
import sqlalchemy as sa

revision = "20261227_0036"
down_revision = "20261226_0035"
branch_labels = depends_on = None

TEXTS = ("recommended_use", "special_features", "included_components", "care_instructions")
FEATURES = (*TEXTS, "assembly_required")

# The product audit function records an edited feature like the other details. Attributes are rows of their own table: the
# API sets this flag in the transaction that edits them, and writes the product's row too.
FLAG = "current_setting('app.product_attributes_changed', true) IS NOT DISTINCT FROM 'on'"
TEST = "NEW.country_of_origin IS DISTINCT FROM OLD.country_of_origin"
VALUES = "'country_of_origin_after', NEW.country_of_origin"
WITH_FEATURES = (
    (TEST, TEST + "".join(f" OR NEW.{field} IS DISTINCT FROM OLD.{field}" for field in FEATURES) + f" OR {FLAG}"),
    (VALUES, VALUES + "".join(f", '{field}_before', OLD.{field}, '{field}_after', NEW.{field}" for field in FEATURES)
     + f", 'attributes_changed', {FLAG}"),
)


def _audit(replacements) -> None:
    """Re-create the audit function with each ``old`` replaced by its ``new`` (the rest of it stays as it is)."""
    bind = op.get_bind()
    definition = bind.scalar(sa.text("SELECT pg_get_functiondef('aiwarehouse_audit_product_change()'::regprocedure)"))
    for old, new in replacements:
        if definition.count(old) != 1:
            raise RuntimeError("Unexpected product audit function definition")
        definition = definition.replace(old, new)
    bind.exec_driver_sql(definition)


def upgrade() -> None:
    for field in TEXTS:
        op.add_column("products", sa.Column(field, sa.String(100)))
    op.add_column("products", sa.Column("assembly_required", sa.Boolean()))
    op.create_table(
        "attributes",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.CheckConstraint("trim(name) <> ''", name="ck_attributes_name"),
    )
    op.create_index("uq_attributes_name", "attributes", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "product_attributes",
        sa.Column("product_id", sa.UUID(), sa.ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("attribute_id", sa.UUID(), sa.ForeignKey("attributes.id"), primary_key=True),
        sa.Column("value", sa.String(255), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("trim(value) <> ''", name="ck_product_attributes_value"),
    )
    op.create_index("ix_product_attributes_attribute_id", "product_attributes", ["attribute_id"])
    _audit(WITH_FEATURES)


def downgrade() -> None:
    _audit([(new, old) for old, new in WITH_FEATURES])
    op.drop_table("product_attributes")
    op.drop_table("attributes")
    for field in FEATURES:
        op.drop_column("products", field)
