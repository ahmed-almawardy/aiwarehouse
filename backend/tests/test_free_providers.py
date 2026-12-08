"""Tests for the configured online providers (Groq speech) and the Dev assistant provider policy.

The removed providers (Gemini, ModelScope, Civitai, AI Horde, Pollinations, SenseNova, CogView) are no longer tested here."""
import json
from types import SimpleNamespace

import pytest

from app.core.config import settings
from app.services.dev_assistant import provider_is_allowed_for_environment


PAYLOAD = {
    "subject": "Office chair",
    "description_ar": "كرسي مكتب مبطن بظهر قابل للتعديل وقاعدة معدنية.",
    "description_en": "An upholstered office chair with an adjustable backrest and a metal base.",
    "primary_color_name": "Black",
    "primary_color_hex": "#202020",
    "primary_color_confidence": 0.96,
    "objects": ["chair"],
    "colors": ["black"],
    "materials": ["fabric", "metal"],
    "preservation_constraints": ["Preserve the visible chair geometry and upholstery."],
    "generation_prompt": "A faithful product photograph of an office chair.",
}


def _chat_completion_payload(text: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


class FakeResponse:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.headers = {"content-type": "application/json"}
        self.text = json.dumps(payload)

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}", request=None, response=self
            )

    def json(self):
        return self._payload


class FakeAsyncClient:
    def __init__(self, handler, captured):
        self._handler = handler
        self._captured = captured

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, json=None, data=None, files=None):
        self._captured.append({"url": url, "headers": headers or {}, "json": json, "data": data, "files": files})
        return self._handler(url, json=json, data=data, files=files)


@pytest.mark.asyncio
async def test_groq_transcription_uses_whisper_model(monkeypatch):
    captured = {}

    class FakeTranscriptions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(text="  كرسي مكتب  ")

    monkeypatch.setattr(settings, "chat_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq-key")
    monkeypatch.setattr(settings, "groq_asr_model", "whisper-large-v3-turbo")
    monkeypatch.setattr(settings, "app_env", "development")

    import app.services.speech_transcription as st

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            captured["client"] = kwargs

        @property
        def audio(self):
            return SimpleNamespace(transcriptions=FakeTranscriptions())

    monkeypatch.setattr(st, "AsyncOpenAI", FakeAsyncOpenAI)

    transcript = await st.transcribe_dev_audio(
        b"audio-bytes", filename="voice.ogg", content_type="audio/ogg", language="ar"
    )

    assert captured["client"]["api_key"] == "test-groq-key"
    assert captured["client"]["base_url"] == "https://api.groq.com/openai/v1"
    assert captured["model"] == "whisper-large-v3-turbo"
    assert captured["language"] == "ar"
    assert transcript == "كرسي مكتب"


def test_dev_assistant_provider_policy_per_environment():
    """Development: Cloudflare or Groq. Production: OpenAI GPT models only. Anything else is refused."""
    assert provider_is_allowed_for_environment("development", "groq")
    assert provider_is_allowed_for_environment("development", "cloudflare")
    assert provider_is_allowed_for_environment("production", "openai", "gpt-4o")
    assert not provider_is_allowed_for_environment("production", "groq")
    assert not provider_is_allowed_for_environment("production", "cloudflare")
    assert not provider_is_allowed_for_environment("production", "openai", "o3")
    assert not provider_is_allowed_for_environment("development", "openai", "gpt-4o")
    assert not provider_is_allowed_for_environment("staging", "groq")
