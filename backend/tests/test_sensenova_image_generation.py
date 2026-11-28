from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from app.ai.providers import sensenova as provider
from app.core.config import settings


def _png_bytes(color: str = "#3b82f6", size: tuple[int, int] = (320, 320)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, payload: dict, *, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.is_error = status_code >= 400
        self.text = str(payload)

    def json(self):
        return self._payload


class FakeSenseNovaClient:
    def __init__(self, captured: list[dict], image_bytes: bytes):
        self.captured = captured
        self.image_b64 = base64.b64encode(image_bytes).decode("ascii")

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, json=None):
        self.captured.append({"url": url, "headers": headers, "json": json})
        return FakeResponse({"data": [{"b64_json": self.image_b64}]})


@pytest.mark.asyncio
async def test_sensenova_edits_source_for_all_three_variants(monkeypatch, tmp_path):
    source = tmp_path / "source.jpg"
    Image.new("RGB", (180, 120), "#d8c08a").save(source)
    image_bytes = _png_bytes()
    captured: list[dict] = []

    monkeypatch.setattr(
        provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeSenseNovaClient(captured, image_bytes),
    )
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "sensenova_api_key", "test-sensenova-key")
    monkeypatch.setattr(settings, "sensenova_base_url", "https://token.sensenova.cn/v1")
    monkeypatch.setattr(settings, "sensenova_image_model", "sensenova-u1.5-lite")
    monkeypatch.setattr(settings, "sensenova_response_format", "b64_json")
    monkeypatch.setattr(settings, "sensenova_watermark", False)
    monkeypatch.setattr(settings, "sensenova_prompt_extend", False)
    monkeypatch.setattr(settings, "sensenova_timeout_seconds", 240)
    monkeypatch.setattr(settings, "sensenova_max_input_dimension", 2048)
    monkeypatch.setattr(settings, "sensenova_max_concurrency", 1)

    results = await provider.SenseNovaImageGenerator().generate_variants(
        source,
        {
            "subject": "blue ceramic mug",
            "description_en": "A blue ceramic mug with a curved handle.",
            "colors": ["blue"],
            "materials": ["ceramic"],
            "preservation_constraints": ["Keep the exact handle, logo and proportions."],
        },
    )

    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    assert len(captured) == 3
    for request in captured:
        assert request["url"] == "https://token.sensenova.cn/v1/images/edits"
        assert request["headers"]["Authorization"] == "Bearer test-sensenova-key"
        body = request["json"]
        assert body["model"] == "sensenova-u1.5-lite"
        assert body["n"] == 1
        assert body["size"] == "auto"
        assert body["watermark"] is False
        assert body["prompt_extend"] is False
        assert body["response_format"] == "b64_json"
        assert body["images"][0]["image_url"].startswith("data:image/jpeg;base64,")
        assert "Keep the exact handle, logo and proportions" in body["prompt"]

    for result in results:
        output = Path(result["path"])
        assert output.is_file()
        with Image.open(output) as image:
            assert image.format == "PNG"
            assert image.size == (320, 320)


@pytest.mark.asyncio
async def test_sensenova_requires_api_key(monkeypatch, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (64, 64), "white").save(source)
    monkeypatch.setattr(settings, "sensenova_api_key", "")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")

    with pytest.raises(RuntimeError, match="SENSENOVA_API_KEY"):
        await provider.SenseNovaImageGenerator().generate_variants(source, {"subject": "test"})


@pytest.mark.asyncio
async def test_sensenova_cleans_partial_outputs_on_provider_failure(monkeypatch, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (64, 64), "white").save(source)
    image_bytes = _png_bytes()
    calls = 0

    class FailingClient(FakeSenseNovaClient):
        async def post(self, url, *, headers=None, json=None):
            nonlocal calls
            calls += 1
            if calls == 2:
                return FakeResponse({"error": "temporary failure"}, status_code=503)
            return await super().post(url, headers=headers, json=json)

    monkeypatch.setattr(
        provider.httpx,
        "AsyncClient",
        lambda **kwargs: FailingClient([], image_bytes),
    )
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "sensenova_api_key", "test-key")
    monkeypatch.setattr(settings, "sensenova_base_url", "https://token.sensenova.cn/v1")
    monkeypatch.setattr(settings, "sensenova_image_model", "sensenova-u1.5-lite")
    monkeypatch.setattr(settings, "sensenova_response_format", "b64_json")
    monkeypatch.setattr(settings, "sensenova_watermark", False)
    monkeypatch.setattr(settings, "sensenova_prompt_extend", False)
    monkeypatch.setattr(settings, "sensenova_timeout_seconds", 240)
    monkeypatch.setattr(settings, "sensenova_max_input_dimension", 2048)
    monkeypatch.setattr(settings, "sensenova_max_concurrency", 1)

    with pytest.raises(RuntimeError, match="HTTP 503"):
        await provider.SenseNovaImageGenerator().generate_variants(source, {"subject": "test"})

    generated_dir = tmp_path / "data" / "media" / "generated"
    assert not list(generated_dir.glob("*.png"))
