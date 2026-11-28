"""Pollinations image-generation provider (free FLUX models).

Pollinations exposes an OpenAI-compatible API (https://gen.pollinations.ai/v1)
and its FLUX image models are free to use; an API key is optional and only
raises rate limits (free keys at https://enter.pollinations.ai).

Reference-image editing is attempted through the OpenAI ``images.edits``
endpoint. When no key is configured or the edits endpoint is unavailable for
the selected model, the provider transparently falls back to text-to-image
generation (``images.generations``) with a prompt enriched from the source
product description, so variant generation keeps working in every tier.
"""
from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageOps

from app.core.config import settings


class PollinationsImageGenerator:
    """Free FLUX variant generator with edit-then-generate fallback."""

    VARIANTS = (
        ("studio", "Create a high-end clean studio product photograph. Preserve the exact source product identity, geometry, proportions, colors, materials, logos and visible labels. Change only background and studio lighting."),
        ("lifestyle", "Create a realistic lifestyle product photograph in an appropriate environment. Preserve the product itself as faithfully as possible. Change the surroundings and lighting, not the product design."),
        ("editorial", "Create a premium editorial product photograph with sophisticated composition and background. Keep the source product recognizable and faithful. Do not add, remove or redesign product components."),
    )

    def __init__(self) -> None:
        base_url = (
            settings.image_generation_base_url or settings.pollinations_base_url
        ).rstrip("/")
        self.base_url = base_url
        self.url = f"{base_url}/images/generations"
        self.edits_url = f"{base_url}/images/edits"
        self.model = settings.image_generation_model or "flux"
        # Pollinations accepts anonymous requests for free FLUX models; send the
        # key when configured (any non-empty string satisfies the OpenAI client).
        key = settings.pollinations_api_key or settings.image_generation_api_key
        self.headers = {"Authorization": f"Bearer {key}"} if key else {}

    @staticmethod
    def _reference_bytes(path: Path) -> bytes:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1024, 1024))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=90)
            return buffer.getvalue()

    @staticmethod
    def _extract_image(payload: dict[str, Any]) -> bytes:
        data = payload.get("data")
        if not isinstance(data, list) or not data:
            raise RuntimeError(f"Pollinations image response did not contain data: {payload}")
        first = data[0]
        if not isinstance(first, dict):
            raise RuntimeError(f"Pollinations image entry is malformed: {payload}")
        if first.get("b64_json"):
            return base64.b64decode(first["b64_json"])
        url = first.get("url")
        if url:
            raise RuntimeError(
                "Pollinations returned an image URL instead of inline bytes; "
                "request b64_json output or check the model configuration."
            )
        raise RuntimeError(f"Pollinations image entry contained no image: {payload}")

    async def _generate_variant(
        self,
        client: httpx.AsyncClient,
        *,
        prompt: str,
        description_hint: str,
        reference: bytes,
        source_name: str,
    ) -> bytes:
        """Try reference-image editing first, then fall back to text-to-image."""
        files = {"image": (source_name, reference, "image/jpeg")}
        data = {
            "model": self.model,
            "prompt": prompt,
            "size": "1024x1024",
            "response_format": "b64_json",
        }
        if self.headers:
            try:
                response = await client.post(
                    self.edits_url, headers=self.headers, data=data, files=files
                )
                if response.status_code < 400:
                    content_type = response.headers.get("content-type", "")
                    if content_type.startswith("image/"):
                        return response.content
                    return self._extract_image(response.json())
            except (httpx.HTTPError, RuntimeError, ValueError):
                # Fall through to plain generation below.
                pass
        response = await client.post(
            self.url,
            headers={**self.headers, "Content-Type": "application/json"},
            json={
                "model": self.model,
                "prompt": (
                    f"{prompt}\nThe photograph must show this exact product: "
                    f"{description_hint}. Match its shape, colors, materials and visible details."
                ),
                "size": "1024x1024",
                "n": 1,
                "response_format": "b64_json",
            },
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = (exc.response.text or "")[:500]
            raise RuntimeError(
                f"Pollinations generation failed with HTTP {exc.response.status_code}: {detail}"
            ) from exc
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("image/"):
            return response.content
        return self._extract_image(response.json())

    async def generate_variants(self, source: Path, description: dict[str, Any]) -> list[dict[str, Any]]:
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        subject = str(description.get("subject", "the product"))
        constraints = "; ".join(str(x) for x in description.get("preservation_constraints", []))
        colors = ", ".join(str(x) for x in description.get("colors", []))
        materials = ", ".join(str(x) for x in description.get("materials", []))
        description_hint = (
            f"{subject} (dominant colors: {colors or 'unknown'}; "
            f"materials: {materials or 'unknown'})"
        )
        reference = self._reference_bytes(source)
        results: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
            for variant, instruction in self.VARIANTS:
                prompt = f"{instruction}\nSubject: {subject}.\nPreservation constraints: {constraints}."
                image_bytes = await self._generate_variant(
                    client,
                    prompt=prompt,
                    description_hint=description_hint,
                    reference=reference,
                    source_name=source.name,
                )
                filename = f"{uuid4().hex}_{variant}.png"
                output_path = output_dir / filename
                output_path.write_bytes(image_bytes)
                results.append({"variant": variant, "path": str(output_path)})
        return results
