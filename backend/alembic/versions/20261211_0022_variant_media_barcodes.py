"""Variant photos and videos (product_media), a barcode for every variant, and who added each variant.

* ``product_media``: a variant's photos and the videos of a product or a variant (a product's photos stay in
  ``product_images``). Each variant's existing ``photo_path`` becomes its first photo row.
* ``product_barcodes.product_prop_id``: a barcode that belongs to one variant (at most one per variant). Every
  existing variant receives an internal CODE-128 value; its SVG is drawn the first time it is requested.
* ``product_props.created_by_user_id``: filled from the actor of the variant's first stock row.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261211_0022"
down_revision = "20261211_0021"
branch_labels = None
depends_on = None

BACKFILL_CREATOR = """
    UPDATE product_props p SET created_by_user_id = r.actor_user_id
    FROM (
        SELECT DISTINCT ON (product_prop_id) product_prop_id, actor_user_id
        FROM stock_receipts WHERE product_prop_id IS NOT NULL AND actor_user_id IS NOT NULL
        ORDER BY product_prop_id, created_at, id
    ) r WHERE r.product_prop_id = p.id
"""
BACKFILL_PHOTOS = """
    INSERT INTO product_media (id, product_id, product_prop_id, kind, file_path, content_type, position)
    SELECT md5('photo:' || id::text)::uuid, product_id, id, 'photo', photo_path, 'image/jpeg', 0
    FROM product_props WHERE photo_path IS NOT NULL
"""
BACKFILL_BARCODES = """
    INSERT INTO product_barcodes (id, product_id, product_prop_id, value, symbology, source, is_primary)
    SELECT md5('barcode:' || id::text)::uuid, product_id, id,
           'AW' || upper(substr(md5('variant:' || id::text), 1, 10)), 'CODE_128', 'internal', false
    FROM product_props
"""


def upgrade() -> None:
    op.add_column("product_props", sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "product_props_created_by_user_id_fkey", "product_props", "users", ["created_by_user_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_product_props_created_by_user_id", "product_props", ["created_by_user_id"])
    op.execute(BACKFILL_CREATOR)

    op.create_table(
        "product_media",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_prop_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("product_props.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('photo', 'video')", name="ck_product_media_kind"),
    )
    op.create_index("ix_product_media_product_id", "product_media", ["product_id"])
    op.create_index("ix_product_media_prop_position", "product_media", ["product_prop_id", "position"])
    op.execute(BACKFILL_PHOTOS)

    op.add_column("product_barcodes", sa.Column("product_prop_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "product_barcodes_product_prop_id_fkey", "product_barcodes", "product_props", ["product_prop_id"], ["id"], ondelete="CASCADE",
    )
    op.create_index(
        "uq_product_barcodes_prop", "product_barcodes", ["product_prop_id"], unique=True,
        postgresql_where=sa.text("product_prop_id IS NOT NULL"),
    )
    op.execute(BACKFILL_BARCODES)


def downgrade() -> None:
    op.drop_index("uq_product_barcodes_prop", table_name="product_barcodes")
    op.drop_constraint("product_barcodes_product_prop_id_fkey", "product_barcodes", type_="foreignkey")
    op.execute("DELETE FROM product_barcodes WHERE product_prop_id IS NOT NULL")
    op.drop_column("product_barcodes", "product_prop_id")
    op.drop_index("ix_product_media_prop_position", table_name="product_media")
    op.drop_index("ix_product_media_product_id", table_name="product_media")
    op.drop_table("product_media")
    op.drop_index("ix_product_props_created_by_user_id", table_name="product_props")
    op.drop_constraint("product_props_created_by_user_id_fkey", "product_props", type_="foreignkey")
    op.drop_column("product_props", "created_by_user_id")
