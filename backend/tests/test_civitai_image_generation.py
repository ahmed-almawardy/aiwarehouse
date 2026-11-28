from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from app.ai.providers import civitai as civitai_provider
from app.core.config import settings
from app.services.civitai_source_media import (
    CivitaiSourceUrlError,
    create_civitai_source_url,
    resolve_civitai_source_token,
)


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (184, 92, 34)).save(buffer, format="PNG")
    return buffer.getvalue()


def _write_source(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 30), (122, 54, 22)).save(path, format="JPEG")
    return path


class FakeResponse:
    def __init__(self, payload: Any = None, *, content: bytes = b"", status_code: int = 200, headers=None):
        self._payload = payload
        self.content = content
        self.status_code = status_code
        self.headers = headers or {"content-type": "application/json"}
        self.text = json.dumps(payload) if payload is not None else ""

    def json(self):
        return self._payload


class FakeAsyncClient:
    def __init__(self, handler, captured):
        self.handler = handler
        self.captured = captured

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, *, params=None, headers=None, json=None):
        entry = {"method": "POST", "url": url, "params": params or {}, "headers": headers or {}, "json": json or {}}
        self.captured.append(entry)
        return self.handler(entry)

    async def get(self, url, *, headers=None):
        entry = {"method": "GET", "url": url, "headers": headers or {}}
        self.captured.append(entry)
        return self.handler(entry)


def _install_fake_client(monkeypatch, handler, captured):
    monkeypatch.setattr(
        civitai_provider.httpx,
        "AsyncClient",
        lambda **kwargs: FakeAsyncClient(handler, captured),
    )


def _setup_civitai(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "civitai_api_token", "test-civitai-token")
    monkeypatch.setattr(settings, "civitai_orchestrator_base_url", "https://orchestration.civitai.com")
    monkeypatch.setattr(settings, "civitai_source_image_base_url", "https://catalog.example.test")
    monkeypatch.setattr(settings, "civitai_source_url_ttl_seconds", 900)
    monkeypatch.setattr(settings, "civitai_poll_interval_seconds", 0.001)
    monkeypatch.setattr(settings, "civitai_preview_retry_attempts", 3)
    monkeypatch.setattr(settings, "civitai_preview_retry_base_seconds", 1.0)
    monkeypatch.setattr(settings, "civitai_preview_retry_max_seconds", 8.0)
    monkeypatch.setattr(settings, "civitai_task_timeout_seconds", 10)
    monkeypatch.setattr(settings, "civitai_max_blue_buzz_per_image", 50.0)
    monkeypatch.setattr(settings, "admin_session_secret", "s" * 48)
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")


def _workflow_handler(entry, *, quote_cost=8):
    if entry["method"] == "POST":
        assert entry["headers"].get("Authorization") == "Bearer test-civitai-token"
        assert entry["json"].get("currencies") == ["blue"]
        assert entry["json"].get("allowMatureContent") is False
        assert entry["json"].get("upgradeMode") == "manual"
        assert "tips" not in entry["json"]
        if entry["params"].get("whatif") == "true":
            return FakeResponse({
                "transactions": {
                    "list": [{"type": "debit", "amount": quote_cost, "accountType": "blue"}],
                    "insufficientBuzz": False,
                },
                "status": "unassigned",
                "currencies": ["blue"],
            })
        step = entry["json"]["steps"][0]
        name = step["name"]
        workflow_steps = []
        for workflow_step in entry["json"]["steps"]:
            workflow_steps.append({
                "name": workflow_step["name"],
                "status": "succeeded",
                "output": {"images": [{"url": f"https://results.example.test/{workflow_step['name']}.png"}]},
            })
        return FakeResponse({
            "id": "wf-product-image-set",
            "status": "succeeded",
            "steps": workflow_steps,
        })
    return FakeResponse(content=_png_bytes(), headers={"content-type": "image/png"})


