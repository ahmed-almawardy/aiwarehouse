from __future__ import annotations

import base64
import io
from pathlib import Path

import httpx
import pytest
from PIL import Image

from app.ai.providers import cloudflare as cloudflare_provider
from app.core.config import settings


class FakeImageResponse:
    status_code = 200
    headers = {"content-type": "image/png"}
    content = b"fake-png-image-bytes"
    text = ""

    def json(self):
        raise ValueError("not JSON")


class FakeCloudflareTimeoutResponse:
    status_code = 408
    headers = {"content-type": "application/json"}
    content = b'{"success":false,"errors":[{"code":3007,"message":"Request timeout"}]}'
    text = content.decode("utf-8")

    def json(self):
        return {
            "success": False,
            "errors": [{"code": 3007, "message": "Request timeout"}],
        }


class FakeAsyncClient:
    def __init__(self, captured: list[dict], responses=None, **kwargs):
        self.captured = captured
        self.responses = list(responses or [])
        self.kwargs = kwargs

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
        if self.responses:
            return self.responses.pop(0)
        return FakeImageResponse()


def _configure_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "cloudflare_account_id", "test-account-id")
    monkeypatch.setattr(settings, "cloudflare_api_token", "test-workers-ai-token")
    monkeypatch.setattr(settings, "cloudflare_workers_ai_base_url", "")
    monkeypatch.setattr(
        settings,
        "image_generation_model",
        "@cf/black-forest-labs/flux-2-klein-4b",
    )


@pytest.mark.asyncio
async def test_cloudflare_flux_generates_three_reference_based_variants(monkeypatch, tmp_path):
    source = tmp_path / "source-product.jpg"
    Image.new("RGB", (900, 700), "red").save(source)

    captured: list[dict] = []
    monkeypatch.setattr(
        cloudflare_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient(captured, **kwargs),
    )
    _configure_provider(monkeypatch, tmp_path)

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
        assert request["data"]["width"] == "768"
        assert request["data"]["height"] == "768"
        assert "input_image_0" in request["files"]
        assert request["files"]["input_image_0"][2] == "image/jpeg"
        reference_image = Image.open(io.BytesIO(request["files"]["input_image_0"][1]))
        assert max(reference_image.size) <= 448

    for item in results:
        output = Path(item["path"])
        assert output.is_file()
        assert output.read_bytes() == b"fake-png-image-bytes"


@pytest.mark.asyncio
async def test_cloudflare_flux_retries_408_at_lower_resolution(monkeypatch, tmp_path):
    source = tmp_path / "source-product.jpg"
    Image.new("RGB", (900, 700), "blue").save(source)

    captured: list[dict] = []
    responses = [FakeCloudflareTimeoutResponse(), FakeImageResponse()]
    monkeypatch.setattr(
        cloudflare_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient(captured, responses=responses, **kwargs),
    )
    _configure_provider(monkeypatch, tmp_path)

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(cloudflare_provider.asyncio, "sleep", no_sleep)

    generator = cloudflare_provider.CloudflareFluxImageGenerator()
    results = await generator.generate_variants(
        source,
        {"subject": "blue ceramic mug", "preservation_constraints": []},
    )

    assert len(results) == 3
    assert len(captured) == 4
    assert captured[0]["data"]["width"] == "768"
    assert captured[0]["data"]["height"] == "768"
    assert captured[1]["data"]["width"] == "512"
    assert captured[1]["data"]["height"] == "512"


@pytest.mark.asyncio
async def test_cloudflare_flux_reports_cloudflare_timeout_code_after_fallback(monkeypatch, tmp_path):
    source = tmp_path / "source-product.jpg"
    Image.new("RGB", (300, 300), "green").save(source)

    captured: list[dict] = []
    monkeypatch.setattr(
        cloudflare_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient(
            captured,
            responses=[FakeCloudflareTimeoutResponse(), FakeCloudflareTimeoutResponse()],
            **kwargs,
        ),
    )
    _configure_provider(monkeypatch, tmp_path)

    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(cloudflare_provider.asyncio, "sleep", no_sleep)

    generator = cloudflare_provider.CloudflareFluxImageGenerator()
    with pytest.raises(RuntimeError, match=r"HTTP 408; code=3007: Request timeout"):
        await generator.generate_variants(
            source,
            {"subject": "green ceramic mug", "preservation_constraints": []},
        )

    assert len(captured) == 2
    assert [item["data"]["width"] for item in captured] == ["768", "512"]
