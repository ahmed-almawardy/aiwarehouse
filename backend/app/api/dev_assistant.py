from __future__ import annotations

from typing import Literal
from uuid import UUID
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import require_roles
from app.core.config import settings
from app.db.session import get_db
from app.models.entities import ChatMessage, Conversation, User
from app.services.speech_transcription import TranscriptionError, transcribe_dev_audio
from app.services.dev_assistant import (
    execute_dev_command,
    provider_is_allowed_for_environment,
)

router = APIRouter(prefix="/api/v1/dev-assistant", tags=["Dev voice assistant"])


class DevAssistantCommand(BaseModel):
    command: str = Field(min_length=1, max_length=4000)
    language: Literal["ar", "en"] = "ar"
    conversation_id: UUID | None = None


def _message_view(message: ChatMessage) -> dict:
    return {
        "id": str(message.id),
        "role": message.role,
        "content": message.content,
        "mode": message.mode,
        "created_at": message.created_at.isoformat() if message.created_at else None,
        "response": message.response_json,
        "error": message.error,
    }


@router.post("/transcribe")
async def transcribe_voice_audio(
    audio: UploadFile = File(...),
    language: Literal["ar", "en"] = Form("ar"),
    user: User = Depends(require_roles("dev")),
):
    """Transcribe a Dev-only voice clip using the environment's approved ASR provider."""
    if not provider_is_allowed_for_environment(settings.app_env, settings.chat_provider, settings.chat_model):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Voice transcription is not configured for this environment.",
        )

    allowed_types = {
        "audio/webm", "audio/mp4", "audio/ogg", "audio/wav",
        "audio/x-wav", "audio/mpeg", "audio/mp3", "audio/flac",
    }
    content_type = (audio.content_type or "application/octet-stream").split(";", 1)[0].strip().lower()
    if content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="Unsupported audio format. Use WebM, MP4, OGG, WAV, MP3 or FLAC.")

    max_bytes = settings.voice_audio_max_mb * 1024 * 1024
    raw_audio = await audio.read(max_bytes + 1)
    if not raw_audio:
        raise HTTPException(status_code=422, detail="Audio recording is empty.")
    if len(raw_audio) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Audio recording exceeds {settings.voice_audio_max_mb} MB.")

    fallback_extension = {"audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "ogg", "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/flac": "flac"}[content_type]
    filename = audio.filename or f"aiwarehouse-voice.{fallback_extension}"
    try:
        transcript = await transcribe_dev_audio(
            raw_audio, filename=filename, content_type=content_type, language=language
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TranscriptionError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": transcript, "language": language}


@router.post("/command")
async def execute_voice_command(
    payload: DevAssistantCommand,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles("dev")),
):
    """Voice-AI command endpoint reserved exclusively for the Dev role.

    No LangGraph mutation tools or arbitrary SQL are reachable from this route.
    """
    if not provider_is_allowed_for_environment(settings.app_env, settings.chat_provider, settings.chat_model):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Dev voice assistant requires Groq or Cloudflare chat in development, "
                "or the OpenAI/GPT chat provider in production."
            ),
        )

    try:
        result = await execute_dev_command(
            db,
            command=payload.command,
            language=payload.language,
            owner_user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        # Do not expose provider, database, prompt, or filesystem internals.
        raise HTTPException(
            status_code=502,
            detail="The voice assistant could not complete this read-only request. Please try again.",
        ) from exc

    if payload.conversation_id:
        conversation = await db.scalar(
            select(Conversation).where(
                Conversation.id == payload.conversation_id,
                Conversation.owner_user_id == user.id,
            )
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        conversation = Conversation(owner_user_id=user.id, title=payload.command[:64])
        db.add(conversation)
        await db.flush()

    user_message = ChatMessage(
        conversation_id=conversation.id,
        role="user",
        content=payload.command.strip(),
        mode="database",
    )
    assistant_message = ChatMessage(
        conversation_id=conversation.id,
        role="assistant",
        content=str(result.get("answer") or ""),
        mode="database",
        response_json=result,
    )
    db.add_all([user_message, assistant_message])
    conversation.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(conversation)
    await db.refresh(user_message)
    await db.refresh(assistant_message)

    return {
        "conversation": {
            "id": str(conversation.id),
            "title": conversation.title,
            "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
            "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
        },
        "user_message": _message_view(user_message),
        "assistant_message": _message_view(assistant_message),
        "result": result,
    }
