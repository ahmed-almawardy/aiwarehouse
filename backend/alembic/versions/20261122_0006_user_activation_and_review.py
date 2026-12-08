"""Require superadmin approval before newly registered users can access AI Warehouse."""
from alembic import op
import sqlalchemy as sa

revision = "20261122_0006"
down_revision = "20261122_0005"
branch_labels = None
depends_on = None


def _users_columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("users")}


def _has_active_index() -> bool:
    return any(index["column_names"] == ["is_active"] for index in sa.inspect(op.get_bind()).get_indexes("users"))


def upgrade() -> None:
    # Adopt a pre-existing column. Accounts that existed before this approval workflow keep access;
    # the persistent default then becomes false so every future account must be activated by an administrator.
    if "is_active" not in _users_columns():
        op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()))
    op.execute(sa.text("UPDATE users SET is_active = TRUE WHERE is_active IS NULL"))
    op.alter_column(
        "users",
        "is_active",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.false(),
    )
    if not _has_active_index():
        op.create_index("ix_users_is_active", "users", ["is_active"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_users_is_active", table_name="users")
    op.drop_column("users", "is_active")
