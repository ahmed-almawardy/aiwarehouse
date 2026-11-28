from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from app.ai.providers import modelscope as modelscope_provider
from app.core.config import settings


def _image_bytes(fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (96, 64), "#d5a34a").save(buffer, format=fmt)
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, *, payload=None, content=b"", headers=None, status_code=200):
        self._payload = payload or {}
        self.content = content
        self.headers = headers or {"content-type": "application/json"}
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx
            request = httpx.Request("GET", "https://models.example/test")
            response = httpx.Response(self.status_code, request=request)
            raise httpx.HTTPStatusError("request failed", request=request, response=response)


class FakeModelScopeClient:
    def __init__(self, captured, image_bytes):
        self.captured = captured
        self.image_bytes = image_bytes
        self.task_count = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, headers=None, json=None):
        self.task_count += 1
        self.captured.append({"method": "POST", "url": url, "headers": headers, "json": json})
        return FakeResponse(payload={"task_id": f"task-{self.task_count}"})

    async def get(self, url, *, headers=None):
        self.captured.append({"method": "GET", "url": url, "headers": headers})
        if "/v1/tasks/" in url:
            task_id = url.rsplit("/", 1)[-1]
            return FakeResponse(payload={
                "task_status": "SUCCEED",
                "output_images": [f"https://images.example/{task_id}.png"],
            })
        return FakeResponse(
            content=self.image_bytes,
            headers={"content-type": "image/png"},
        )


@pytest.mark.asyncio
async def test_modelscope_submits_and_polls_all_three_source_image_edits(monkeypatch, tmp_path):
    source = tmp_path / "source.jpg"
    Image.new("RGB", (128, 192), "#305070").save(source)
    image_bytes = _image_bytes()
    captured = []

    monkeypatch.setattr(
        modelscope_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeModelScopeClient(captured, image_bytes),
    )
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "modelscope_api_token", "test-modelscope-token")
    monkeypatch.setattr(settings, "modelscope_api_base_url", "https://api-inference.modelscope.ai")
    monkeypatch.setattr(settings, "modelscope_poll_interval_seconds", 0.001)
    monkeypatch.setattr(settings, "modelscope_task_timeout_seconds", 10)
    monkeypatch.setattr(settings, "image_generation_model", "Qwen/Qwen-Image-Edit-2511")

    results = await modelscope_provider.ModelScopeImageGenerator().generate_variants(
        source,
        {
            "subject": "blue ceramic mug",
            "description_en": "A blue ceramic mug with a curved handle.",
            "preservation_constraints": ["Keep the exact handle, logo and proportions."],
        },
    )

    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    submits = [item for item in captured if item["method"] == "POST"]
    task_polls = [item for item in captured if "/v1/tasks/" in item["url"]]
    downloads = [item for item in captured if item["url"].startswith("https://images.example/")]
    assert len(submits) == len(task_polls) == len(downloads) == 3
    for request in submits:
        assert request["url"].endswith("/v1/images/generations")
        assert request["headers"]["Authorization"] == "Bearer test-modelscope-token"
        assert request["headers"]["X-ModelScope-Async-Mode"] == "true"
        payload = request["json"]
        assert payload["model"] == "Qwen/Qwen-Image-Edit-2511"
        assert len(payload["image_url"]) == 1
        assert payload["image_url"][0].startswith("data:image/jpeg;base64,")
        assert "Keep the exact handle, logo and proportions" in payload["prompt"]

    for result in results:
        output = Path(result["path"])
        assert output.is_file()
        with Image.open(output) as image:
            assert image.format == "PNG"
            assert image.size == (96, 64)


@pytest.mark.asyncio
async def test_modelscope_requires_token_before_sending_requests(monkeypatch, tmp_path):
    source = tmp_path / "source.png"
    Image.new("RGB", (32, 32), "red").save(source)
    monkeypatch.setattr(settings, "modelscope_api_token", "")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")

    with pytest.raises(RuntimeError, match="MODELSCOPE_API_TOKEN"):
        await modelscope_provider.ModelScopeImageGenerator().generate_variants(source, {"subject": "test"})