@pytest.mark.parametrize(
    ("provider_class", "expected_operation", "source_field"),
    [
        (civitai_provider.CivitaiJuggernautXLImageGenerator, "createVariant", "image"),
        (civitai_provider.CivitaiQwenImageEditGenerator, "editImage", "images"),
    ],
)
def test_provider_workflow_is_pinned_to_free_blue_and_expected_model(
    monkeypatch, tmp_path, provider_class, expected_operation, source_field
):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "products" / "source.jpg")
    generator = provider_class()
    source_value = generator._source_image(source)
    body = generator._workflow_body(
        source_image=source_value,
        variant="studio",
        prompt="Premium studio photograph of the exact product.",
    )

    assert body["currencies"] == ["blue"]
    assert body["allowMatureContent"] is False
    assert body["upgradeMode"] == "manual"
    assert "tips" not in body
    assert len(body["steps"]) == 1
    step = body["steps"][0]
    image_input = step["input"]
    assert image_input["operation"] == expected_operation
    assert image_input[source_field]
    if expected_operation == "createVariant":
        assert image_input["model"] == "urn:air:sdxl:checkpoint:civitai:101055@128078"
        assert image_input["image"].startswith("https://catalog.example.test/api/internal/civitai-source/")
        assert image_input["strength"] == pytest.approx(0.55)
    else:
        assert image_input["version"] == "2511"
        assert image_input["model"] == "20b"
        assert image_input["images"][0].startswith("data:image/jpeg;base64,")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_class", "expected_operation", "quote_cost"),
    [
        (civitai_provider.CivitaiJuggernautXLImageGenerator, "createVariant", 24),
        (civitai_provider.CivitaiQwenImageEditGenerator, "editImage", 120),
    ],
)
async def test_each_provider_generates_three_variants_using_only_earned_blue(
    monkeypatch, tmp_path, provider_class, expected_operation, quote_cost
):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []
    handler = lambda entry: _workflow_handler(entry, quote_cost=quote_cost)
    _install_fake_client(monkeypatch, handler, captured)

    generator = provider_class()
    results = await generator.generate_variants(
        source,
        {"subject": "Biscuit pack", "description_en": "Chocolate biscuits", "colors": ["brown"]},
    )

    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    assert len(results) == 3
    assert all(Path(item["path"]).is_file() for item in results)
    preview_calls = [item for item in captured if item["method"] == "POST" and item["params"].get("whatif") == "true"]
    submit_calls = [item for item in captured if item["method"] == "POST" and item["params"].get("whatif") == "false"]
    assert len(preview_calls) == 1
    assert len(submit_calls) == 1
    assert all(item["json"]["currencies"] == ["blue"] for item in preview_calls + submit_calls)
    assert all(item["json"]["allowMatureContent"] is False for item in preview_calls + submit_calls)
    assert [step["input"]["operation"] for step in submit_calls[0]["json"]["steps"]] == [
        expected_operation, expected_operation, expected_operation
    ]
    assert {step["name"] for step in submit_calls[0]["json"]["steps"]} == {
        "studio", "lifestyle", "editorial"
    }
    # The entire set is quoted once before its single generation submission.
    assert [item["params"].get("whatif") for item in captured if item["method"] == "POST"] == ["true", "false"]


