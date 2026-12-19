"""AI-generated photos and videos belong to variants: ``product_media.is_generated``.

The AI-generated images that were saved on products (``product_images`` of type "generated") move to the product's first
created variant, keeping their files and ids.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_0026"
down_revision = "20261215_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("product_media", sa.Column("is_generated", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("""
        INSERT INTO product_media (id, product_id, product_prop_id, kind, file_path, content_type, position, is_generated, created_at)
        SELECT image.id, image.product_id, first_variant.id, 'photo', image.image_path, 'image/png',
               row_number() OVER (PARTITION BY image.product_id ORDER BY image.variant, image.id) - 1, true, now()
        FROM product_images AS image
        JOIN LATERAL (
            SELECT prop.id FROM product_props AS prop WHERE prop.product_id = image.product_id
            ORDER BY prop.created_at, prop.id LIMIT 1
        ) AS first_variant ON true
        WHERE image.image_type = 'generated'
    """)
    op.execute("DELETE FROM product_images WHERE image_type = 'generated' AND id IN (SELECT id FROM product_media WHERE is_generated)")


def downgrade() -> None:
    op.execute("""
        INSERT INTO product_images (id, product_id, image_path, image_type, variant)
        SELECT id, product_id, file_path, 'generated', 'generated' FROM product_media WHERE is_generated AND kind = 'photo'
    """)
    op.execute("DELETE FROM product_media WHERE is_generated")
    op.drop_column("product_media", "is_generated")
