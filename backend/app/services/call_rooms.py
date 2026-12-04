"""Password-protected voice/video call rooms for dashboard users.

Media flows browser-to-browser (WebRTC mesh); the API only stores rooms, tracks who is
in each room, and relays signalling messages (SDP offer/answer, ICE candidates).
Signals and presence changes are announced on PostgreSQL NOTIFY so they reach a peer
connected to any API worker. Every function leaves the commit to the caller, so the
NOTIFY is delivered only if the change is committed.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models.entities import CallParticipant, CallRoom, CallSignal, User
from app.services.internal_chat_events import CALL_EVENTS_CHANNEL

MAX_PARTICIPANTS = 6            # mesh WebRTC: every peer sends to every other peer
STALE_AFTER = timedelta(seconds=75)   # sockets refresh presence every ~25 s
SIGNAL_TTL = timedelta(minutes=2)
MAX_SIGNAL_BYTES = 64 * 1024
PASSWORD_MIN, PASSWORD_MAX = 4, 128
NAME_MIN, NAME_MAX = 2, 80
FAILED_JOIN_LIMIT, FAILED_JOIN_WINDOW = 5, 300.0   # wrong passwords per user+room per 5 minutes
DEFAULT_ICE_SERVERS = [{"urls": ["stun:stun.l.google.com:19302", "stun:stun1.l.google.com:19302"]}]

_failed_joins: dict[tuple[UUID, UUID], deque[float]] = defaultdict(deque)


def ice_servers() -> list[dict[str, Any]]:
    """STUN/TURN servers for browsers, from CALL_ICE_SERVERS (JSON list) or a public STUN default."""
    raw = (getattr(settings, "call_ice_servers", "") or "").strip()
    if raw:
        try:
            value = json.loads(raw)
            if isinstance(value, list) and all(isinstance(item, dict) and item.get("urls") for item in value):
                return value
        except ValueError:
            pass
    return DEFAULT_ICE_SERVERS


async def _notify(db: AsyncSession, event: dict[str, Any]) -> None:
    await db.execute(select(func.pg_notify(CALL_EVENTS_CHANNEL, json.dumps(event, separators=(",", ":")))))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _can_close(room: CallRoom, actor: User) -> bool:
    return room.created_by_user_id == actor.id or actor.role in {"admin", "dev"}


async def _active_room(db: AsyncSession, room_id: UUID, *, lock: bool = False) -> CallRoom:
    query = select(CallRoom).where(CallRoom.id == room_id, CallRoom.closed_at.is_(None))
    room = await db.scalar(query.with_for_update() if lock else query)
    if room is None:
        raise HTTPException(status_code=404, detail="This call room no longer exists")
    return room


async def cleanup_stale(db: AsyncSession) -> None:
    """Drop peers whose socket stopped refreshing (crashed worker, lost network) and old signals."""
    gone = (await db.execute(
        delete(CallParticipant).where(CallParticipant.last_seen_at < _now() - STALE_AFTER)
        .returning(CallParticipant.room_id)
    )).scalars().all()
    for room_id in set(gone):
        await _notify(db, {"call_event": "presence", "room_id": str(room_id)})
    await db.execute(delete(CallSignal).where(CallSignal.created_at < _now() - SIGNAL_TTL))


async def participants_view(db: AsyncSession, room_id: UUID) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(CallParticipant, User.email).join(User, User.id == CallParticipant.user_id)
        .where(CallParticipant.room_id == room_id).order_by(CallParticipant.joined_at, CallParticipant.peer_id)
    )).all()
    return [{
        "peer_id": str(row.peer_id), "user_id": str(row.user_id), "email": email,
        "audio_enabled": row.audio_enabled, "video_enabled": row.video_enabled,
        "joined_at": row.joined_at.isoformat() if row.joined_at else None,
    } for row, email in rows]


def _room_view(room: CallRoom, actor: User, *, participant_count: int, creator_email: str | None) -> dict[str, Any]:
    return {
        "id": str(room.id), "name": room.name, "kind": room.kind, "max_participants": room.max_participants,
        "participant_count": participant_count, "created_by_email": creator_email,
        "created_at": room.created_at.isoformat() if room.created_at else None,
        "can_close": _can_close(room, actor),
    }


async def list_rooms(db: AsyncSession, actor: User) -> dict[str, Any]:
    await cleanup_stale(db)
    counts = (select(CallParticipant.room_id, func.count().label("n")).group_by(CallParticipant.room_id).subquery())
    rows = (await db.execute(
        select(CallRoom, func.coalesce(counts.c.n, 0), User.email)
        .outerjoin(counts, counts.c.room_id == CallRoom.id)
        .outerjoin(User, User.id == CallRoom.created_by_user_id)
        .where(CallRoom.closed_at.is_(None))
        .order_by(CallRoom.created_at.desc()).limit(100)
    )).all()
    return {"items": [_room_view(room, actor, participant_count=int(n), creator_email=email) for room, n, email in rows]}


async def create_room(db: AsyncSession, actor: User, *, name: Any, kind: Any, password: Any) -> dict[str, Any]:
    name = " ".join(str(name or "").split())
    if not NAME_MIN <= len(name) <= NAME_MAX:
        raise HTTPException(status_code=422, detail=f"Room name must be {NAME_MIN}-{NAME_MAX} characters")
    if kind not in {"voice", "video"}:
        raise HTTPException(status_code=422, detail="Room type must be voice or video")
    if not isinstance(password, str) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise HTTPException(status_code=422, detail=f"Password must be {PASSWORD_MIN}-{PASSWORD_MAX} characters")
    # Argon2 is deliberately slow: hash outside the event loop so other sockets stay responsive.
    hashed = await asyncio.to_thread(hash_password, password)
    room = CallRoom(name=name, kind=kind, password_hash=hashed, max_participants=MAX_PARTICIPANTS, created_by_user_id=actor.id)
    db.add(room)
    await db.flush()
    await _notify(db, {"call_event": "rooms_changed", "room_id": str(room.id)})
    return _room_view(room, actor, participant_count=0, creator_email=actor.email)


def _check_rate_limit(actor: User, room_id: UUID) -> deque[float]:
    attempts = _failed_joins[(actor.id, room_id)]
    cutoff = time.monotonic() - FAILED_JOIN_WINDOW
    while attempts and attempts[0] < cutoff:
        attempts.popleft()
    if len(attempts) >= FAILED_JOIN_LIMIT:
        raise HTTPException(status_code=429, detail="Too many wrong passwords. Try again in a few minutes.")
    return attempts


async def join_room(db: AsyncSession, actor: User, *, room_id: UUID, password: Any, peer_id: UUID) -> dict[str, Any]:
    await cleanup_stale(db)
    attempts = _check_rate_limit(actor, room_id)
    room = await _active_room(db, room_id, lock=True)   # row lock: capacity check and insert are atomic
    if not isinstance(password, str) or not await asyncio.to_thread(verify_password, password, room.password_hash):
        attempts.append(time.monotonic())
        raise HTTPException(status_code=403, detail="Wrong room password")
    attempts.clear()
    # One connection per user per room: a new tab/device replaces the previous one.
    await db.execute(delete(CallParticipant).where(CallParticipant.room_id == room.id, CallParticipant.user_id == actor.id))
    count = int(await db.scalar(select(func.count()).select_from(CallParticipant).where(CallParticipant.room_id == room.id)) or 0)
    if count >= room.max_participants:
        raise HTTPException(status_code=409, detail=f"This room is full ({room.max_participants} people)")
    db.add(CallParticipant(peer_id=peer_id, room_id=room.id, user_id=actor.id, audio_enabled=True, video_enabled=room.kind == "video"))
    await db.flush()
    await _notify(db, {"call_event": "presence", "room_id": str(room.id)})
    creator = await db.get(User, room.created_by_user_id) if room.created_by_user_id else None
    return {
        "room": _room_view(room, actor, participant_count=count + 1, creator_email=creator.email if creator else None),
        "peer_id": str(peer_id),
        "participants": await participants_view(db, room.id),
        "ice_servers": ice_servers(),
    }


async def leave_room(db: AsyncSession, peer_id: UUID) -> UUID | None:
    room_id = await db.scalar(delete(CallParticipant).where(CallParticipant.peer_id == peer_id).returning(CallParticipant.room_id))
    if room_id is not None:
        await db.execute(delete(CallSignal).where(CallSignal.to_peer_id == peer_id))
        await _notify(db, {"call_event": "presence", "room_id": str(room_id)})
    return room_id


async def touch_peer(db: AsyncSession, peer_id: UUID) -> bool:
    """Refresh presence; False when the peer was removed (replaced, room closed, or marked stale)."""
    result = await db.execute(update(CallParticipant).where(CallParticipant.peer_id == peer_id).values(last_seen_at=_now()))
    return bool(result.rowcount)


async def set_media(db: AsyncSession, peer_id: UUID, *, audio: Any, video: Any) -> None:
    participant = await db.get(CallParticipant, peer_id)
    if participant is None:
        raise HTTPException(status_code=404, detail="You are not in this call")
    if isinstance(audio, bool):
        participant.audio_enabled = audio
    if isinstance(video, bool):
        participant.video_enabled = video
    participant.last_seen_at = _now()
    await _notify(db, {"call_event": "presence", "room_id": str(participant.room_id)})


async def relay_signal(
    db: AsyncSession, actor: User, *, from_peer_id: UUID, to_peer_id: Any, signal_type: Any, data: Any,
) -> None:
    if signal_type not in {"offer", "answer", "ice"}:
        raise HTTPException(status_code=422, detail="Unsupported signal type")
    if not isinstance(data, dict) or len(json.dumps(data)) > MAX_SIGNAL_BYTES:
        raise HTTPException(status_code=422, detail="Invalid signal payload")
    sender = await db.get(CallParticipant, from_peer_id)
    if sender is None or sender.user_id != actor.id:
        raise HTTPException(status_code=404, detail="You are not in this call")
    target = await db.get(CallParticipant, UUID(str(to_peer_id)))
    if target is None or target.room_id != sender.room_id:
        raise HTTPException(status_code=404, detail="That participant has left the call")
    signal = CallSignal(room_id=sender.room_id, from_peer_id=from_peer_id, to_peer_id=target.peer_id, signal_type=signal_type, payload=data)
    db.add(signal)
    await db.flush()
    await _notify(db, {"call_event": "signal", "room_id": str(sender.room_id), "signal_id": str(signal.id), "to_peer_id": str(target.peer_id)})


async def take_signal(db: AsyncSession, signal_id: UUID, to_peer_id: UUID) -> dict[str, Any] | None:
    """Deliver a signal exactly once to its recipient peer."""
    signal = (await db.execute(
        delete(CallSignal).where(CallSignal.id == signal_id, CallSignal.to_peer_id == to_peer_id).returning(CallSignal)
    )).scalar_one_or_none()
    if signal is None:
        return None
    return {"room_id": str(signal.room_id), "from_peer_id": str(signal.from_peer_id), "signal_type": signal.signal_type, "data": signal.payload}


async def close_room(db: AsyncSession, actor: User, room_id: UUID) -> None:
    room = await _active_room(db, room_id, lock=True)
    if not _can_close(room, actor):
        raise HTTPException(status_code=403, detail="Only the room creator or an Admin/Dev can close this room")
    room.closed_at = _now()
    await db.execute(delete(CallParticipant).where(CallParticipant.room_id == room.id))
    await db.execute(delete(CallSignal).where(CallSignal.room_id == room.id))
    await _notify(db, {"call_event": "closed", "room_id": str(room.id)})
