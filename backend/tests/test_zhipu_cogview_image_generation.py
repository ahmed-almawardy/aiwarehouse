from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.ai.providers import zhipu_cogview as provider
from app.core.config import settings


def _png_bytes(color: str = "#b8c7d9", size: tuple[int, int] = (128, 128)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, *, payload=None, content=b"", headers=None, status_code=200):
        self._payload = payload or {}
        self.content = content
        self.headers = headers or {"content-type": "application/json"}
        self.status_code = status_code
        self.is_error = status_code >= 400
        self.text = str(self._payload)

    def json(self):
        return self._payload


class FakeCogViewClient:
    def __init__(self, captured: list[dict], background_bytes: bytes):
        self.captured = captured
        self.background_bytes = background_bytes

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, json=None):
        self.captured.append({"method": "POST", "url": url, "headers": headers, "json": json})
        return FakeResponse(payload={"data": [{"url": "https://cdn.example.test/background.png"}]})

    async def get(self, url, *, follow_redirects=False):
        self.captured.append({"method": "GET", "url": url})
        return FakeResponse(
            content=self.background_bytes,
            headers={"content-type": "image/png"},
        )


def _plain_background_source(path: Path) -> None:
    image = Image.new("RGB", (512, 512), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((150, 90, 360, 420), radius=24, fill="#e53935", outline="#222222", width=7)
    image.save(path)


@pytest.mark.asyncio
async def test_cogview_generates_backgrounds_and_composites_original_product(monkeypatch, tmp_path):
    source = tmp_path / "source.jpg"
    _plain_background_source(source)
    background = _png_bytes("#b8c7d9", (256, 256))
    captured: list[dict] = []

    monkeypatch.setattr(
        provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeCogViewClient(captured, background),
    )
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "zhipu_api_key", "test-zhipu-key")
    monkeypatch.setattr(settings, "zhipu_base_url", "https://open.bigmodel.cn/api/paas/v4")
    monkeypatch.setattr(settings, "zhipu_cogview_model", "cogview-3-flash")
    monkeypatch.setattr(settings, "zhipu_cogview_size", "1024x1024")
    monkeypatch.setattr(settings, "zhipu_timeout_seconds", 240)
    monkeypatch.setattr(settings, "zhipu_max_concurrency", 1)
    monkeypatch.setattr(settings, "zhipu_background_color_tolerance", 38)

    results = await provider.ZhipuCogViewBackgroundGenerator().generate_variants(
        source, {"subject": "red appliance", "category": "small kitchen appliance"}
    )

    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    posts = [item for item in captured if item["method"] == "POST"]
    downloads = [item for item in captured if item["method"] == "GET"]
    assert len(posts) == len(downloads) == 3
    for item in posts:
        assert item["url"] == "https://open.bigmodel.cn/api/paas/v4/images/generations"
        assert item["headers"]["Authorization"] == "Bearer test-zhipu-key"
        assert item["json"]["model"] == "cogview-3-flash"
        assert item["json"]["n"] == 1
        assert item["json"]["size"] == "1024x1024"
        assert "no product" in item["json"]["prompt"].lower()
        assert "no logos" in item["json"]["prompt"].lower()

    for result in results:
        output = Path(result["path"])
        assert output.is_file()
        with Image.open(output) as image:
            assert image.size == (1024, 1024)
            # The center-lower foreground is the original red product, not a CogView redraw.
            pixel = image.convert("RGB").getpixel((512, 760))
            assert pixel[0] > 150 and pixel[0] > pixel[1] * 1.5


@pytest.mark.asyncio
async def test_cogview_refuses_non_uniform_backgrounds(monkeypatch, tmp_path):
    source = tmp_path / "complex-background.png"
    image = Image.new("RGB", (128, 128), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 127, 127), outline="#000000", width=8)
    draw.rectangle((25, 25, 100, 110), fill="#38a169")
    image.save(source)
    monkeypatch.setattr(settings, "zhipu_api_key", "test-key")
    monkeypatch.setattr(settings, "zhipu_background_color_tolerance", 38)

    with pytest.raises(RuntimeError, match="not uniformly coloured|border|mask is not trustworthy"):
        provider.ZhipuCogViewBackgroundGenerator()._transparent_cutout(source, 38)


@pytest.mark.asyncio
async def test_cogview_rejects_private_or_non_https_output_urls():
    assert provider.ZhipuCogViewBackgroundGenerator._is_public_https_url(
        "https://cdn.example.test/image.png"
    )
    assert not provider.ZhipuCogViewBackgroundGenerator._is_public_https_url(
        "http://cdn.example.test/image.png"
    )
    assert not provider.ZhipuCogViewBackgroundGenerator._is_public_https_url(
        "https://127.0.0.1/image.png"
    )
    assert not provider.ZhipuCogViewBackgroundGenerator._is_public_https_url(
        "https://metadata.google.internal/image.png"
    )
