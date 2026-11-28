"""Regression tests for server-side speech transcription (no live provider calls)."""
from __future__ import annotations

import asyncio
import base64
import sys
import types

# Keep policy/transcription tests runnable in lean CI jobs without downloading SDKs.
try:
    import langchain_core.messages  # type: ignore  # noqa: F401
except ImportError:
    langchain_core = types.ModuleType("langchain_core")
    messages = types.ModuleType("langchain_core.messages")
    class _Message:
        def __init__(self, content: str): self.content = content
    messages.HumanMessage = _Message
    messages.SystemMessage = _Message
    sys.modules.setdefault("langchain_core", langchain_core)
    sys.modules.setdefault("langchain_core.messages", messages)

try:
    import langchain_openai  # type: ignore  # noqa: F401
except ImportError:
    factory = types.ModuleType("app.ai.factory")
    factory.get_chat_model = lambda: None  # type: ignore[attr-defined]
    sys.modules.setdefault("app.ai.factory", factory)

try:
    import openai  # type: ignore  # noqa: F401
except ImportError:
    openai_stub = types.ModuleType("openai")
    class _UnusedAsyncOpenAI:
        def __init__(self, *args, **kwargs):
            raise AssertionError("Patch AsyncOpenAI for tests that need it")
    openai_stub.AsyncOpenAI = _UnusedAsyncOpenAI  # type: ignore[attr-defined]
    sys.modules.setdefault("openai", openai_stub)

from app.core.config import settings
from app.services import speech_transcription as speech


def _set_cloudflare(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "chat_provider", "cloudflare")
    monkeypatch.setattr(settings, "chat_model", "@cf/openai/gpt-oss-20b")
    monkeypatch.setattr(settings, "cloudflare_account_id", "account-test")
    monkeypatch.setattr(settings, "cloudflare_api_token", "secret-test-token")
    monkeypatch.setattr(settings, "cloudflare_asr_model", "@cf/openai/whisper-large-v3-turbo")


def test_cloudflare_transcription_posts_base64_audio_and_language_hint(monkeypatch):
    _set_cloudflare(monkeypatch)
    captured = {}

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"success": True, "result": {"text": "ابحث عن المنتج بالكود AX-12"}}

    class Client:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def post(self, url, *, headers, json):
            captured.update(url=url, headers=headers, body=json)
            return Response()

    monkeypatch.setattr(speech.httpx, "AsyncClient", Client)
    transcript = asyncio.run(speech.transcribe_dev_audio(
        b"webm-audio-bytes", filename="clip.webm", content_type="audio/webm", language="ar"
    ))

    assert transcript == "ابحث عن المنتج بالكود AX-12"
    assert captured["url"].endswith("/ai/run/@cf/openai/whisper-large-v3-turbo")
    assert captured["headers"]["Authorization"] == "Bearer secret-test-token"
    assert base64.b64decode(captured["body"]["audio"]) == b"webm-audio-bytes"
    assert captured["body"]["language"] == "ar"
    assert captured["body"]["task"] == "transcribe"


def test_openai_uses_current_gpt_transcribe_api(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "chat_provider", "openai")
    monkeypatch.setattr(settings, "chat_model", "gpt-6")
    monkeypatch.setattr(settings, "chat_api_key", "test-openai-key")
    monkeypatch.setattr(settings, "chat_base_url", "")
    monkeypatch.setattr(settings, "openai_asr_model", "gpt-transcribe")
    captured = {}

    class Transcriptions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return types.SimpleNamespace(text="Find product SKU AX-12")
    class Audio:
        transcriptions = Transcriptions()
    class Client:
        def __init__(self, **kwargs): captured["client"] = kwargs; self.audio = Audio()

    monkeypatch.setattr(speech, "AsyncOpenAI", Client)
    transcript = asyncio.run(speech.transcribe_dev_audio(
        b"audio", filename="clip.webm", content_type="audio/webm", language="en"
    ))

    assert transcript == "Find product SKU AX-12"
    assert captured["model"] == "gpt-transcribe"
    assert captured["languages"] == ["en"]
    assert captured["file"][:3] == ("clip.webm", b"audio", "audio/webm")
    assert captured["client"]["api_key"] == "test-openai-key"


def test_disallowed_environment_provider_pair_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "chat_provider", "openai")
    monkeypatch.setattr(settings, "chat_model", "gpt-6")
    try:
        asyncio.run(speech.transcribe_dev_audio(
            b"audio", filename="clip.webm", content_type="audio/webm", language="en"
        ))
    except speech.TranscriptionError as exc:
        assert "not allowed" in str(exc)
    else:
        raise AssertionError("Provider/environment mismatch must be rejected")


def test_empty_audio_is_rejected_before_provider_call():
    try:
        asyncio.run(speech.transcribe_dev_audio(
            b"", filename="clip.webm", content_type="audio/webm", language="en"
        ))
    except ValueError as exc:
        assert "empty" in str(exc).lower()
    else:
        raise AssertionError("Empty audio must be rejected")


def test_transcription_endpoint_is_dev_only_and_has_upload_limits():
    from pathlib import Path
    source = Path(__file__).parents[1] / "app" / "api" / "dev_assistant.py"
    code = source.read_text(encoding="utf-8")
    assert '@router.post("/transcribe")' in code
    assert 'user: User = Depends(require_roles("dev"))' in code
    assert "voice_audio_max_mb" in code
    assert "415" in code and "413" in code
