"""Password-protected voice/video call rooms: rooms, passwords, presence, signalling.

Needs a real PostgreSQL (``TEST_DATABASE_URL=postgresql+asyncpg://...``); skipped otherwise.
"""
import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.models.entities import CallParticipant, CallRoom, CallSignal, User
from app.services import call_rooms
from app.services.internal_chat_events import CALL_EVENTS_CHANNEL

DB_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL (PostgreSQL) is not set")


def test_ice_servers_default_and_custom(monkeypatch):
    monkeypatch.setattr(call_rooms.settings, "call_ice_servers", "", raising=False)
    assert call_rooms.ice_servers() == call_rooms.DEFAULT_ICE_SERVERS
    custom = [{"urls": ["turn:turn.example.com:3478"], "username": "u", "credential": "p"}]
    monkeypatch.setattr(call_rooms.settings, "call_ice_servers", json.dumps(custom), raising=False)
    assert call_rooms.ice_servers() == custom
    monkeypatch.setattr(call_rooms.settings, "call_ice_servers", "not json", raising=False)
    assert call_rooms.ice_servers() == call_rooms.DEFAULT_ICE_SERVERS


@pytest_asyncio.fixture
async def world():
    engine = create_async_engine(DB_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    users = [User(id=uuid4(), email=f"user{i}@example.com", role=role, is_active=True)
             for i, role in enumerate(["admin", "moderator", "dev", "moderator", "moderator", "moderator", "moderator", "moderator"])]
    async with factory() as db:
        db.add_all(users)
        await db.commit()
    call_rooms._failed_joins.clear()
    yield SimpleNamespace(factory=factory, users=users, url=DB_URL)
    await engine.dispose()


async def _create(world, owner, *, name="Daily stand-up", kind="video", password="s3cret"):
    async with world.factory() as db:
        room = await call_rooms.create_room(db, owner, name=name, kind=kind, password=password)
        await db.commit()
    return room


async def _join(world, user, room_id, password="s3cret", peer=None):
    peer = peer or uuid4()
    async with world.factory() as db:
        result = await call_rooms.join_room(db, user, room_id=room_id, password=password, peer_id=peer)
        await db.commit()
    return peer, result


@needs_db
@pytest.mark.parametrize("kwargs, message", [
    ({"name": "x"}, "Room name"), ({"kind": "screen"}, "voice or video"),
    ({"password": "123"}, "Password"), ({"password": None}, "Password"),
])
async def test_create_room_validates_input(world, kwargs, message):
    with pytest.raises(HTTPException, match=message):
        await _create(world, world.users[0], **kwargs)


@needs_db
async def test_password_is_hashed_and_required_to_join(world):
    owner, guest = world.users[0], world.users[1]
    room = await _create(world, owner, password="open-sesame")
    async with world.factory() as db:
        stored = await db.get(CallRoom, room["id"])
    assert stored.password_hash != "open-sesame" and stored.password_hash.startswith("$")
    with pytest.raises(HTTPException) as wrong:
        await _join(world, guest, stored.id, password="nope")
    assert wrong.value.status_code == 403
    peer, joined = await _join(world, guest, stored.id, password="open-sesame")
    assert joined["peer_id"] == str(peer) and joined["ice_servers"]
    assert [p["email"] for p in joined["participants"]] == [guest.email]
    assert joined["participants"][0]["video_enabled"] is True  # video room


@needs_db
async def test_wrong_passwords_are_rate_limited(world):
    owner, guest = world.users[0], world.users[1]
    room = await _create(world, owner)
    for _ in range(call_rooms.FAILED_JOIN_LIMIT):
        with pytest.raises(HTTPException) as exc:
            await _join(world, guest, room["id"], password="wrong")
        assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as limited:
        await _join(world, guest, room["id"], password="s3cret")   # even the right one is refused for now
    assert limited.value.status_code == 429
    await _join(world, world.users[2], room["id"])   # other users are not affected


@needs_db
async def test_room_capacity_and_one_connection_per_user(world):
    room = await _create(world, world.users[0], kind="voice")
    peers = [(await _join(world, user, room["id"]))[0] for user in world.users[:6]]
    with pytest.raises(HTTPException) as full:
        await _join(world, world.users[6], room["id"])
    assert full.value.status_code == 409
    # The same user joining again (new tab) replaces the old connection instead of taking a seat.
    new_peer, joined = await _join(world, world.users[0], room["id"])
    ids = {p["peer_id"] for p in joined["participants"]}
    assert str(new_peer) in ids and str(peers[0]) not in ids and len(ids) == 6
    assert all(p["video_enabled"] is False for p in joined["participants"])  # voice room


@needs_db
async def test_signals_are_relayed_once_and_only_inside_the_room(world):
    a, b, outsider = world.users[0], world.users[1], world.users[2]
    room = await _create(world, a)
    other_room = await _create(world, outsider, name="Other room")
    pa, _ = await _join(world, a, room["id"])
    pb, _ = await _join(world, b, room["id"])
    po, _ = await _join(world, outsider, other_room["id"])
    offer = {"type": "offer", "sdp": "v=0\r\n" + "a=x\r\n" * 2000}    # > 8 KB: larger than a NOTIFY payload
    async with world.factory() as db:
        await call_rooms.relay_signal(db, a, from_peer_id=pa, to_peer_id=str(pb), signal_type="offer", data=offer)
        await db.commit()
        signal_id = (await db.scalars(select(CallSignal.id))).one()
    async with world.factory() as db:
        assert await call_rooms.take_signal(db, signal_id, po) is None          # not the recipient
        delivered = await call_rooms.take_signal(db, signal_id, pb)
        assert await call_rooms.take_signal(db, signal_id, pb) is None          # exactly once
        await db.commit()
    assert delivered == {"room_id": room["id"], "from_peer_id": str(pa), "signal_type": "offer", "data": offer}
    async with world.factory() as db:
        with pytest.raises(HTTPException, match="left the call"):
            await call_rooms.relay_signal(db, a, from_peer_id=pa, to_peer_id=str(po), signal_type="ice", data={"candidate": "x"})
        with pytest.raises(HTTPException, match="not in this call"):   # cannot speak as someone else's peer
            await call_rooms.relay_signal(db, b, from_peer_id=pa, to_peer_id=str(pb), signal_type="ice", data={"candidate": "x"})
        with pytest.raises(HTTPException, match="Unsupported"):
            await call_rooms.relay_signal(db, a, from_peer_id=pa, to_peer_id=str(pb), signal_type="hack", data={})


@needs_db
async def test_list_media_leave_and_close(world):
    owner, guest, admin_other = world.users[1], world.users[3], world.users[0]
    room = await _create(world, owner, kind="voice")
    pg, _ = await _join(world, guest, room["id"])
    async with world.factory() as db:
        await call_rooms.set_media(db, pg, audio=False, video=None)
        await db.commit()
        listed = await call_rooms.list_rooms(db, guest)
        people = await call_rooms.participants_view(db, room["id"])
    assert listed["items"][0]["participant_count"] == 1 and listed["items"][0]["can_close"] is False
    assert people[0]["audio_enabled"] is False
    async with world.factory() as db:
        with pytest.raises(HTTPException) as forbidden:
            await call_rooms.close_room(db, guest, room["id"])
        assert forbidden.value.status_code == 403
    async with world.factory() as db:
        assert await call_rooms.leave_room(db, pg) is not None
        await db.commit()
        assert (await call_rooms.list_rooms(db, owner))["items"][0]["participant_count"] == 0
    await _join(world, guest, room["id"])
    async with world.factory() as db:
        await call_rooms.close_room(db, admin_other, room["id"])   # Admin may close any room
        await db.commit()
        assert (await call_rooms.list_rooms(db, owner))["items"] == []
        assert (await db.scalars(select(CallParticipant))).all() == []
    with pytest.raises(HTTPException) as gone:
        await _join(world, guest, room["id"])
    assert gone.value.status_code == 404


@needs_db
async def test_stale_peers_and_old_signals_are_cleaned_up(world):
    a, b = world.users[0], world.users[1]
    room = await _create(world, a)
    pa, _ = await _join(world, a, room["id"])
    pb, _ = await _join(world, b, room["id"])
    async with world.factory() as db:
        await call_rooms.relay_signal(db, a, from_peer_id=pa, to_peer_id=str(pb), signal_type="ice", data={"c": 1})
        old = datetime.now(timezone.utc) - timedelta(minutes=10)
        await db.execute(update(CallParticipant).where(CallParticipant.peer_id == pb).values(last_seen_at=old))
        await db.execute(update(CallSignal).values(created_at=old))
        await db.commit()
    async with world.factory() as db:
        assert await call_rooms.touch_peer(db, pa) is True
        await call_rooms.cleanup_stale(db)
        await db.commit()
        assert [p["peer_id"] for p in await call_rooms.participants_view(db, room["id"])] == [str(pa)]
        assert (await db.scalars(select(CallSignal))).all() == []
        assert await call_rooms.touch_peer(db, pb) is False


@needs_db
async def test_changes_are_announced_on_commit_for_other_workers(world):
    import asyncpg
    from sqlalchemy.engine import make_url
    listener = await asyncpg.connect(make_url(world.url).set(drivername="postgresql").render_as_string(hide_password=False))
    events: asyncio.Queue = asyncio.Queue()
    await listener.add_listener(CALL_EVENTS_CHANNEL, lambda *args: events.put_nowait(json.loads(args[-1])))
    try:
        room = await _create(world, world.users[0])
        peer, _ = await _join(world, world.users[1], room["id"])
        received = [await asyncio.wait_for(events.get(), 5) for _ in range(2)]
        assert [e["call_event"] for e in received] == ["rooms_changed", "presence"]
        assert all(e["room_id"] == room["id"] for e in received)
        async with world.factory() as db:   # rolled back: nothing announced
            await call_rooms.leave_room(db, peer)
            await db.rollback()
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(events.get(), 0.5)
    finally:
        await listener.close()
