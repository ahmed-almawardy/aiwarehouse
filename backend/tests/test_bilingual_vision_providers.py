import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai.providers import cloudflare as cloudflare_provider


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


@pytest.mark.asyncio
async def test_openai_vision_provider_requests_and_returns_bilingual_description(monkeypatch):
    pytest.importorskip("openai")
    from app.ai.providers import openai as openai_provider

    captured = {}

    class FakeResponses:
        async def create(self, **kwargs):
            captured["request"] = kwargs
            return SimpleNamespace(output_text=json.dumps(PAYLOAD, ensure_ascii=False))

    monkeypatch.setattr(openai_provider, "_vision_client", lambda: SimpleNamespace(responses=FakeResponses()))
    monkeypatch.setattr(openai_provider, "_data_url", lambda _path: "data:image/jpeg;base64,ZmFrZQ==")

    result = await openai_provider.OpenAIVisionProvider().describe(Path("unused.jpg"))
    prompt = captured["request"]["input"][0]["content"][0]["text"]

    assert "description_ar" in prompt and "description_en" in prompt
    assert result["description"].startswith("الوصف بالعربية:")
    assert result["description_ar"] == PAYLOAD["description_ar"]
    assert result["description_en"] == PAYLOAD["description_en"]


@pytest.mark.asyncio
async def test_cloudflare_vision_provider_uses_two_stage_vision_then_json_mode(monkeypatch):
    captured = []
    observations = "A black upholstered office chair with a metal base and adjustable backrest."

    class FakeResponse:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            captured.append({"timeout": kwargs.get("timeout")})

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *, headers, json):
            captured.append({"url": url, "headers": headers, "body": json})
            if "llama-3.2-11b-vision-instruct" in url:
                return FakeResponse({"success": True, "result": {"response": observations}})
            return FakeResponse({"success": True, "result": {"response": PAYLOAD}})

    monkeypatch.setattr(cloudflare_provider.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(
        cloudflare_provider.CloudflareVisionProvider,
        "_jpeg_bytes",
        staticmethod(lambda _path: b"fake-image"),
    )
    provider = cloudflare_provider.CloudflareVisionProvider.__new__(cloudflare_provider.CloudflareVisionProvider)
    provider.vision_url = "https://example.invalid/ai/run/@cf/meta/llama-3.2-11b-vision-instruct"
    provider.structured_url = "https://example.invalid/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    provider.url = provider.vision_url
    provider.headers = {"Authorization": "Bearer test-token"}

    result = await provider.describe(Path("unused.jpg"))

    vision_request = next(item["body"] for item in captured if item.get("url", "").endswith("llama-3.2-11b-vision-instruct"))
    structure_request = next(item["body"] for item in captured if item.get("url", "").endswith("llama-3.3-70b-instruct-fp8-fast"))
    assert vision_request["image"].startswith("data:image/jpeg;base64,")
    assert "response_format" not in vision_request
    assert observations in structure_request["messages"][1]["content"]
    assert structure_request["response_format"]["type"] == "json_schema"
    assert structure_request["response_format"]["json_schema"] == provider.DESCRIPTION_SCHEMA
    assert "image" not in structure_request
    assert result["description"].startswith("الوصف بالعربية:")
    assert result["description_ar"] == PAYLOAD["description_ar"]
    assert result["description_en"] == PAYLOAD["description_en"]


@pytest.mark.asyncio
async def test_cloudflare_vision_plain_text_is_expected_stage_one_input(monkeypatch):
    """Vision prose must be passed to the JSON text model, not parsed as JSON itself."""
    seen = {}
    observations = "A white Samsung television with a black screen."

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *, headers, json):
            if url.endswith("vision-model"):
                return FakeResponse({"success": True, "result": {"response": observations}})
            seen["structuring_body"] = json
            return FakeResponse({"success": True, "result": {"response": PAYLOAD}})

    monkeypatch.setattr(cloudflare_provider.httpx, "AsyncClient", FakeAsyncClient)
    provider = cloudflare_provider.CloudflareVisionProvider.__new__(cloudflare_provider.CloudflareVisionProvider)
    provider.vision_url = "https://example.invalid/vision-model"
    provider.structured_url = "https://example.invalid/structured-model"
    provider.headers = {"Authorization": "Bearer test-token"}

    text = await provider._vision_observations("Describe this image", b"image")
    structured = await provider._structure_observations(
        text, provider.DESCRIPTION_SCHEMA, task_instruction="Make bilingual JSON"
    )

    assert text == observations
    assert observations in seen["structuring_body"]["messages"][1]["content"]
    assert structured == PAYLOAD


