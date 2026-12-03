from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from app.ai.providers import ai_horde as ai_horde_provider
from app.core.config import settings


def _webp_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (80, 120), "#884422").save(buffer, format="WEBP", quality=85)
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, payload=None, *, status_code=200, headers=None):
        self._payload = payload or {}
        self.status_code = status_code
        self.headers = headers or {}
        self.text = str(self._payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        return None


class FakeHordeClient:
    def __init__(self, captured, output_b64):
        self.captured = captured
        self.output_b64 = output_b64
        self.index = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, json=None):
        self.index += 1
        job_id = f"job-{self.index}"
        self.captured.append({"method": "POST", "url": url, "headers": headers, "json": json, "job_id": job_id})
        return FakeResponse({"id": job_id, "kudos": 12.0})

    async def get(self, url, *, headers=None):
        self.captured.append({"method": "GET", "url": url, "headers": headers})
        if "/generate/check/" in url:
            return FakeResponse({"done": True, "faulted": False, "finished": 1})
        return FakeResponse({
            "generations": [{"img": self.output_b64, "censored": False, "model": "Juggernaut XL"}],
            "done": True,
            "faulted": False,
        })

    async def delete(self, url, *, headers=None):
        self.captured.append({"method": "DELETE", "url": url, "headers": headers})
        return FakeResponse({"done": True})


@pytest.mark.asyncio
async def test_ai_horde_edits_the_original_image_with_juggernaut_xl(monkeypatch, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (240, 360), "#336699").save(source)
    captured = []
    output_b64 = base64.b64encode(_webp_bytes()).decode("ascii")

    monkeypatch.setattr(
        ai_horde_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeHordeClient(captured, output_b64),
    )
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "ai_horde_api_key", "test-horde-key")
    monkeypatch.setattr(settings, "ai_horde_client_agent", "CatalogAI:1.0:qa@example.test")
    monkeypatch.setattr(settings, "ai_horde_poll_interval_seconds", 0.001)
    monkeypatch.setattr(settings, "ai_horde_request_timeout_seconds", 10)
    monkeypatch.setattr(settings, "ai_horde_image_model", "Juggernaut XL")
    monkeypatch.setattr(settings, "ai_horde_image_max_dimension", 512)
    monkeypatch.setattr(settings, "ai_horde_denoising_strength", 0.5)

    results = await ai_horde_provider.AIHordeImageGenerator().generate_variants(
        source,
        {
            "subject": "blue ceramic bottle",
            "preservation_constraints": ["Preserve the bottle cap and label."],
        },
    )

    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    submissions = [item for item in captured if item["method"] == "POST"]
    assert len(submissions) == 3
    for request in submissions:
        assert request["url"].endswith("/generate/async")
        assert request["headers"]["apikey"] == "test-horde-key"
        assert request["headers"]["Client-Agent"] == "CatalogAI:1.0:qa@example.test"
        payload = request["json"]
        assert payload["models"] == ["Juggernaut XL"]
        assert payload["source_processing"] == "img2img"
        assert payload["shared"] is False
        assert payload["r2"] is False
        assert payload["nsfw"] is False
        assert payload["params"]["denoising_strength"] == 0.5
        assert payload["params"]["width"] % 64 == 0
        assert payload["params"]["height"] % 64 == 0
        assert base64.b64decode(payload["source_image"]).startswith(b"RIFF")
        assert "Preserve the bottle cap and label" in payload["prompt"]

    for result in results:
        with Image.open(Path(result["path"])) as image:
            assert image.format == "PNG"
            assert image.size == (80, 120)


@pytest.mark.asyncio
async def test_ai_horde_requires_registered_api_key(monkeypatch, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (32, 32), "red").save(source)
    monkeypatch.setattr(settings, "ai_horde_api_key", "")

    with pytest.raises(RuntimeError, match="AI_HORDE_API_KEY"):
        await ai_horde_provider.AIHordeImageGenerator().generate_variants(source, {"subject": "test"})


