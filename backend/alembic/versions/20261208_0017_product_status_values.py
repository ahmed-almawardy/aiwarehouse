"""Product status becomes draft | in_stock | out_of_stock (chosen in Edit product).

Earlier values: active -> in_stock when the product holds units, else out_of_stock; inactive -> out_of_stock.
"""
from alembic import op

revision = "20261208_0017"
down_revision = "20261208_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE products p SET status = CASE
            WHEN p.status = 'draft' THEN 'draft'
            WHEN p.status = 'active' AND COALESCE((SELECT SUM(pp.quantity) FROM product_props pp WHERE pp.product_id = p.id), 0) > 0
                THEN 'in_stock'
            ELSE 'out_of_stock'
        END
        WHERE p.status NOT IN ('draft', 'in_stock', 'out_of_stock')
    """)
    op.create_check_constraint("ck_products_status_allowed", "products", "status IN ('draft', 'in_stock', 'out_of_stock')")


def downgrade() -> None:
    op.drop_constraint("ck_products_status_allowed", "products", type_="check")
    op.execute("UPDATE products SET status = CASE WHEN status = 'out_of_stock' THEN 'inactive' WHEN status = 'in_stock' THEN 'active' ELSE status END")
