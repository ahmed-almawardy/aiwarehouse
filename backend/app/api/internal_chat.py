from __future__ import annotations

import asyncio
import mimetypes
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jwt
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.config import settings
from app.core.security import decode_access_claims
from app.db.session import AsyncSessionLocal, get_db
from app.models.entities import AccountSession, InternalChatMessage, InternalChatRoom, User
from app.services import call_rooms
from app.services.internal_chat_events import subscribe_call_events, subscribe_internal_chat_events
from app.services.internal_chat_policy import can_access_room, canonical_direct_pair

router = APIRouter(prefix="/api/v1/internal-chat", tags=["Internal dashboard chat"])
GLOBAL_CHAT_ROOM_ID = UUID("00000000-0000-0000-0000-000000000001")
MAX_MESSAGE_CHARS = 10_000
CHUNK_SIZE = 1024 * 1024


async def _get_accessible_room(db: AsyncSession, room_id: UUID, actor: User) -> InternalChatRoom:
    room = await db.get(InternalChatRoom, room_id)
    # Return 404 for both missing and private rooms to avoid room enumeration.
    if room is None or not can_access_room(room.kind, room.user_low_id, room.user_high_id, actor.id):
        raise HTTPException(status_code=404, detail="Chat room not found")
    return room


def _safe_filename(raw_name: str | None) -> str:
    name = Path(raw_name or "attachment").name
    name = re.sub(r"[^A-Za-z0-9._() -]", "_", name).strip(" .")
    return (name or "attachment")[:255]


def _message_view(message: InternalChatMessage, sender_email: str) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "room_id": str(message.room_id),
        "sender_user_id": str(message.sender_user_id),
        "sender_email": sender_email,
        "content": message.content,
        "created_at": message.created_at.isoformat() if message.created_at else None,
        "attachment": ({
            "filename": message.attachment_filename,
            "content_type": message.attachment_content_type or "application/octet-stream",
            "size_bytes": message.attachment_size_bytes,
            "url": f"/api/v1/internal-chat/messages/{message.id}/attachment",
        } if message.attachment_path else None),
    }