class RateLimitedHordeClient(FakeHordeClient):
    def __init__(self, captured, output_b64):
        super().__init__(captured, output_b64)
        self.rate_limited_once = False

    async def post(self, url, *, headers=None, json=None):
        if not self.rate_limited_once:
            self.rate_limited_once = True
            self.captured.append({"method": "POST", "url": url, "headers": headers, "json": json, "rate_limited": True})
            return FakeResponse(
                {"rc": "TooManyPrompts", "message": "User has requested too many generations concurrently."},
                status_code=429,
                headers={"Retry-After": "0"},
            )
        return await super().post(url, headers=headers, json=json)


@pytest.mark.asyncio
async def test_ai_horde_retries_429_and_preserves_structured_error_details(monkeypatch, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (240, 360), "#336699").save(source)
    captured = []
    output_b64 = base64.b64encode(_webp_bytes()).decode("ascii")
    client_instance = RateLimitedHordeClient(captured, output_b64)

    monkeypatch.setattr(
        ai_horde_provider.httpx,
        "AsyncClient",
        lambda **kwargs: client_instance,
    )
    async def no_wait(_seconds):
        return None
    monkeypatch.setattr(ai_horde_provider.asyncio, "sleep", no_wait)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "ai_horde_api_key", "test-horde-key")
    monkeypatch.setattr(settings, "ai_horde_client_agent", "CatalogAI:1.0:qa@example.test")
    monkeypatch.setattr(settings, "ai_horde_poll_interval_seconds", 0.001)
    monkeypatch.setattr(settings, "ai_horde_request_timeout_seconds", 10)
    monkeypatch.setattr(settings, "ai_horde_image_model", "Juggernaut XL")
    monkeypatch.setattr(settings, "ai_horde_image_max_dimension", 512)
    monkeypatch.setattr(settings, "ai_horde_denoising_strength", 0.5)
    monkeypatch.setattr(settings, "ai_horde_submission_retries", 2)
    monkeypatch.setattr(settings, "ai_horde_submission_retry_seconds", 1.0)
    monkeypatch.setattr(settings, "ai_horde_submission_interval_seconds", 0.0)

    results = await ai_horde_provider.AIHordeImageGenerator().generate_variants(
        source, {"subject": "blue ceramic bottle"}
    )

    assert len(results) == 3
    assert len([item for item in captured if item.get("rate_limited")]) == 1
    assert len([item for item in captured if item["method"] == "POST" and not item.get("rate_limited")]) == 3


@pytest.mark.asyncio
async def test_ai_horde_429_error_includes_provider_return_code(monkeypatch, tmp_path):
    from app.ai.providers.ai_horde import AIHordeHTTPError

    source = tmp_path / "source.png"
    Image.new("RGB", (32, 32), "red").save(source)
    captured = []

    class AlwaysRateLimitedClient(FakeHordeClient):
        async def post(self, url, *, headers=None, json=None):
            return FakeResponse(
                {"rc": "TooManyPrompts", "message": "Too many active image generations."},
                status_code=429,
            )

    monkeypatch.setattr(
        ai_horde_provider.httpx,
        "AsyncClient",
        lambda **kwargs: AlwaysRateLimitedClient(captured, ""),
    )
    async def no_wait(_seconds):
        return None
    monkeypatch.setattr(ai_horde_provider.asyncio, "sleep", no_wait)
    monkeypatch.setattr(settings, "ai_horde_api_key", "test-horde-key")
    monkeypatch.setattr(settings, "ai_horde_client_agent", "CatalogAI:1.0:qa@example.test")
    monkeypatch.setattr(settings, "ai_horde_submission_retries", 0)
    monkeypatch.setattr(settings, "ai_horde_submission_interval_seconds", 0.0)
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")

    with pytest.raises(AIHordeHTTPError, match=r"HTTP 429 \[TooManyPrompts\].*too many generations in progress"):
        await ai_horde_provider.AIHordeImageGenerator().generate_variants(
            source, {"subject": "test"}
        )
