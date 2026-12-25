"""Categories in a table of their own: products and subcategories keep the category's id, not its name.

Every category in use becomes one row (spellings that differ only in capitals become the one most products use), and every
subcategory and product is pointed at it. "Other" always has the same id: it is the default of a product without a category.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261228_0037"
down_revision = "20261227_0036"
branch_labels = depends_on = None

OTHER = "00000000-0000-4000-8000-000000000001"

# The product history keeps writing the category's name (as before), and its id too.
CHANGED = ("NEW.category IS DISTINCT FROM OLD.category", "NEW.category_id IS DISTINCT FROM OLD.category_id")
HISTORY = (
    "'category_before', OLD.category, 'category_after', NEW.category,",
    "'category_before', (SELECT name FROM categories WHERE id = OLD.category_id), "
    "'category_after', (SELECT name FROM categories WHERE id = NEW.category_id), "
    "'category_id_before', OLD.category_id, 'category_id_after', NEW.category_id,",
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
    op.create_table(
        "categories",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.CheckConstraint("trim(name) <> ''", name="ck_categories_name"),
    )
    op.create_index("uq_categories_name", "categories", [sa.text("lower(name)")], unique=True)
    op.execute(f"INSERT INTO categories (id, name) VALUES ('{OTHER}', 'Other')")
    op.execute("""
        INSERT INTO categories (id, name)
        SELECT gen_random_uuid(), name FROM (
            SELECT DISTINCT ON (lower(name)) name FROM (
                SELECT category AS name, count(*) AS uses FROM products GROUP BY category
                UNION ALL SELECT DISTINCT category, 0 FROM subcategories
            ) AS spelled WHERE lower(name) <> 'other' ORDER BY lower(name), uses DESC, name
        ) AS names
    """)

    # The rows are only pointed at their category: nothing a person did, so nothing for the history or the live pages.
    op.execute("ALTER TABLE products DISABLE TRIGGER USER")
    op.drop_constraint("fk_products_subcategory", "products", type_="foreignkey")
    for table in ("subcategories", "products"):
        op.add_column(table, sa.Column("category_id", sa.UUID()))
        op.execute(f"UPDATE {table} SET category_id = categories.id FROM categories WHERE lower(categories.name) = lower({table}.category)")
    # "Boxes" under "Kitchen" and under "kitchen" is one subcategory now.
    op.execute("""
        CREATE TEMPORARY TABLE merged_subcategories ON COMMIT DROP AS
        SELECT id, kept FROM (
            SELECT id, first_value(id) OVER (PARTITION BY category_id, lower(name) ORDER BY id) AS kept FROM subcategories
        ) AS every WHERE id <> kept
    """)
    op.execute("UPDATE products SET subcategory_id = kept FROM merged_subcategories AS merged WHERE products.subcategory_id = merged.id")
    op.execute("DELETE FROM subcategories USING merged_subcategories AS merged WHERE subcategories.id = merged.id")
    op.execute("ALTER TABLE products ENABLE TRIGGER USER")
    op.execute("DROP TABLE merged_subcategories")

    # Every category has a "General" subcategory from the start (before: from its first product).
    op.execute("DROP TRIGGER product_category_options ON products")
    op.execute("""
        CREATE OR REPLACE FUNCTION ensure_general_subcategory() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO subcategories (id, category_id, name) VALUES (gen_random_uuid(), NEW.id, 'General')
            ON CONFLICT DO NOTHING;
            RETURN NEW;
        END $$
    """)
    op.execute("CREATE TRIGGER category_options AFTER INSERT ON categories FOR EACH ROW EXECUTE FUNCTION ensure_general_subcategory()")
    _audit((CHANGED, HISTORY))

    op.drop_index("uq_subcategories_name", table_name="subcategories")
    op.drop_constraint("uq_subcategories_id_category", "subcategories", type_="unique")
    op.drop_constraint("ck_subcategories_names", "subcategories", type_="check")
    op.drop_column("subcategories", "category")
    op.alter_column("subcategories", "category_id", nullable=False)
    op.create_check_constraint("ck_subcategories_name", "subcategories", "trim(name) <> ''")
    op.create_foreign_key("fk_subcategories_category", "subcategories", "categories", ["category_id"], ["id"])
    op.create_unique_constraint("uq_subcategories_id_category", "subcategories", ["id", "category_id"])
    op.create_index("uq_subcategories_name", "subcategories", ["category_id", sa.text("lower(name)")], unique=True)
    op.execute("""
        INSERT INTO subcategories (id, category_id, name) SELECT gen_random_uuid(), id, 'General' FROM categories
        ON CONFLICT DO NOTHING
    """)

    op.drop_index("ix_products_category", table_name="products")
    op.drop_constraint("ck_products_category_not_blank", "products", type_="check")
    op.drop_column("products", "category")
    op.alter_column("products", "category_id", nullable=False, server_default=sa.text(f"'{OTHER}'"))
    op.create_index("ix_products_category_id", "products", ["category_id"])
    op.create_foreign_key("fk_products_category", "products", "categories", ["category_id"], ["id"])
    # The database itself refuses a subcategory of another category.
    op.create_foreign_key("fk_products_subcategory", "products", "subcategories", ["subcategory_id", "category_id"], ["id", "category_id"])


def downgrade() -> None:
    op.execute("ALTER TABLE products DISABLE TRIGGER USER")
    op.execute("DROP TRIGGER category_options ON categories")
    op.drop_constraint("fk_products_subcategory", "products", type_="foreignkey")
    op.drop_constraint("fk_products_category", "products", type_="foreignkey")
    op.drop_index("uq_subcategories_name", table_name="subcategories")
    op.drop_constraint("uq_subcategories_id_category", "subcategories", type_="unique")
    op.drop_constraint("fk_subcategories_category", "subcategories", type_="foreignkey")
    op.drop_constraint("ck_subcategories_name", "subcategories", type_="check")
    op.add_column("products", sa.Column("category", sa.String(80), server_default="Other"))
    op.add_column("subcategories", sa.Column("category", sa.String(80)))
    for table in ("products", "subcategories"):
        op.execute(f"UPDATE {table} SET category = categories.name FROM categories WHERE categories.id = {table}.category_id")
        op.alter_column(table, "category", nullable=False)
    op.execute("ALTER TABLE products ENABLE TRIGGER USER")
    _audit(tuple((new, old) for old, new in (CHANGED, HISTORY)))
    op.drop_index("ix_products_category_id", table_name="products")
    op.drop_column("products", "category_id")
    op.drop_column("subcategories", "category_id")
    op.create_check_constraint("ck_products_category_not_blank", "products", "trim(category) <> ''")
    op.create_index("ix_products_category", "products", ["category"])
    op.create_check_constraint("ck_subcategories_names", "subcategories", "trim(name) <> '' AND trim(category) <> ''")
    op.create_unique_constraint("uq_subcategories_id_category", "subcategories", ["id", "category"])
    op.create_index("uq_subcategories_name", "subcategories", ["category", sa.text("lower(name)")], unique=True)
    op.create_foreign_key("fk_products_subcategory", "products", "subcategories", ["subcategory_id", "category"], ["id", "category"])
    op.execute("""
        CREATE OR REPLACE FUNCTION ensure_general_subcategory() RETURNS trigger LANGUAGE plpgsql AS $$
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
    op.drop_table("categories")
