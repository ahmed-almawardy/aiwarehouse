from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app.ai.providers import cloudflare as cloudflare_provider
from app.core.config import settings


class FakeImageResponse:
    status_code = 200
    headers = {"content-type": "image/png"}
    content = b"fake-png-image-bytes"

    def raise_for_status(self) -> None:
        return None


class FakeAsyncClient:
    def __init__(self, captured: list[dict], **kwargs):
        self.captured = captured

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, data=None, files=None):
        self.captured.append({
            "url": url,
            "headers": headers or {},
            "data": data or {},
            "files": files or {},
        })
        return FakeImageResponse()


@pytest.mark.asyncio
async def test_cloudflare_flux_generates_three_reference_based_variants(monkeypatch, tmp_path):
    source = tmp_path / "source-product.jpg"
    Image.new("RGB", (300, 300), "red").save(source)

    captured: list[dict] = []
    monkeypatch.setattr(
        cloudflare_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient(captured, **kwargs),
    )
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "cloudflare_account_id", "test-account-id")
    monkeypatch.setattr(settings, "cloudflare_api_token", "test-workers-ai-token")
    monkeypatch.setattr(settings, "cloudflare_workers_ai_base_url", "")
    monkeypatch.setattr(
        settings,
        "image_generation_model",
        "@cf/black-forest-labs/flux-2-klein-4b",
    )

    generator = cloudflare_provider.CloudflareFluxImageGenerator()
    results = await generator.generate_variants(
        source,
        {
            "subject": "red ceramic mug",
            "preservation_constraints": ["Preserve the mug handle and shape."],
            "colors": ["red"],
            "materials": ["ceramic"],
        },
    )

    assert len(results) == 3
    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    assert len(captured) == 3

    for request in captured:
        assert request["url"].endswith(
            "/ai/run/@cf/black-forest-labs/flux-2-klein-4b"
        )
        assert request["headers"]["Authorization"] == "Bearer test-workers-ai-token"
        assert request["data"]["width"] == "1024"
        assert request["data"]["height"] == "1024"
        assert "input_image_0" in request["files"]
        assert request["files"]["input_image_0"][2] == "image/jpeg"

    for item in results:
        output = Path(item["path"])
        assert output.is_file()
        assert output.read_bytes() == b"fake-png-image-bytes"

