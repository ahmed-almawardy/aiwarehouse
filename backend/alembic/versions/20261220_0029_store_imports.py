"""Store imports ("Add store"): the import, its items (one per store product) and the per-person New / Updated badges."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20261220_0029"
down_revision = "20261219_0028"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()


def upgrade() -> None:
    op.create_table(
        "store_imports",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("merchant_id", UUID, sa.ForeignKey("merchants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by_user_id", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("urls", JSONB, nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("auto_confirm", sa.Boolean(), nullable=False),
        sa.Column("state", JSONB, nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'needs_browser', 'ready', 'saving', 'saved', 'cancelled', 'failed')",
            name="ck_store_imports_status_allowed",
        ),
    )
    op.create_index("ix_store_imports_merchant_created", "store_imports", ["merchant_id", "created_at"])
    op.create_table(
        "store_import_items",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("store_import_id", UUID, sa.ForeignKey("store_imports.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=True),
        sa.Column("data", JSONB, nullable=False),
        sa.Column("error_reason", sa.String(60), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("product_id", UUID, sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('ready', 'skipped', 'saved', 'removed')", name="ck_store_import_items_status_allowed"),
    )
    op.create_index("ix_store_import_items_import_position", "store_import_items", ["store_import_id", "position"])
    op.create_table(
        "import_marks",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("product_id", UUID, sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_prop_id", UUID, sa.ForeignKey("product_props.id", ondelete="CASCADE"), nullable=True),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("store_import_id", UUID, sa.ForeignKey("store_imports.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('new', 'updated')", name="ck_import_marks_kind_allowed"),
    )
    op.create_index("ix_import_marks_product", "import_marks", ["product_id", "created_at"])
    op.create_table(
        "product_seen",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", UUID, sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "product_id", name="uq_product_seen_user_product"),
    )


def downgrade() -> None:
    op.drop_table("product_seen")
    op.drop_index("ix_import_marks_product", table_name="import_marks")
    op.drop_table("import_marks")
    op.drop_index("ix_store_import_items_import_position", table_name="store_import_items")
    op.drop_table("store_import_items")
    op.drop_index("ix_store_imports_merchant_created", table_name="store_imports")
    op.drop_table("store_imports")
