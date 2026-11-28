"""ModelScope hosted Qwen-Image-Edit-2511 image-to-image adapter."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageOps

from app.ai.providers.image_prompts import IMAGE_VARIANTS, build_variant_prompt
from app.core.config import settings

logger = logging.getLogger(__name__)


class ModelScopeImageGenerator:
    """Generate three edits from the original product image using ModelScope's async API."""

    PROVIDER_NAME = "modelscope"
    DEFAULT_MODEL = "Qwen/Qwen-Image-Edit-2511"

    def __init__(self) -> None:
        self.base_url = settings.modelscope_api_base_url.rstrip("/")
        self.model = settings.image_generation_model or self.DEFAULT_MODEL
        self.poll_interval = float(settings.modelscope_poll_interval_seconds)
        self.task_timeout = float(settings.modelscope_task_timeout_seconds)

    @staticmethod
    def _source_data_uri(source: Path) -> str:
        """Prepare a bounded JPEG data URI; ModelScope accepts base64 image_url input."""
        if not source.is_file():
            raise FileNotFoundError(f"Product source image does not exist: {source}")
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
            image.thumbnail((2048, 2048))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=90, optimize=True)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"

    @staticmethod
    def _save_image(image_bytes: bytes, output_path: Path) -> None:
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.load()
                normalized = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                normalized.save(output_path, format="PNG", optimize=True)
        except Exception as exc:
            raise RuntimeError("ModelScope returned an invalid or unreadable image") from exc

    @staticmethod
    def _task_error(payload: dict[str, Any]) -> str:
        for key in ("message", "error", "detail", "task_message"):
            value = payload.get(key)
            if value:
                return str(value)[:500]
        return "ModelScope reported a failed image-generation task"

    async def _generate_one(
        self,
        client: httpx.AsyncClient,
        *,
        source_data_uri: str,
        prompt: str,
        variant: str,
        output_dir: Path,
        headers: dict[str, str],
    ) -> dict[str, str]:
        submit_response = await client.post(
            f"{self.base_url}/v1/images/generations",
            headers={**headers, "X-ModelScope-Async-Mode": "true"},
            json={
                "model": self.model,
                "prompt": prompt,
                "image_url": [source_data_uri],
            },
        )
        submit_response.raise_for_status()
        submit_payload = submit_response.json()
        task_id = submit_payload.get("task_id")
        if not task_id:
            raise RuntimeError(f"ModelScope did not return a task_id: {submit_payload}")

        deadline = time.monotonic() + self.task_timeout
        task_headers = {**headers, "X-ModelScope-Task-Type": "image_generation"}
        output_url: str | None = None
        while time.monotonic() < deadline:
            await asyncio.sleep(self.poll_interval)
            status_response = await client.get(
                f"{self.base_url}/v1/tasks/{task_id}", headers=task_headers
            )
            status_response.raise_for_status()
            status_payload = status_response.json()
            task_status = str(status_payload.get("task_status") or "").upper()

            if task_status in {"SUCCEED", "SUCCEEDED", "SUCCESS"}:
                output_images = status_payload.get("output_images") or []
                if isinstance(output_images, str):
                    output_images = [output_images]
                if not output_images or not isinstance(output_images[0], str):
                    raise RuntimeError("ModelScope task succeeded but returned no output image URL")
                output_url = output_images[0]
                break
            if task_status in {"FAILED", "FAILURE", "CANCELED", "CANCELLED"}:
                raise RuntimeError(self._task_error(status_payload))

        if not output_url:
            raise TimeoutError(
                f"ModelScope task {task_id} did not finish within {self.task_timeout:.0f} seconds"
            )
        if not output_url.startswith(("https://", "http://")):
            raise RuntimeError("ModelScope returned an unsupported output-image URL")

        image_response = await client.get(output_url)
        image_response.raise_for_status()
        content_type = image_response.headers.get("content-type", "").lower()
        if content_type and not (
            content_type.startswith("image/") or content_type == "application/octet-stream"
        ):
            raise RuntimeError("ModelScope output URL did not return image content")

        output_path = output_dir / f"{uuid4().hex}_{variant}.png"
        self._save_image(image_response.content, output_path)
        return {"variant": variant, "path": str(output_path)}

    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, str]]:
        api_token = settings.modelscope_api_token.strip()
        if not api_token or api_token.lower().startswith("replace-with-"):
            raise RuntimeError(
                "Set a valid MODELSCOPE_API_TOKEN before using the primary image provider"
            )

        source_data_uri = self._source_data_uri(Path(source))
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        headers = {"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"}
        results: list[dict[str, str]] = []

        try:
            timeout = httpx.Timeout(90.0, connect=20.0)
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                for variant, instruction in IMAGE_VARIANTS:
                    prompt = build_variant_prompt(instruction, description)
                    result = await self._generate_one(
                        client,
                        source_data_uri=source_data_uri,
                        prompt=prompt,
                        variant=variant,
                        output_dir=output_dir,
                        headers=headers,
                    )
                    results.append(result)
            return results
        except Exception:
            for item in results:
                try:
                    Path(item["path"]).unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove a partial ModelScope image output")
            raise
