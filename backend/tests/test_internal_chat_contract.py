"""Regression contracts for the dashboard-only internal chat feature.

These checks intentionally inspect source/schema wiring without requiring a
running PostgreSQL instance; full transaction and WebSocket delivery checks
belong to the integration test environment.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_internal_chat_models_registered_for_alembic_autogenerate():
    entities = (ROOT / "backend/app/models/entities.py").read_text()
    models_init = (ROOT / "backend/app/models/__init__.py").read_text()
    assert "class InternalChatRoom(Base)" in entities
    assert "class InternalChatMessage(Base)" in entities
    assert '"InternalChatRoom", "InternalChatMessage"' in models_init


def test_internal_chat_migration_creates_global_room_and_postgres_event_trigger():
    versions = ROOT / "backend/alembic/versions"
    migration = next(versions.glob("20261122_0008_internal_dashboard_chat.py")).read_text()
    assert 'down_revision = "20261122_0007"' in migration
    assert 'op.create_table(\n        "internal_chat_rooms"' in migration
    assert 'op.create_table(\n        "internal_chat_messages"' in migration
    assert "aiwarehouse_internal_chat_events" in migration
    assert "_seed_global_room(op.get_bind())" in migration
    assert "postgresql.UUID(as_uuid=True)" in migration
    assert "GLOBAL_CHAT_ROOM_ID = UUID(" in migration


def test_chat_api_enforces_active_session_and_private_room_membership():
    api = (ROOT / "backend/app/api/internal_chat.py").read_text()
    assert "actor.is_active" in api
    assert "account_session.revoked_at" in api
    assert "can_access_room(room.kind, room.user_low_id, room.user_high_id, actor.id)" in api
    assert "canonical_direct_pair(actor.id, other.id)" in api
    assert "InternalChatMessage.id < cursor.id" in api
    assert "await _get_accessible_room(db, room_id, actor)" in api


def test_attachment_limit_is_100mb_and_uploads_are_private():
    config = (ROOT / "backend/app/core/config.py").read_text()
    api = (ROOT / "backend/app/api/internal_chat.py").read_text()
    assert "internal_chat_attachment_max_mb: int = Field(default=100" in config
    assert 'settings.uploads_dir / "internal-chat"' in api
    assert "if total > max_bytes" in api
    assert 'content_type.split(";", 1)[0]' in api
    assert "root not in path.parents" in api


def test_chat_is_launched_only_from_authenticated_dashboard_shell_not_a_route():
    shell = (ROOT / "app/components/AdminShell.vue").read_text()
    panel = (ROOT / "app/components/InternalChatPanel.vue").read_text()
    pages = list((ROOT / "app/pages").rglob("*chat*.vue"))
    assert "internalChatOpen = true" in shell
    assert 'v-if="user" type="button" class="admin-nav-link admin-chat-nav-link"' in shell
    assert "<InternalChatPanel" in shell
    assert "role=\"dialog\"" in panel
    assert not pages


def test_frontend_supports_websocket_emoji_and_recorded_audio():
    composable = (ROOT / "app/composables/useInternalChat.ts").read_text()
    panel = (ROOT / "app/components/InternalChatPanel.vue").read_text()
    assert "/api/v1/internal-chat/ws" in composable
    assert "createWebSocketRpc" in composable
    assert "send_text" in composable
    assert "new WebSocket" in (ROOT / "app/utils/websocket-rpc.ts").read_text()
    assert 'command_type == "send_text"' in (ROOT / "backend/app/api/internal_chat.py").read_text()
    assert "MediaRecorder" in panel
    assert panel.count('crossorigin="use-credentials"') == 3
    assert "const emojis" in panel
    assert "100 * 1024 * 1024" in panel


def test_nginx_allows_attachment_payload_overhead_for_100mb_files():
    snippet = (ROOT / "deploy/nginx/snippets/aiwarehouse-proxy-routes.conf").read_text()
    assert "client_max_body_size 110m;" in snippet


def test_internal_chat_listener_uses_one_shared_connection_for_multiple_sockets(monkeypatch):
    import asyncio
    import json
    import sys
    import types

    from app.services import internal_chat_events

    class FakeConnection:
        def __init__(self):
            self.channel = None
            self.callback = None
            self.closed = False

        async def add_listener(self, channel, callback):
            self.channel = channel
            self.callback = callback

        def is_closed(self):
            return self.closed

        async def close(self):
            self.closed = True

    fake_connection = FakeConnection()
    calls = 0

    async def fake_connect(**_kwargs):
        nonlocal calls
        calls += 1
        return fake_connection

    monkeypatch.setitem(sys.modules, "asyncpg", types.SimpleNamespace(connect=fake_connect))

    async def exercise():
        hub = internal_chat_events._hub
        await hub.shutdown()
        first_queue = asyncio.Queue(maxsize=5)
        second_queue = asyncio.Queue(maxsize=5)
        first = await internal_chat_events.subscribe_internal_chat_events(first_queue)
        second = await internal_chat_events.subscribe_internal_chat_events(second_queue)
        assert calls == 1
        assert fake_connection.channel == "aiwarehouse_internal_chat_events"
        payload = {"room_id": "room-1", "message_id": "message-1", "sender_user_id": "user-1"}
        fake_connection.callback(fake_connection, 42, fake_connection.channel, json.dumps(payload))
        assert await first_queue.get() == payload
        assert await second_queue.get() == payload
        await first.close()
        await second.close()
        await hub.shutdown()
        assert fake_connection.closed

    asyncio.run(exercise())


def test_direct_room_policy_allows_only_two_members_and_all_room_allows_every_active_identity():
    from uuid import uuid4

    from app.services.internal_chat_policy import can_access_room, canonical_direct_pair

    first, second, outsider = uuid4(), uuid4(), uuid4()
    low, high = canonical_direct_pair(first, second)
    assert low.int < high.int
    assert can_access_room("direct", low, high, first)
    assert can_access_room("direct", low, high, second)
    assert not can_access_room("direct", low, high, outsider)
    assert can_access_room("all", None, None, outsider)
    assert not can_access_room("unknown", None, None, outsider)


def test_internal_chat_orm_tables_can_persist_text_and_direct_rooms_in_sqlite():
    from uuid import uuid4

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.base import Base
    from app.models.entities import InternalChatMessage, InternalChatRoom, User

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[User.__table__, InternalChatRoom.__table__, InternalChatMessage.__table__])
    with Session(engine) as db:
        first = User(email="chat-a@example.test", role="normal", is_active=True)
        second = User(email="chat-b@example.test", role="moderator", is_active=True)
        db.add_all([first, second])
        db.flush()
        low, high = sorted((first.id, second.id), key=lambda value: value.int)
        room = InternalChatRoom(id=uuid4(), kind="direct", user_low_id=low, user_high_id=high, created_by_user_id=first.id)
        db.add(room)
        db.flush()
        message = InternalChatMessage(room_id=room.id, sender_user_id=first.id, content="Team update 😀")
        db.add(message)
        db.commit()
        assert db.get(InternalChatMessage, message.id).content == "Team update 😀"
    engine.dispose()