@pytest.mark.asyncio
async def test_refuses_ambiguous_cost_quote_without_submitting(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []

    def handler(entry):
        if entry["method"] == "POST":
            return FakeResponse({
                "transactions": {
                    "list": [{"type": "debit", "amount": 8, "accountType": "green"}],
                    "insufficientBuzz": False,
                },
                "status": "unassigned",
            })
        raise AssertionError("No image download should occur")

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()

    with pytest.raises(civitai_provider.CivitaiWorkflowError, match="non-Blue debit"):
        await generator.generate_variants(source, {"subject": "test"})

    assert len(captured) == 1
    assert captured[0]["params"]["whatif"] == "true"


@pytest.mark.asyncio
async def test_refuses_blue_cost_above_safety_ceiling(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []

    def handler(entry):
        if entry["method"] == "POST":
            return FakeResponse({
                "transactions": {
                    "list": [{"type": "debit", "amount": 200, "accountType": "blue"}],
                    "insufficientBuzz": False,
                },
                "status": "unassigned",
                "currencies": ["blue"],
            })
        raise AssertionError("No image download should occur")

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()

    with pytest.raises(civitai_provider.CivitaiWorkflowError, match="above the configured free-only safety ceiling"):
        await generator.generate_variants(source, {"subject": "test"})

    assert len(captured) == 1
    assert captured[0]["params"]["whatif"] == "true"
    assert len(captured[0]["json"]["steps"]) == 3


def test_signed_civitai_source_url_allows_only_the_signed_file(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "products" / "source.jpg")
    url = create_civitai_source_url(source)
    token = url.rsplit("/", 1)[-1]
    resolved, mime_type = resolve_civitai_source_token(token)

    assert resolved == source.resolve()
    assert mime_type == "image/jpeg"

    with pytest.raises(CivitaiSourceUrlError, match="Invalid signed source URL"):
        resolve_civitai_source_token(token[:-1] + ("0" if token[-1] != "0" else "1"))


def test_signed_civitai_source_url_rejects_placeholder_admin_secret(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "admin_session_secret", "replace-with-a-different-long-random-admin-session-secret")
    source = _write_source(settings.uploads_dir / "source.jpg")
    with pytest.raises(CivitaiSourceUrlError, match="real random secret"):
        create_civitai_source_url(source)


def test_signed_civitai_source_url_rejects_out_of_storage_path(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    outside = _write_source(tmp_path / "outside.jpg")
    with pytest.raises(CivitaiSourceUrlError, match="must be inside"):
        create_civitai_source_url(outside)


def test_cost_parser_reads_currency_breakdown_and_refuses_paid_currency_quote():
    extract = civitai_provider._CivitaiBaseImageGenerator._extract_cost
    assert extract({"transactions": {"list": [{"type": "debit", "amount": 8, "accountType": "blue"}]}}) == 8.0
    assert extract({"cost": {"blue": 8, "green": 0, "yellow": 0}}) == 8.0
    assert extract({"cost": {"currencies": {"blue": 40}}}) == 40.0
    assert extract({"cost": {"breakdown": [{"currency": "blue", "amount": 8}]}}) == 8.0
    with pytest.raises(civitai_provider.CivitaiWorkflowError, match="purchased Buzz"):
        extract({"cost": {"green": 8, "yellow": 0}})
    assert extract({"cost": {"total": 8}}) is None
    assert extract({"cost": {"total": 8}, "currencies": ["blue"]}) == 8.0

@pytest.mark.asyncio
async def test_insufficient_earned_blue_stops_before_any_generation_submission(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []

    def handler(entry):
        if entry["method"] == "POST":
            return FakeResponse({
                "transactions": {"list": [], "insufficientBuzz": True},
                "status": "unassigned",
            })
        raise AssertionError("No generation or download should run")

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()

    with pytest.raises(civitai_provider.CivitaiWorkflowError, match="Insufficient earned Blue Buzz"):
        await generator.generate_variants(source, {"subject": "test"})

    assert len(captured) == 1
    assert captured[0]["params"]["whatif"] == "true"


@pytest.mark.asyncio
async def test_cost_preview_retries_503_and_honors_retry_after_before_submitting(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []
    sleeps = []
    preview_count = 0

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(civitai_provider.asyncio, "sleep", fake_sleep)

    def handler(entry):
        nonlocal preview_count
        if entry["method"] == "POST" and entry["params"].get("whatif") == "true":
            preview_count += 1
            if preview_count == 1:
                return FakeResponse(
                    {"detail": "A dependency is temporarily unavailable; retry the request."},
                    status_code=503,
                    headers={"content-type": "application/json", "Retry-After": "2"},
                )
        return _workflow_handler(entry, quote_cost=24)

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()
    results = await generator.generate_variants(source, {"subject": "test product"})

    assert len(results) == 3
    assert preview_count == 2
    assert sleeps == [2.0]
    post_params = [item["params"].get("whatif") for item in captured if item["method"] == "POST"]
    assert post_params == ["true", "true", "false"]


@pytest.mark.asyncio
async def test_cost_preview_stops_after_bounded_503_retries_without_submitting(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(civitai_provider.asyncio, "sleep", fake_sleep)

    def handler(entry):
        return FakeResponse(
            {"detail": "A dependency is temporarily unavailable; retry the request."},
            status_code=503,
            headers={"content-type": "application/json"},
        )

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()

    with pytest.raises(civitai_provider.CivitaiWorkflowError, match="HTTP 503"):
        await generator.generate_variants(source, {"subject": "test product"})

    assert len(captured) == 3
    assert all(item["params"].get("whatif") == "true" for item in captured)
    assert sleeps == [1.0, 2.0]


def test_retry_after_parser_supports_seconds_and_caps_wait(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()

    assert generator._retry_after_seconds(FakeResponse(headers={"Retry-After": "3"}), 1.0, 8.0) == 3.0
    assert generator._retry_after_seconds(FakeResponse(headers={"Retry-After": "90"}), 1.0, 8.0) == 8.0
    assert generator._retry_after_seconds(FakeResponse(headers={}), 2.0, 8.0) == 2.0


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [429, 500, 502, 504])
async def test_cost_preview_retries_other_transient_http_statuses(monkeypatch, tmp_path, status_code):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []
    preview_count = 0

    async def fake_sleep(_seconds):
        return None

    monkeypatch.setattr(civitai_provider.asyncio, "sleep", fake_sleep)

    def handler(entry):
        nonlocal preview_count
        if entry["method"] == "POST" and entry["params"].get("whatif") == "true":
            preview_count += 1
            if preview_count == 1:
                return FakeResponse(
                    {"detail": "Temporary service response"},
                    status_code=status_code,
                    headers={"content-type": "application/json", "Retry-After": "0"},
                )
        return _workflow_handler(entry, quote_cost=24)

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()
    results = await generator.generate_variants(source, {"subject": "test product"})

    assert len(results) == 3
    assert preview_count == 2


@pytest.mark.asyncio
async def test_generation_submission_is_not_retried_after_503(monkeypatch, tmp_path):
    _setup_civitai(monkeypatch, tmp_path)
    source = _write_source(settings.uploads_dir / "source.jpg")
    captured = []
    submission_count = 0

    def handler(entry):
        nonlocal submission_count
        if entry["method"] == "POST" and entry["params"].get("whatif") == "false":
            submission_count += 1
            return FakeResponse(
                {"detail": "A dependency is temporarily unavailable; retry the request."},
                status_code=503,
                headers={"content-type": "application/json"},
            )
        return _workflow_handler(entry, quote_cost=24)

    _install_fake_client(monkeypatch, handler, captured)
    generator = civitai_provider.CivitaiJuggernautXLImageGenerator()

    with pytest.raises(civitai_provider.CivitaiWorkflowError, match="generation submission failed with HTTP 503"):
        await generator.generate_variants(source, {"subject": "test product"})

    assert submission_count == 1
    assert [item["params"].get("whatif") for item in captured if item["method"] == "POST"] == ["true", "false"]
