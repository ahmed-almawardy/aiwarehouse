from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app.ai.providers.fallback import FallbackImageGenerator


class StubGenerator:
    def __init__(self, results=None, error=None):
        self.results = results or []
        self.error = error
        self.calls = 0

    async def generate_variants(self, source, description):
        self.calls += 1
        if self.error:
            raise self.error
        return self.results


def _three_results(tmp_path: Path, prefix: str):
    results = []
    for variant in ("studio", "lifestyle", "editorial"):
        path = tmp_path / f"{prefix}-{variant}.png"
        Image.new("RGB", (16, 16), "green").save(path)
        results.append({"variant": variant, "path": str(path)})
    return results


@pytest.mark.asyncio
async def test_fallback_regenerates_entire_set_when_primary_fails(tmp_path):
    backup_results = _three_results(tmp_path, "backup")
    primary = StubGenerator(error=RuntimeError("Civitai Juggernaut XL unavailable"))
    backup = StubGenerator(results=backup_results)
    generator = FallbackImageGenerator(
        primary, backup, primary_name="civitai_sdxl", backup_name="civitai_qwen_edit"
    )

    results = await generator.generate_variants(tmp_path / "source.png", {"subject": "chair"})

    assert primary.calls == 1
    assert backup.calls == 1
    assert {item["variant"] for item in results} == {"studio", "lifestyle", "editorial"}
    assert all("backup-" in item["path"] for item in results)


@pytest.mark.asyncio
async def test_fallback_rejects_partial_primary_result_and_cleans_it(tmp_path):
    partial_path = tmp_path / "partial.png"
    Image.new("RGB", (16, 16), "red").save(partial_path)
    primary = StubGenerator(results=[{"variant": "studio", "path": str(partial_path)}])
    backup_results = _three_results(tmp_path, "backup2")
    backup = StubGenerator(results=backup_results)
    generator = FallbackImageGenerator(
        primary, backup, primary_name="civitai_sdxl", backup_name="civitai_qwen_edit"
    )

    results = await generator.generate_variants(tmp_path / "source.png", {"subject": "chair"})

    assert not partial_path.exists()
    assert backup.calls == 1
    assert len(results) == 3


@pytest.mark.asyncio
async def test_primary_success_does_not_call_backup(tmp_path):
    primary_results = _three_results(tmp_path, "primary")
    primary = StubGenerator(results=primary_results)
    backup = StubGenerator(error=AssertionError("fallback should not run"))
    generator = FallbackImageGenerator(
        primary, backup, primary_name="civitai_sdxl", backup_name="civitai_qwen_edit"
    )

    results = await generator.generate_variants(tmp_path / "source.png", {"subject": "chair"})

    assert primary.calls == 1
    assert backup.calls == 0
    assert results == primary_results


@pytest.mark.asyncio
async def test_both_provider_failures_raise_clear_error(tmp_path):
    primary = StubGenerator(error=RuntimeError("primary error"))
    backup = StubGenerator(error=RuntimeError("backup error"))
    generator = FallbackImageGenerator(
        primary, backup, primary_name="civitai_sdxl", backup_name="civitai_qwen_edit"
    )

    with pytest.raises(RuntimeError, match="Both image providers failed"):
        await generator.generate_variants(tmp_path / "source.png", {"subject": "chair"})