@router.get("/contacts")
async def list_contacts(
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    users = (await db.scalars(
        select(User).where(User.is_active.is_(True), User.id != actor.id).order_by(User.email.asc()).limit(500)
    )).all()
    return [{"id": str(user.id), "email": user.email, "role": user.role} for user in users]


@router.get("/rooms")
async def list_rooms(
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    rooms = (await db.scalars(
        select(InternalChatRoom).where(
            or_(
                InternalChatRoom.id == GLOBAL_CHAT_ROOM_ID,
                and_(InternalChatRoom.kind == "direct", or_(
                    InternalChatRoom.user_low_id == actor.id,
                    InternalChatRoom.user_high_id == actor.id,
                )),
            )
        )
    )).all()
    result = []
    for room in rooms:
        last_message = await db.scalar(
            select(InternalChatMessage).where(InternalChatMessage.room_id == room.id)
            .order_by(InternalChatMessage.created_at.desc(), InternalChatMessage.id.desc()).limit(1)
        )
        other_user = None
        if room.kind == "direct":
            other_id = room.user_high_id if room.user_low_id == actor.id else room.user_low_id
            other_user = await db.get(User, other_id) if other_id else None
            if other_user is None or not other_user.is_active:
                continue
        result.append({
            "id": str(room.id),
            "kind": room.kind,
            "title": "Everyone" if room.kind == "all" else (other_user.email if other_user else "Direct message"),
            "other_user": ({"id": str(other_user.id), "email": other_user.email, "role": other_user.role} if other_user else None),
            "updated_at": room.updated_at.isoformat() if room.updated_at else None,
            "last_message": ({
                "content": last_message.content,
                "sender_email": await db.scalar(select(User.email).where(User.id == last_message.sender_user_id)),
                "created_at": last_message.created_at.isoformat() if last_message.created_at else None,
                "has_attachment": bool(last_message.attachment_path),
            } if last_message else None),
        })
    result.sort(key=lambda item: (
        item["kind"] != "all",
        -(datetime.fromisoformat(item["updated_at"]).timestamp() if item["updated_at"] else 0),
    ))
    return {"items": result}


@router.post("/rooms/direct/{other_user_id}")
async def create_or_get_direct_room(
    other_user_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if other_user_id == actor.id:
        raise HTTPException(status_code=422, detail="You cannot start a direct chat with yourself")
    other = await db.scalar(select(User).where(User.id == other_user_id, User.is_active.is_(True)))
    if other is None:
        raise HTTPException(status_code=404, detail="Active user not found")
    low_id, high_id = canonical_direct_pair(actor.id, other.id)
    room = await db.scalar(select(InternalChatRoom).where(
        InternalChatRoom.kind == "direct",
        InternalChatRoom.user_low_id == low_id,
        InternalChatRoom.user_high_id == high_id,
    ))
    if room is None:
        room = InternalChatRoom(
            kind="direct", title=None, user_low_id=low_id, user_high_id=high_id,
            created_by_user_id=actor.id,
        )
        db.add(room)
        try:
            await db.commit()
            await db.refresh(room)
        except IntegrityError:
            await db.rollback()
            room = await db.scalar(select(InternalChatRoom).where(
                InternalChatRoom.kind == "direct",
                InternalChatRoom.user_low_id == low_id,
                InternalChatRoom.user_high_id == high_id,
            ))
            if room is None:
                raise
    return {"id": str(room.id), "kind": "direct", "title": other.email,
            "other_user": {"id": str(other.id), "email": other.email, "role": other.role}}


@router.get("/rooms/{room_id}/messages")
async def list_messages(
    room_id: UUID,
    limit: int = 60,
    before_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    await _get_accessible_room(db, room_id, actor)
    limit = max(1, min(limit, 100))
    statement = select(InternalChatMessage, User.email).join(
        User, User.id == InternalChatMessage.sender_user_id
    ).where(InternalChatMessage.room_id == room_id)
    if before_id:
        cursor = await db.get(InternalChatMessage, before_id)
        if cursor is None or cursor.room_id != room_id:
            raise HTTPException(status_code=400, detail="Invalid message cursor")
        statement = statement.where(or_(
            InternalChatMessage.created_at < cursor.created_at,
            and_(InternalChatMessage.created_at == cursor.created_at, InternalChatMessage.id < cursor.id),
        ))
    rows = (await db.execute(statement.order_by(
        InternalChatMessage.created_at.desc(), InternalChatMessage.id.desc()
    ).limit(limit))).all()
    rows.reverse()
    return {"items": [_message_view(message, email) for message, email in rows]}


async def _save_attachment(file: UploadFile, room_id: UUID) -> tuple[Path, str, str, int]:
    max_bytes = settings.internal_chat_attachment_max_mb * 1024 * 1024
    filename = _safe_filename(file.filename)
    # Strip codec parameters so recorded audio such as audio/webm;codecs=opus
    # is normalized to a browser-playable media type for authenticated previews.
    content_type = (file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream")
    content_type = content_type.split(";", 1)[0].strip().lower()[:255]
    suffix = Path(filename).suffix.lower()
    suffix = suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix) else ".bin"
    folder = settings.uploads_dir / "internal-chat" / str(room_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{secrets.token_hex(20)}{suffix}"
    total = 0
    try:
        with path.open("xb") as output:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Chat attachments cannot exceed {settings.internal_chat_attachment_max_mb} MB.",
                    )
                output.write(chunk)
        if total == 0:
            raise HTTPException(status_code=400, detail="The selected attachment is empty")
        return path, filename, content_type, total
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.post("/rooms/{room_id}/messages", status_code=status.HTTP_201_CREATED)
async def send_message(
    room_id: UUID,
    content: str = Form(default=""),
    file: UploadFile | None = File(default=None),
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    room = await _get_accessible_room(db, room_id, actor)
    content = content.strip()
    if len(content) > MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail=f"Messages cannot exceed {MAX_MESSAGE_CHARS} characters")
    if not content and file is None:
        raise HTTPException(status_code=422, detail="Write a message or attach a file")

    saved: tuple[Path, str, str, int] | None = None
    try:
        if file is not None:
            saved = await _save_attachment(file, room_id)
        message = InternalChatMessage(
            room_id=room.id,
            sender_user_id=actor.id,
            content=content,
            attachment_path=str(saved[0]) if saved else None,
            attachment_filename=saved[1] if saved else None,
            attachment_content_type=saved[2] if saved else None,
            attachment_size_bytes=saved[3] if saved else None,
        )
        room.updated_at = datetime.now(timezone.utc)
        db.add(message)
        await db.commit()
        await db.refresh(message)
        return {"message": _message_view(message, actor.email)}
    except Exception:
        await db.rollback()
        if saved:
            saved[0].unlink(missing_ok=True)
        raise


@router.get("/messages/{message_id}/attachment")
async def download_attachment(
    message_id: UUID,
    db: AsyncSession = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    message = await db.get(InternalChatMessage, message_id)
    if message is None or not message.attachment_path:
        raise HTTPException(status_code=404, detail="Attachment not found")
    room = await _get_accessible_room(db, message.room_id, actor)
    path = Path(message.attachment_path).resolve()
    root = (settings.uploads_dir / "internal-chat").resolve()
    if not path.is_file() or root not in path.parents:
        raise HTTPException(status_code=404, detail="Attachment is unavailable")
    requested_media_type = message.attachment_content_type or "application/octet-stream"
    # Only render a narrow set of passive media types inline. SVG and arbitrary
    # client-declared MIME types are downloaded as octet-stream instead.
    safe_inline_types = {
        "image/jpeg", "image/png", "image/gif", "image/webp",
        "video/mp4", "video/webm", "video/quicktime",
        "audio/mpeg", "audio/mp4", "audio/ogg", "audio/webm", "audio/aac", "audio/wav",
    }
    inline = requested_media_type in safe_inline_types
    media_type = requested_media_type if inline else "application/octet-stream"
    disposition = "inline" if inline else "attachment"
    safe_name = _safe_filename(message.attachment_filename)
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Content-Disposition": f'{disposition}; filename="{safe_name}"',
                 "X-Content-Type-Options": "nosniff",
                 "Cache-Control": "private, no-store",
                 "Content-Security-Policy": "sandbox; default-src 'none'"},
    )


async def _persist_websocket_text_message(
    user_id: UUID,
    session_id: str,
    room_id: UUID,
    content: str,
) -> UUID:
    """Validate the live account session and persist a text-only WS message."""
    content = content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="Write a message before sending")
    if len(content) > MAX_MESSAGE_CHARS:
        raise HTTPException(status_code=422, detail=f"Messages cannot exceed {MAX_MESSAGE_CHARS} characters")

    async with AsyncSessionLocal() as db:
        actor = await db.get(User, user_id)
        account_session = await db.get(AccountSession, user_id)
        if (
            actor is None or not actor.is_active or account_session is None
            or account_session.revoked_at is not None
            or str(account_session.session_id) != session_id
            or account_session.expires_at <= datetime.now(timezone.utc)
        ):
            raise HTTPException(status_code=401, detail="Your account session is no longer active")
        room = await _get_accessible_room(db, room_id, actor)
        message = InternalChatMessage(
            room_id=room.id,
            sender_user_id=actor.id,
            content=content,
        )
        room.updated_at = datetime.now(timezone.utc)
        db.add(message)
        await db.commit()
        await db.refresh(message)
        return message.id


async def _deliver_call_event(websocket: WebSocket, event: dict[str, Any], peer_id: UUID, joined_call: UUID | None) -> UUID | None:
    """Forward one call event to this socket; returns the (possibly cleared) joined room."""
    try:
        room_id = UUID(str(event["room_id"]))
    except (KeyError, ValueError, TypeError):
        return joined_call
    kind = event.get("call_event")
    if kind == "signal":
        if str(event.get("to_peer_id")) != str(peer_id):
            return joined_call
        async with AsyncSessionLocal() as db:
            signal = await call_rooms.take_signal(db, UUID(str(event.get("signal_id"))), peer_id)
            await db.commit()
        if signal:
            await websocket.send_json({"type": "call_signal", **signal})
        return joined_call
    if kind == "presence" and joined_call == room_id:
        async with AsyncSessionLocal() as db:
            participants = await call_rooms.participants_view(db, room_id)
        if any(item["peer_id"] == str(peer_id) for item in participants):
            await websocket.send_json({"type": "call_presence", "room_id": str(room_id), "participants": participants})
        else:   # replaced by another tab/device, or dropped as stale
            await websocket.send_json({"type": "call_ended", "room_id": str(room_id), "reason": "removed"})
            joined_call = None
    elif kind == "closed" and joined_call == room_id:
        await websocket.send_json({"type": "call_ended", "room_id": str(room_id), "reason": "closed"})
        joined_call = None
    await websocket.send_json({"type": "call_rooms_changed"})
    return joined_call


async def _call_command(
    db: AsyncSession, actor: User, command: str, payload: dict[str, Any], peer_id: UUID, joined_call: UUID | None,
) -> tuple[dict[str, Any], UUID | None]:
    """Voice/video room commands. Each one commits its own change (and NOTIFY)."""
    if command == "calls.config":
        return {"ice_servers": call_rooms.ice_servers(), "max_participants": call_rooms.MAX_PARTICIPANTS}, joined_call
    if command == "calls.list":
        result = await call_rooms.list_rooms(db, actor)
    elif command == "calls.create":
        result = await call_rooms.create_room(db, actor, name=payload.get("name"), kind=payload.get("kind"), password=payload.get("password"))
    elif command == "calls.join":
        room_id = UUID(str(payload.get("room_id", "")))
        if joined_call is not None:
            await call_rooms.leave_room(db, peer_id)
        result = await call_rooms.join_room(db, actor, room_id=room_id, password=payload.get("password"), peer_id=peer_id)
        joined_call = room_id
    elif command == "calls.leave":
        await call_rooms.leave_room(db, peer_id)
        result, joined_call = {"ok": True}, None
    elif command == "calls.signal":
        if joined_call is None:
            raise HTTPException(status_code=409, detail="Join the call first")
        await call_rooms.relay_signal(
            db, actor, from_peer_id=peer_id, to_peer_id=payload.get("to_peer_id"),
            signal_type=payload.get("signal_type"), data=payload.get("data"),
        )
        result = {"ok": True}
    elif command == "calls.media":
        await call_rooms.set_media(db, peer_id, audio=payload.get("audio"), video=payload.get("video"))
        result = {"ok": True}
    elif command == "calls.close":
        await call_rooms.close_room(db, actor, UUID(str(payload.get("room_id", ""))))
        result = {"ok": True}
    else:
        raise HTTPException(status_code=422, detail="Unsupported call command")
    await db.commit()
    return result, joined_call


@router.websocket("/ws")
async def internal_chat_websocket(websocket: WebSocket):
    origin = websocket.headers.get("origin")
    # if origin and origin.rstrip("/") not in {item.rstrip("/") for item in settings.origins}:
    #     await websocket.close(code=4403)
    #     return
    token = websocket.cookies.get("aiw_session")
    if not token:
        await websocket.close(code=4401)
        return
    try:
        claims = decode_access_claims(token)
        user_id = UUID(claims["sub"])
        session_id = str(claims.get("jti"))
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        await websocket.close(code=4401)
        return

    async with AsyncSessionLocal() as db:
        actor = await db.get(User, user_id)
        account_session = await db.get(AccountSession, user_id)
        if (
            actor is None or not actor.is_active or account_session is None
            or account_session.revoked_at is not None
            or str(account_session.session_id) != session_id
            or account_session.expires_at <= datetime.now(timezone.utc)
        ):
            await websocket.close(code=4401)
            return

    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
    subscription = None
    call_subscription = None
    receive_task: asyncio.Task[Any] | None = None
    # This connection's identity inside voice/video rooms (one room at a time).
    peer_id = uuid4()
    joined_call: UUID | None = None
    try:
        subscription = await subscribe_internal_chat_events(queue)
        call_subscription = await subscribe_call_events(queue)
    except Exception:
        if subscription is not None:
            await subscription.close()
        await websocket.close(code=1013)
        return

    try:
        await websocket.accept()
        await websocket.send_json({"type": "ready"})
        receive_task = asyncio.create_task(websocket.receive_json())
        last_auth_check = asyncio.get_running_loop().time()

        while True:
            event_task = asyncio.create_task(queue.get())
            done, _pending = await asyncio.wait(
                {receive_task, event_task},
                timeout=10,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if event_task in done:
                event = event_task.result()
                if event.get("call_event"):
                    joined_call = await _deliver_call_event(websocket, event, peer_id, joined_call)
                    event = {}
                try:
                    event_room_id = UUID(str(event["room_id"]))
                except (KeyError, ValueError, TypeError):
                    event_room_id = None
                if event_room_id:
                    async with AsyncSessionLocal() as db:
                        room = await db.get(InternalChatRoom, event_room_id)
                        if room and can_access_room(room.kind, room.user_low_id, room.user_high_id, user_id):
                            await websocket.send_json({
                                "type": "message_created",
                                "room_id": str(event_room_id),
                                "message_id": str(event.get("message_id", "")),
                                "sender_user_id": str(event.get("sender_user_id", "")),
                            })
            else:
                event_task.cancel()
                await asyncio.gather(event_task, return_exceptions=True)

            if receive_task in done:
                payload = receive_task.result()
                receive_task = asyncio.create_task(websocket.receive_json())
                command_id = str(payload.get("command_id", ""))[:100] if isinstance(payload, dict) else ""
                command_type = str(payload.get("type", "")) if isinstance(payload, dict) else ""
                try:
                    async with AsyncSessionLocal() as db:
                        actor = await db.get(User, user_id)
                        account_session = await db.get(AccountSession, user_id)
                        if (
                            actor is None or not actor.is_active or account_session is None
                            or account_session.revoked_at is not None
                            or str(account_session.session_id) != session_id
                            or account_session.expires_at <= datetime.now(timezone.utc)
                        ):
                            await websocket.close(code=4401)
                            return

                        if command_type == "send_text":
                            room_id = UUID(str(payload.get("room_id", "")))
                            raw_content = payload.get("content")
                            if not isinstance(raw_content, str):
                                raise HTTPException(status_code=422, detail="Message content must be text")
                            message_id = await _persist_websocket_text_message(
                                user_id=user_id, session_id=session_id, room_id=room_id, content=raw_content,
                            )
                            result = {"message_id": str(message_id)}
                        elif command_type == "rooms.list":
                            result = await list_rooms(db=db, actor=actor)
                        elif command_type == "contacts.list":
                            result = await list_contacts(db=db, actor=actor)
                        elif command_type == "messages.list":
                            room_id = UUID(str(payload.get("room_id", "")))
                            before_raw = payload.get("before_id")
                            before_id = UUID(str(before_raw)) if before_raw else None
                            limit = max(1, min(int(payload.get("limit", 100)), 100))
                            result = await list_messages(
                                room_id=room_id, limit=limit, before_id=before_id, db=db, actor=actor,
                            )
                        elif command_type == "rooms.create_direct":
                            other_user_id = UUID(str(payload.get("other_user_id", "")))
                            result = await create_or_get_direct_room(
                                other_user_id=other_user_id, db=db, actor=actor,
                            )
                        elif command_type.startswith("calls."):
                            result, joined_call = await _call_command(db, actor, command_type, payload, peer_id, joined_call)
                        else:
                            raise HTTPException(status_code=422, detail="Unsupported chat command")
                    await websocket.send_json({
                        "type": "command_result", "command_id": command_id, "result": result,
                    })
                except HTTPException as exc:
                    if exc.status_code == 401:
                        await websocket.close(code=4401)
                        return
                    await websocket.send_json({
                        "type": "command_error", "command_id": command_id, "message": str(exc.detail),
                    })
                except (ValueError, TypeError) as exc:
                    await websocket.send_json({
                        "type": "command_error", "command_id": command_id,
                        "message": f"Invalid chat command: {exc}",
                    })

            now = asyncio.get_running_loop().time()
            if now - last_auth_check >= 25:
                async with AsyncSessionLocal() as db:
                    current_user = await db.get(User, user_id)
                    current_session = await db.get(AccountSession, user_id)
                    if (
                        current_user is None or not current_user.is_active or current_session is None
                        or current_session.revoked_at is not None
                        or str(current_session.session_id) != session_id
                        or current_session.expires_at <= datetime.now(timezone.utc)
                    ):
                        await websocket.close(code=4401)
                        return
                    if joined_call is not None:
                        still_in_call = await call_rooms.touch_peer(db, peer_id)
                        await call_rooms.cleanup_stale(db)
                        await db.commit()
                        if not still_in_call:
                            await websocket.send_json({"type": "call_ended", "room_id": str(joined_call), "reason": "removed"})
                            joined_call = None
                await websocket.send_json({"type": "heartbeat", "server_time": datetime.now(timezone.utc).isoformat()})
                last_auth_check = now
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close(code=1011)
        except Exception:
            pass
    finally:
        if receive_task is not None and not receive_task.done():
            receive_task.cancel()
            await asyncio.gather(receive_task, return_exceptions=True)
        if joined_call is not None:
            try:   # leaving the page or losing the socket leaves the call
                async with AsyncSessionLocal() as db:
                    await call_rooms.leave_room(db, peer_id)
                    await db.commit()
            except Exception:
                pass
        for sub in (subscription, call_subscription):
            if sub is not None:
                try:
                    await sub.close()
                except Exception:
                    pass
