"""Add superadmin flag and moderator product approval requests."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261122_0002"
down_revision = "20261122_0001"
branch_labels = None
depends_on = None


def _has_column(bind, table_name: str, column_name: str) -> bool:
    return any(column["name"] == column_name for column in sa.inspect(bind).get_columns(table_name))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" in inspector.get_table_names() and not _has_column(bind, "users", "is_superadmin"):
        op.add_column(
            "users",
            sa.Column("is_superadmin", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if "users" in inspector.get_table_names():
        user_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("users")}
        if "ix_users_is_superadmin" not in user_indexes:
            op.create_index("ix_users_is_superadmin", "users", ["is_superadmin"], unique=False)

    # The baseline intentionally excludes this table; existing adopted schemas
    # may already have it, so this revision is safe for both paths.
    if "product_creation_requests" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "product_creation_requests",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("moderator_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_message_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True),
            sa.Column("product_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("product_name", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("description_data", sa.JSON(), nullable=True),
            sa.Column("price", sa.Numeric(12, 2), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("color_name", sa.String(length=80), nullable=False),
            sa.Column("color_hex", sa.String(length=7), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False, server_default="EGP"),
            sa.Column("source_image_path", sa.Text(), nullable=False),
            sa.Column("generated_images", sa.JSON(), nullable=False),
            sa.Column("reviewer_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("rejection_reason", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_product_creation_requests_status"),
            sa.CheckConstraint("price >= 0", name="ck_product_creation_requests_price_nonnegative"),
            sa.CheckConstraint("quantity >= 0", name="ck_product_creation_requests_quantity_nonnegative"),
        )
        op.create_index("ix_product_creation_requests_moderator_user_id", "product_creation_requests", ["moderator_user_id"])
        op.create_index("ix_product_creation_requests_conversation_id", "product_creation_requests", ["conversation_id"])
        op.create_index("ix_product_creation_requests_source_message_id", "product_creation_requests", ["source_message_id"])
        op.create_index("ix_product_creation_requests_product_id", "product_creation_requests", ["product_id"])
        op.create_index("ix_product_creation_requests_reviewer_user_id", "product_creation_requests", ["reviewer_user_id"])
        op.create_index("ix_product_creation_requests_status", "product_creation_requests", ["status"])
        op.create_index("ix_product_creation_requests_status_created", "product_creation_requests", ["status", "created_at"])
        op.create_index("ix_product_creation_requests_moderator_created", "product_creation_requests", ["moderator_user_id", "created_at"])

    # Ensure all performance indexes exist in both fresh and legacy paths.
    approval_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("product_creation_requests")}
    expected_indexes = {
        "ix_product_creation_requests_moderator_user_id": ["moderator_user_id"],
        "ix_product_creation_requests_conversation_id": ["conversation_id"],
        "ix_product_creation_requests_source_message_id": ["source_message_id"],
        "ix_product_creation_requests_product_id": ["product_id"],
        "ix_product_creation_requests_reviewer_user_id": ["reviewer_user_id"],
        "ix_product_creation_requests_status": ["status"],
        "ix_product_creation_requests_status_created": ["status", "created_at"],
        "ix_product_creation_requests_moderator_created": ["moderator_user_id", "created_at"],
    }
    for index_name, columns in expected_indexes.items():
        if index_name not in approval_indexes:
            op.create_index(index_name, "product_creation_requests", columns, unique=False)



def downgrade() -> None:
    bind = op.get_bind()
    names = sa.inspect(bind).get_table_names()
    if "product_creation_requests" in names:
        op.drop_table("product_creation_requests")
    if "users" in names and _has_column(bind, "users", "is_superadmin"):
        user_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("users")}
        if "ix_users_is_superadmin" in user_indexes:
            op.drop_index("ix_users_is_superadmin", table_name="users")
        op.drop_column("users", "is_superadmin")
