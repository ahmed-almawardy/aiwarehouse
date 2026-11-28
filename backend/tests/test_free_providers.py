"""Tests for configured online providers and the legacy Pollinations adapter."""
import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai.providers import gemini as gemini_provider
from app.ai.providers import pollinations as pollinations_provider  # legacy direct-provider tests
from app.ai.providers import modelscope as modelscope_provider
from app.ai.providers import ai_horde as ai_horde_provider  # legacy direct-provider tests
from app.ai.providers import civitai as civitai_provider
from app.ai.providers.fallback import FallbackImageGenerator
from app.core.config import settings
from app.services import speech_transcription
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
async def test_gemini_vision_describe_posts_multimodal_json_and_validates(monkeypatch):
    captured = []

    def handler(url, **kwargs):
        body = kwargs["json"]
        assert body["model"] == settings.vision_model
        content = body["messages"][1]["content"]
        assert content[0]["type"] == "text"
        assert content[1]["type"] == "image_url"
        assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        return FakeResponse(_chat_completion_payload(json.dumps(PAYLOAD, ensure_ascii=False)))

    monkeypatch.setattr(gemini_provider.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler, captured))
    monkeypatch.setattr(gemini_provider, "_data_url", lambda _path, max_side=1400: "data:image/jpeg;base64,ZmFrZQ==")
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini-key")

    provider = gemini_provider.GeminiVisionProvider()
    result = await provider.describe(Path("unused.jpg"))

    assert captured[0]["url"].endswith("/chat/completions")
    assert result["description"].startswith("الوصف بالعربية:")
    assert result["description_ar"] == PAYLOAD["description_ar"]
    assert result["description_en"] == PAYLOAD["description_en"]


@pytest.mark.asyncio
async def test_gemini_vision_verify_rejects_unknown_candidate_id(monkeypatch, tmp_path):
    reference = tmp_path / "reference.jpg"
    candidate = tmp_path / "candidate.jpg"
    reference.write_bytes(b"r")
    candidate.write_bytes(b"c")
    verification = {
        "relation": "same_product",
        "candidate_product_id": "not-a-real-id",
        "confidence": 0.9,
        "explanation": "Looks identical.",
    }

    def handler(url, **kwargs):
        return FakeResponse(_chat_completion_payload(json.dumps(verification)))

    monkeypatch.setattr(gemini_provider.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler, []))
    monkeypatch.setattr(gemini_provider, "_data_url", lambda _path, max_side=1400: "data:image/jpeg;base64,ZmFrZQ==")
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini-key")

    provider = gemini_provider.GeminiVisionProvider()
    result = await provider.verify(reference, [{"product_id": "product-1", "image_path": str(candidate)}])

    assert result["candidate_product_id"] is None
    assert result["relation"] == "uncertain"


def test_gemini_extract_json_object_handles_fenced_and_plain_text():
    assert gemini_provider._extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert gemini_provider._extract_json_object('noise {"a": 1} tail') == {"a": 1}
    with pytest.raises(ValueError):
        gemini_provider._extract_json_object("no json here")


def test_factory_configures_sensenova_primary_and_cogview_background_fallback(monkeypatch):
    from app.ai import factory
    from app.ai.providers.sensenova import SenseNovaImageGenerator
    from app.ai.providers.zhipu_cogview import ZhipuCogViewBackgroundGenerator

    monkeypatch.setattr(settings, "image_generation_provider", "sensenova")
    monkeypatch.setattr(settings, "image_generation_fallback_provider", "zhipu_cogview")
    monkeypatch.setattr(settings, "sensenova_api_key", "test-sensenova-key")
    monkeypatch.setattr(settings, "zhipu_api_key", "test-zhipu-key")
    factory.get_image_generator.cache_clear()

    image_generator = factory.get_image_generator()

    assert isinstance(image_generator, FallbackImageGenerator)
    assert isinstance(image_generator.primary, SenseNovaImageGenerator)
    assert isinstance(image_generator.backup, ZhipuCogViewBackgroundGenerator)
    assert image_generator.primary_name == "sensenova"
    assert image_generator.backup_name == "zhipu_cogview"
    factory.get_image_generator.cache_clear()


