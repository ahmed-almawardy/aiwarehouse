"""Server-side transcription for the Dev voice assistant.

The browser records audio with MediaRecorder and uploads the finished clip here.
This avoids the browser Web Speech API's remote recognition service, which can
fail with SpeechRecognitionErrorEvent(error="network"). Provider access is
selected server-side and follows the same environment policy as the Dev assistant.
"""
from __future__ import annotations

import base64
from typing import Literal

import httpx
from openai import AsyncOpenAI

from app.core.config import settings
from app.services.dev_assistant import provider_is_allowed_for_environment


class TranscriptionError(RuntimeError):
    """Raised when the configured speech-to-text provider cannot transcribe audio."""


async def transcribe_dev_audio(
    audio: bytes,
    *,
    filename: str,
    content_type: str,
    language: Literal["ar", "en"],
) -> str:
    if not audio:
        raise ValueError("Audio recording is empty.")
    if not provider_is_allowed_for_environment(settings.app_env, settings.chat_provider, settings.chat_model):
        raise TranscriptionError("Voice transcription provider is not allowed in this environment.")

    provider = settings.chat_provider.strip().lower()
    prompt = (
        "AI Warehouse product catalog voice command. Product names, brands, SKUs, "
        "barcodes, inventory and activity reports may be mentioned. Preserve identifiers and numbers exactly."
    )

    try:
        if provider == "cloudflare":
            if not settings.cloudflare_account_id or not settings.cloudflare_api_token:
                raise TranscriptionError("Cloudflare account credentials are not configured.")
            endpoint = (
                "https://api.cloudflare.com/client/v4/accounts/"
                f"{settings.cloudflare_account_id}/ai/run/{settings.cloudflare_asr_model}"
            )
            body = {
                "audio": base64.b64encode(audio).decode("ascii"),
                "task": "transcribe",
                "language": language,
                "vad_filter": True,
                "initial_prompt": prompt,
                "condition_on_previous_text": False,
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
                response = await client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {settings.cloudflare_api_token}"},
                    json=body,
                )
                response.raise_for_status()
                payload = response.json()
            result = payload.get("result", payload) if isinstance(payload, dict) else {}
            transcript = result.get("text", "") if isinstance(result, dict) else ""
        elif provider in {"openai", "groq"}:
            if provider == "groq":
                api_key = settings.groq_api_key or settings.chat_api_key
                if not api_key:
                    raise TranscriptionError("GROQ_API_KEY is not configured.")
                base_url = settings.chat_base_url or "https://api.groq.com/openai/v1"
                model = settings.groq_asr_model
            else:
                api_key = settings.chat_api_key
                if not api_key:
                    raise TranscriptionError("OpenAI API key is not configured.")
                base_url = settings.chat_base_url or None
                model = settings.openai_asr_model

            client = AsyncOpenAI(
                api_key=api_key,
                base_url=base_url,
                timeout=120.0,
                max_retries=2,
            )
            # gpt-transcribe takes a list of possible languages that replaces the singular field (never send both);
            # whisper-1 / gpt-4o-*-transcribe still use ``language``.
            language_args = {"languages": [language]} if model.startswith("gpt-transcribe") else {"language": language}
            response = await client.audio.transcriptions.create(
                model=model,
                file=(filename, audio, content_type),
                **(language_args if language else {}),
                prompt=prompt,
                response_format="json",
                temperature=0.0,
            )
            transcript = getattr(response, "text", "")
        else:
            raise TranscriptionError("Unsupported transcription provider.")
    except (ValueError, TranscriptionError):
        raise
    except httpx.HTTPStatusError as exc:
        # Do not surface provider response bodies or credential-bearing details.
        raise TranscriptionError(f"Speech provider returned HTTP {exc.response.status_code}.") from exc
    except Exception as exc:
        raise TranscriptionError("Speech transcription provider request failed.") from exc

    clean = str(transcript or "").strip()
    if not clean:
        raise TranscriptionError("No speech was detected. Please try speaking a little more clearly.")
    if len(clean) > 4000:
        clean = clean[:4000]
    return clean