@pytest.mark.asyncio
async def test_cloudflare_structuring_model_plain_text_is_rejected(monkeypatch):
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"success": True, "result": {"response": "This appears to be a television."}}

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(cloudflare_provider.httpx, "AsyncClient", FakeAsyncClient)
    provider = cloudflare_provider.CloudflareVisionProvider.__new__(cloudflare_provider.CloudflareVisionProvider)
    provider.structured_url = "https://example.invalid/structured-model"
    provider.headers = {"Authorization": "Bearer test-token"}

    with pytest.raises(ValueError, match="non-JSON text"):
        await provider._structure_observations(
            "Television observations", provider.DESCRIPTION_SCHEMA,
            task_instruction="Return the product description",
        )


def test_cloudflare_description_validation_rejects_placeholder_arabic():
    payload = dict(PAYLOAD)
    payload.update({
        "primary_color_name": "White",
        "primary_color_hex": "#FFFFFF",
        "primary_color_confidence": 0.99,
    })
    payload["description_ar"] = "?????"
    with pytest.raises(ValueError, match="Arabic"):
        cloudflare_provider.CloudflareVisionProvider._validate_description(payload)


def test_cloudflare_description_validation_rejects_invalid_color_hex():
    payload = dict(PAYLOAD)
    payload.update({
        "primary_color_name": "White",
        "primary_color_hex": "#fff",
        "primary_color_confidence": 0.99,
    })
    with pytest.raises(ValueError, match="six-digit"):
        cloudflare_provider.CloudflareVisionProvider._validate_description(payload)


def test_cloudflare_unknown_color_must_not_have_invented_hex():
    payload = dict(PAYLOAD)
    payload.update({
        "primary_color_name": "Unknown",
        "primary_color_hex": "#000000",
        "primary_color_confidence": 0.2,
    })
    with pytest.raises(ValueError, match="Unknown product color"):
        cloudflare_provider.CloudflareVisionProvider._validate_description(payload)


@pytest.mark.asyncio
async def test_cloudflare_verify_uses_two_stage_comparison_and_json_mode(monkeypatch, tmp_path):
    captured = []
    reference = tmp_path / "reference.jpg"
    candidate = tmp_path / "candidate.jpg"
    reference.write_bytes(b"reference")
    candidate.write_bytes(b"candidate")

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *, headers, json):
            captured.append((url, json))
            if url.endswith("vision-model"):
                return FakeResponse({"success": True, "result": {"response": "Reference and candidate show the same distinctive TV stand and frame."}})
            return FakeResponse({
                "success": True,
                "result": {
                    "response": {
                        "relation": "same_product",
                        "candidate_product_id": "product-1",
                        "confidence": 0.94,
                        "explanation": "Distinctive product features match.",
                    }
                },
            })

    monkeypatch.setattr(cloudflare_provider.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(
        cloudflare_provider.CloudflareVisionProvider,
        "_contact_sheet",
        staticmethod(lambda _reference, _candidates: b"contact-sheet"),
    )
    provider = cloudflare_provider.CloudflareVisionProvider.__new__(cloudflare_provider.CloudflareVisionProvider)
    provider.vision_url = "https://example.invalid/vision-model"
    provider.structured_url = "https://example.invalid/structured-model"
    provider.headers = {"Authorization": "Bearer test-token"}

    result = await provider.verify(reference, [{"product_id": "product-1", "image_path": str(candidate)}])

    assert len(captured) == 2
    assert "response_format" not in captured[0][1]
    assert captured[1][1]["response_format"]["type"] == "json_schema"
    assert captured[1][1]["response_format"]["json_schema"] == provider.VERIFY_SCHEMA
    assert result["relation"] == "same_product"
    assert result["candidate_product_id"] == "product-1"
    assert result["confidence"] == 0.94


def test_cloudflare_verification_rejects_boolean_confidence():
    with pytest.raises(ValueError, match="JSON number"):
        cloudflare_provider.CloudflareVisionProvider._validate_verification({
            "relation": "uncertain",
            "candidate_product_id": None,
            "confidence": True,
            "explanation": "Not sure.",
        })