def test_factory_configures_civitai_juggernaut_primary_and_qwen_fallback(monkeypatch):
    from app.ai import factory
    from app.ai.providers.groq import GroqVisionProvider

    monkeypatch.setattr(settings, "vision_provider", "groq")
    monkeypatch.setattr(settings, "groq_api_key", "test-groq-key")
    monkeypatch.setattr(settings, "image_generation_provider", "civitai_sdxl")
    monkeypatch.setattr(settings, "image_generation_model", "urn:air:sdxl:checkpoint:civitai:101055@128078")
    monkeypatch.setattr(settings, "image_generation_fallback_provider", "civitai_qwen_edit")
    factory.get_vision_provider.cache_clear()
    factory.get_image_generator.cache_clear()

    image_generator = factory.get_image_generator()
    assert isinstance(factory.get_vision_provider(), GroqVisionProvider)
    assert isinstance(image_generator, FallbackImageGenerator)
    assert isinstance(image_generator.primary, civitai_provider.CivitaiJuggernautXLImageGenerator)
    assert isinstance(image_generator.backup, civitai_provider.CivitaiQwenImageEditGenerator)
    assert image_generator.primary.provider_name == "civitai_sdxl"
    assert image_generator.backup.provider_name == "civitai_qwen_edit"


@pytest.mark.asyncio
async def test_pollinations_generate_variants_falls_back_to_generations(monkeypatch, tmp_path):
    captured = []
    png = base64.b64encode(b"fake-png").decode("ascii")
    source = tmp_path / "source.jpg"

    from PIL import Image
    Image.new("RGB", (8, 8), "red").save(source)

    def handler(url, **kwargs):
        captured.append(url)
        if url.endswith("/images/edits"):
            # Anonymous tier: edits unavailable -> fall back to generations.
            return FakeResponse({"error": "edits unavailable"}, status_code=403)
        assert kwargs["json"]["model"] == "flux"
        assert "response_format" in kwargs["json"]
        return FakeResponse({"data": [{"b64_json": png}]})

    monkeypatch.setattr(pollinations_provider.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler, []))
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "pollinations_api_key", "")

    generator = pollinations_provider.PollinationsImageGenerator()
    results = await generator.generate_variants(
        source, {"subject": "chair", "preservation_constraints": ["keep geometry"], "colors": ["red"], "materials": ["wood"]}
    )

    assert captured and all(url.endswith("/images/generations") for url in captured), \
        "no key configured: edits must not even be attempted"
    assert len(results) == 3
    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    for item in results:
        assert Path(item["path"]).read_bytes() == b"fake-png"


@pytest.mark.asyncio
async def test_pollinations_uses_edits_endpoint_when_key_configured(monkeypatch, tmp_path):
    captured = []
    png = base64.b64encode(b"edited-png").decode("ascii")
    source = tmp_path / "source.jpg"

    from PIL import Image
    Image.new("RGB", (8, 8), "blue").save(source)

    def handler(url, **kwargs):
        captured.append(url)
        assert kwargs["files"] is not None
        return FakeResponse({"data": [{"b64_json": png}]})

    monkeypatch.setattr(pollinations_provider.httpx, "AsyncClient", lambda **kw: FakeAsyncClient(handler, []))
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "pollinations_api_key", "test-pollinations-key")

    generator = pollinations_provider.PollinationsImageGenerator()
    results = await generator.generate_variants(
        source, {"subject": "mug", "preservation_constraints": [], "colors": [], "materials": []}
    )

    assert captured and all(url.endswith("/images/edits") for url in captured)
    assert Path(results[0]["path"]).read_bytes() == b"edited-png"


def test_pollinations_extract_image_rejects_url_only_entries():
    with pytest.raises(RuntimeError):
        pollinations_provider.PollinationsImageGenerator._extract_image({"data": [{"url": "https://x/y.png"}]})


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


def test_free_providers_allowed_in_every_environment():
    assert provider_is_allowed_for_environment("development", "groq")
    assert provider_is_allowed_for_environment("production", "groq")
    assert provider_is_allowed_for_environment("production", "gemini")
    assert provider_is_allowed_for_environment("staging", "pollinations")
    # Legacy policy preserved:
    assert provider_is_allowed_for_environment("development", "cloudflare")
    assert provider_is_allowed_for_environment("production", "openai", "gpt-4o")
    assert not provider_is_allowed_for_environment("production", "cloudflare")
    assert not provider_is_allowed_for_environment("development", "openai", "gpt-4o")
