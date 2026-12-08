"""Create dashboard-only one-to-one and all-user internal chat."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from uuid import UUID

revision = "20261122_0008"
down_revision = "20261122_0007"
branch_labels = None
depends_on = None

GLOBAL_CHAT_ROOM_ID = UUID("00000000-0000-0000-0000-000000000001")

# Keep the seed INSERT typed exactly like the PostgreSQL UUID column. Passing a
# string through sa.text() makes asyncpg bind it as VARCHAR, which PostgreSQL
# correctly rejects for a UUID target column.
_internal_chat_rooms_seed = sa.table(
    "internal_chat_rooms",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("kind", sa.String(length=16)),
    sa.column("title", sa.String(length=120)),
)


def _seed_global_room(connection) -> None:
    connection.execute(
        postgresql.insert(_internal_chat_rooms_seed)
        .values(id=GLOBAL_CHAT_ROOM_ID, kind="all", title="Everyone")
        .on_conflict_do_nothing(index_elements=["id"])
    )


def _table_names() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    # Databases created before Alembic may already contain these tables and the seeded room: adopt them.
    existing_tables = _table_names()
    if "internal_chat_rooms" not in existing_tables:
        _create_rooms_table()
    op.create_index("ix_internal_chat_rooms_low_user", "internal_chat_rooms", ["user_low_id", "updated_at"], if_not_exists=True)
    op.create_index("ix_internal_chat_rooms_high_user", "internal_chat_rooms", ["user_high_id", "updated_at"], if_not_exists=True)

    if "internal_chat_messages" not in _table_names():
        _create_messages_table()
    op.create_index("ix_internal_chat_messages_room_created", "internal_chat_messages", ["room_id", "created_at"], if_not_exists=True)
    op.create_index("ix_internal_chat_messages_sender_created", "internal_chat_messages", ["sender_user_id", "created_at"], if_not_exists=True)

    # A stable global room means all active users join the same room without
    # copying membership rows or exposing a separate public chat URL.
    _seed_global_room(op.get_bind())
    _create_message_trigger()


def _create_rooms_table() -> None:
    op.create_table(
        "internal_chat_rooms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=True),
        sa.Column("user_low_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("user_high_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('all', 'direct')", name="ck_internal_chat_rooms_kind"),
        sa.CheckConstraint(
            "(kind = 'all' AND user_low_id IS NULL AND user_high_id IS NULL) OR "
            "(kind = 'direct' AND user_low_id IS NOT NULL AND user_high_id IS NOT NULL AND user_low_id < user_high_id)",
            name="ck_internal_chat_rooms_participants",
        ),
        sa.UniqueConstraint("user_low_id", "user_high_id", name="uq_internal_chat_rooms_direct_pair"),
    )


def _create_messages_table() -> None:
    op.create_table(
        "internal_chat_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("room_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("internal_chat_rooms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("attachment_path", sa.Text(), nullable=True),
        sa.Column("attachment_filename", sa.String(length=255), nullable=True),
        sa.Column("attachment_content_type", sa.String(length=255), nullable=True),
        sa.Column("attachment_size_bytes", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("length(content) <= 10000", name="ck_internal_chat_messages_content_length"),
        sa.CheckConstraint("content <> '' OR attachment_path IS NOT NULL", name="ck_internal_chat_messages_content_or_attachment"),
    )


def _create_message_trigger() -> None:
    op.execute(sa.text(r"""
        CREATE OR REPLACE FUNCTION aiwarehouse_publish_internal_chat_message()
        RETURNS TRIGGER AS $$
        BEGIN
            PERFORM pg_notify(
                'aiwarehouse_internal_chat_events',
                json_build_object(
                    'room_id', NEW.room_id,
                    'message_id', NEW.id,
                    'sender_user_id', NEW.sender_user_id,
                    'created_at', NEW.created_at
                )::text
            );
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """))
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_internal_chat_message_created ON internal_chat_messages"))
    op.execute(sa.text("""
        CREATE TRIGGER trg_aiwarehouse_internal_chat_message_created
        AFTER INSERT ON internal_chat_messages
        FOR EACH ROW EXECUTE FUNCTION aiwarehouse_publish_internal_chat_message()
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS trg_aiwarehouse_internal_chat_message_created ON internal_chat_messages"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS aiwarehouse_publish_internal_chat_message()"))
    op.drop_index("ix_internal_chat_messages_sender_created", table_name="internal_chat_messages")
    op.drop_index("ix_internal_chat_messages_room_created", table_name="internal_chat_messages")
    op.drop_table("internal_chat_messages")
    op.drop_index("ix_internal_chat_rooms_high_user", table_name="internal_chat_rooms")
    op.drop_index("ix_internal_chat_rooms_low_user", table_name="internal_chat_rooms")
    op.drop_table("internal_chat_rooms")
