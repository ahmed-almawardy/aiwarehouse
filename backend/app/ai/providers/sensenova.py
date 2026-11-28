"""SenseNova U1.5 Lite reference-image editing provider.

The API is synchronous and accepts reference images as HTTP(S) URLs or Base64
Data URLs. This adapter uses a bounded Data URL so private product uploads do
not need to be made public, requests Base64 output, and validates/saves every
image locally before returning it to the application.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import logging
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from app.ai.providers.image_prompts import IMAGE_VARIANTS, build_variant_prompt
from app.core.config import settings

logger = logging.getLogger(__name__)


class SenseNovaImageGenerator:
    """Generate Studio, Lifestyle and Editorial edits from the original photo."""

    PROVIDER_NAME = "sensenova"

    def __init__(self) -> None:
        self.base_url = settings.sensenova_base_url.rstrip("/")
        self.model = settings.sensenova_image_model
        self.timeout_seconds = float(settings.sensenova_timeout_seconds)
        self.max_input_dimension = int(settings.sensenova_max_input_dimension)
        self.response_format = settings.sensenova_response_format
        self.watermark = bool(settings.sensenova_watermark)
        self.prompt_extend = bool(settings.sensenova_prompt_extend)
        self._generation_semaphore = asyncio.Semaphore(
            max(1, int(settings.sensenova_max_concurrency))
        )

    def _headers(self) -> dict[str, str]:
        api_key = settings.sensenova_api_key.strip()
        if not api_key or api_key.lower().startswith(("replace-with-", "your-", "your_")):
            raise RuntimeError(
                "Set SENSENOVA_API_KEY from the SenseNova developer console before image generation"
            )
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _source_data_url(self, source: Path) -> str:
        if not source.is_file():
            raise FileNotFoundError(f"Product source image does not exist: {source}")
        try:
            with Image.open(source) as opened:
                image = ImageOps.exif_transpose(opened)
                image.thumbnail(
                    (self.max_input_dimension, self.max_input_dimension),
                    Image.Resampling.LANCZOS,
                )
                has_alpha = "A" in image.getbands() and image.getchannel("A").getextrema()[0] < 255
                buffer = io.BytesIO()
                if has_alpha:
                    image.convert("RGBA").save(buffer, format="PNG", optimize=True)
                    mime_type = "image/png"
                else:
                    image.convert("RGB").save(
                        buffer, format="JPEG", quality=90, optimize=True
                    )
                    mime_type = "image/jpeg"
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise RuntimeError("SenseNova could not read the original product photo") from exc
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"

    @staticmethod
    def _extract_image_bytes(payload: dict[str, Any]) -> bytes:
        data = payload.get("data")
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise RuntimeError(f"SenseNova response did not contain an image in data[0]: {str(payload)[:500]}")
        encoded = data[0].get("b64_json")
        if not isinstance(encoded, str) or not encoded.strip():
            raise RuntimeError(
                "SenseNova did not return data[0].b64_json; configure SENSENOVA_RESPONSE_FORMAT=b64_json"
            )
        try:
            return base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise RuntimeError("SenseNova returned invalid Base64 image data") from exc

    @staticmethod
    def _save_image(image_bytes: bytes, output_path: Path) -> None:
        try:
            with Image.open(io.BytesIO(image_bytes)) as opened:
                opened.load()
                image = ImageOps.exif_transpose(opened)
                image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                if image.width < 256 or image.height < 256:
                    raise RuntimeError("SenseNova returned an image below the minimum 256px dimension")
                if image.width > 8192 or image.height > 8192:
                    raise RuntimeError("SenseNova returned an image above the 8192px safety limit")
                image.save(output_path, format="PNG", optimize=True)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise RuntimeError("SenseNova returned an invalid or unreadable image") from exc

    async def _generate_one(
        self,
        client: httpx.AsyncClient,
        *,
        source_data_url: str,
        prompt: str,
        variant: str,
        output_dir: Path,
        headers: dict[str, str],
    ) -> dict[str, str]:
        request_body = {
            "model": self.model,
            "images": [{"image_url": source_data_url}],
            "prompt": prompt,
            "n": 1,
            "size": "auto",
            "watermark": self.watermark,
            "prompt_extend": self.prompt_extend,
            "response_format": self.response_format,
        }
        response = await client.post(
            f"{self.base_url}/images/edits",
            headers=headers,
            json=request_body,
        )
        if response.is_error:
            detail = response.text[:1000]
            raise RuntimeError(
                f"SenseNova image edit failed with HTTP {response.status_code}: {detail}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("SenseNova returned a non-JSON image-edit response") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("SenseNova returned an unexpected image-edit response shape")
        image_bytes = self._extract_image_bytes(payload)
        output_path = output_dir / f"{uuid4().hex}_{variant}.png"
        self._save_image(image_bytes, output_path)
        return {"variant": variant, "path": str(output_path)}

    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, str]]:
        headers = self._headers()
        source_data_url = self._source_data_url(Path(source))
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        results: list[dict[str, str]] = []

        # Keep one complete three-image set together and limit parallel sets. This
        # prevents a burst of concurrent product requests from exhausting the beta quota.
        async with self._generation_semaphore:
            timeout = httpx.Timeout(self.timeout_seconds, connect=30.0)
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    for variant, instruction in IMAGE_VARIANTS:
                        prompt = build_variant_prompt(instruction, description)
                        prompt += (
                            "\nSTRICT PRODUCT FIDELITY: the source photo is authoritative. "
                            "Do not redesign, reinterpret, replace, duplicate, recolor, reshape, "
                            "or add/remove any part of the product. Keep logos, labels, printed "
                            "text, symbols and packaging unchanged. Edit only the scene, background, "
                            "surface, composition and lighting."
                        )
                        results.append(
                            await self._generate_one(
                                client,
                                source_data_url=source_data_url,
                                prompt=prompt,
                                variant=variant,
                                output_dir=output_dir,
                                headers=headers,
                            )
                        )
                return results
            except Exception:
                for item in results:
                    try:
                        Path(item["path"]).unlink(missing_ok=True)
                    except OSError:
                        logger.warning("Could not remove a partial SenseNova output")
                raise
