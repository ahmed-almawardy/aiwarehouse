"""Password-protected voice/video call rooms (WebRTC signalling tables)."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261205_0013"
down_revision = "20261204_0012"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "call_rooms",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("max_participants", sa.Integer(), nullable=False, server_default="6"),
        sa.Column("created_by_user_id", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('voice', 'video')", name="ck_call_rooms_kind"),
        sa.CheckConstraint("max_participants BETWEEN 2 AND 6", name="ck_call_rooms_max_participants"),
    )
    op.create_index("ix_call_rooms_active_created", "call_rooms", ["closed_at", "created_at"])
    op.create_table(
        "call_participants",
        sa.Column("peer_id", UUID, primary_key=True),
        sa.Column("room_id", UUID, sa.ForeignKey("call_rooms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("audio_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("video_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("room_id", "user_id", name="uq_call_participants_room_user"),
    )
    op.create_index("ix_call_participants_room", "call_participants", ["room_id"])
    op.create_index("ix_call_participants_last_seen", "call_participants", ["last_seen_at"])
    op.create_table(
        "call_signals",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("room_id", UUID, sa.ForeignKey("call_rooms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_peer_id", UUID, nullable=False),
        sa.Column("to_peer_id", UUID, nullable=False),
        sa.Column("signal_type", sa.String(8), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("signal_type IN ('offer', 'answer', 'ice')", name="ck_call_signals_type"),
    )
    op.create_index("ix_call_signals_to_peer_id", "call_signals", ["to_peer_id"])
    op.create_index("ix_call_signals_created", "call_signals", ["created_at"])


def downgrade() -> None:
    op.drop_table("call_signals")
    op.drop_table("call_participants")
    op.drop_table("call_rooms")
