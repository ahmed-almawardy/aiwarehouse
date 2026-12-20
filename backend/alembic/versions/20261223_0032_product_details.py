"""Optional product details, with one subcategory list per existing category."""
from alembic import op
import sqlalchemy as sa

revision = "20261223_0032"
down_revision = "20261222_0031"
branch_labels = None
depends_on = None


# Extend the existing details event instead of emitting duplicate events for one edit.
# Keep the pre-existing audit body (and notification suppression logic) intact.
_AUDIT_FIELDS = ("name_ar", "category", "fn_sku", "manufacturer_id", "subcategory_id", "finish_type", "country_of_origin")


def _audit_fields(*, add: bool) -> None:
    bind = op.get_bind()
    definition = bind.scalar(sa.text("SELECT pg_get_functiondef('aiwarehouse_audit_product_change()'::regprocedure)"))
    condition = "NEW.brand IS DISTINCT FROM OLD.brand"
    payload = "'brand_before', OLD.brand, 'brand_after', NEW.brand"
    for original, expanded in (
        (condition, condition + "".join(f" OR NEW.{field} IS DISTINCT FROM OLD.{field}" for field in _AUDIT_FIELDS)),
        (payload, payload + "".join(f", '{field}_before', OLD.{field}, '{field}_after', NEW.{field}" for field in _AUDIT_FIELDS)),
    ):
        old, new = (original, expanded) if add else (expanded, original)
        if old not in definition:
            raise RuntimeError("Unexpected product audit function definition")
        definition = definition.replace(old, new, 1)
    bind.exec_driver_sql(definition)


def upgrade() -> None:
    op.create_table(
        "manufacturers",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.CheckConstraint("trim(name) <> ''", name="ck_manufacturers_name"),
    )
    op.create_index("uq_manufacturers_name", "manufacturers", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "subcategories",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("category", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.CheckConstraint("trim(name) <> '' AND trim(category) <> ''", name="ck_subcategories_names"),
        sa.UniqueConstraint("id", "category", name="uq_subcategories_id_category"),
    )
    op.create_index("uq_subcategories_name", "subcategories", ["category", sa.text("lower(name)")], unique=True)
    op.add_column("products", sa.Column("manufacturer_id", sa.UUID()))
    op.add_column("products", sa.Column("subcategory_id", sa.UUID()))
    op.add_column("products", sa.Column("finish_type", sa.String(160)))
    op.add_column("products", sa.Column("country_of_origin", sa.String(2)))
    op.create_index("ix_products_manufacturer_id", "products", ["manufacturer_id"])
    op.create_index("ix_products_subcategory_id", "products", ["subcategory_id"])
    op.create_foreign_key("fk_products_manufacturer", "products", "manufacturers", ["manufacturer_id"], ["id"])
    op.create_foreign_key("fk_products_subcategory", "products", "subcategories",
                          ["subcategory_id", "category"], ["id", "category"])

    _audit_fields(add=True)

    # An option is available even for legacy, imported and directly inserted categories.
    # No product is assigned a subcategory automatically.
    op.execute("""
        INSERT INTO subcategories (id, category, name)
        SELECT gen_random_uuid(), category, 'General'
        FROM (SELECT category FROM products UNION SELECT 'Other') AS categories
    """)
    op.execute("""
        CREATE FUNCTION ensure_general_subcategory() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO subcategories (id, category, name) VALUES (gen_random_uuid(), NEW.category, 'General')
            ON CONFLICT DO NOTHING;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER product_category_options AFTER INSERT OR UPDATE OF category ON products
        FOR EACH ROW EXECUTE FUNCTION ensure_general_subcategory()
    """)


def downgrade() -> None:
    _audit_fields(add=False)
    op.execute("DROP TRIGGER product_category_options ON products")
    op.execute("DROP FUNCTION ensure_general_subcategory()")
    op.drop_constraint("fk_products_subcategory", "products", type_="foreignkey")
    op.drop_constraint("fk_products_manufacturer", "products", type_="foreignkey")
    for column in ("manufacturer_id", "subcategory_id", "finish_type", "country_of_origin"):
        op.drop_column("products", column)
    op.drop_table("subcategories")
    op.drop_table("manufacturers")
