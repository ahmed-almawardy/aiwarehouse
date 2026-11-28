from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from openai import AsyncOpenAI
from PIL import Image, ImageOps

from app.core.config import settings

POLLINATIONS_BASE_URL = "https://gen.pollinations.ai/v1"


class PollinationsImageGenerator:
    """Generate product-image variants by editing the supplied source photo.

    Uses Pollinations' OpenAI-compatible POST /v1/images/edits endpoint.
    A source image is sent with every variant so product identity is grounded
    in the actual uploaded photograph, rather than recreated from text alone.
    """

    VARIANTS = (
        (
            "studio",
            "Create a high-end clean studio product photograph. Preserve the exact source product identity, "
            "geometry, proportions, colors, materials, logos, labels and every physical component. Change "
            "only the background, composition and studio lighting.",
        ),
        (
            "lifestyle",
            "Create a realistic premium lifestyle product photograph in a suitable real-world environment. "
            "Keep the source product itself faithful: do not redesign, recolor, reshape, replace, add or remove "
            "product components, logos, labels or accessories. Change only the surroundings and lighting.",
        ),
        (
            "editorial",
            "Create a premium editorial product photograph with sophisticated composition, background and "
            "lighting. Preserve the source product's identity, geometry, proportions, colors, materials, logos "
            "and labels exactly. Do not add text, badges or extra objects attached to the product.",
        ),
    )

    def _client(self) -> AsyncOpenAI:
        api_key = settings.pollinations_api_key or settings.image_generation_api_key
        if not api_key:
            raise RuntimeError(
                "POLLINATIONS_API_KEY is required when IMAGE_GENERATION_PROVIDER=pollinations"
            )
        return AsyncOpenAI(
            api_key=api_key,
            base_url=(settings.image_generation_base_url or POLLINATIONS_BASE_URL).rstrip("/"),
            timeout=300.0,
            max_retries=2,
        )

    @staticmethod
    def _extract_image_bytes(item: Any) -> bytes:
        encoded = getattr(item, "b64_json", None)
        if isinstance(encoded, str) and encoded:
            try:
                return base64.b64decode(encoded, validate=True)
            except (ValueError, base64.binascii.Error) as exc:
                raise RuntimeError("Pollinations returned invalid base64 image data") from exc
        url = getattr(item, "url", None)
        if isinstance(url, str):
            parsed = urlparse(url)
            # Pollinations stores generated media on this public host. Restrict
            # fallback downloads to prevent an unexpected provider response from
            # turning the backend into an arbitrary-URL fetcher.
            if parsed.scheme == "https" and parsed.hostname == "media.pollinations.ai":
                raise _ImageUrlReturned(url)
            raise RuntimeError("Pollinations returned an image URL outside its media host")
        raise RuntimeError("Pollinations returned neither b64_json nor an HTTPS image URL")

    @staticmethod
    def _reference_upload(source: Path) -> tuple[str, bytes, str]:
        with Image.open(source) as image:
            corrected = ImageOps.exif_transpose(image).convert("RGB")
            corrected.thumbnail((1536, 1536))
            buffer = io.BytesIO()
            corrected.save(buffer, format="JPEG", quality=90, optimize=True)
        return f"{source.stem}.jpg", buffer.getvalue(), "image/jpeg"

    async def _request_variant(
        self,
        client: AsyncOpenAI,
        source: Path,
        prompt: str,
    ) -> bytes:
        filename, image_bytes, content_type = self._reference_upload(source)
        response = await client.images.edit(
            model=settings.image_generation_model,
            image=(filename, image_bytes, content_type),
            prompt=prompt,
            size="1024x1024",
            n=1,
            response_format="b64_json",
        )
        if not response.data:
            raise RuntimeError("Pollinations returned an empty image response")
        try:
            return self._extract_image_bytes(response.data[0])
        except _ImageUrlReturned as result:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(180.0, connect=20.0),
                follow_redirects=True,
            ) as downloader:
                download = await downloader.get(result.url)
                download.raise_for_status()
                if not download.headers.get("content-type", "").startswith("image/"):
                    raise RuntimeError("Pollinations image URL did not return an image content type")
                return download.content

    async def generate_variants(
        self,
        source: Path,
        description: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if not source.is_file():
            raise FileNotFoundError(f"Source product image does not exist: {source}")

        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)

        subject = str(description.get("subject", "the product"))
        constraints = "; ".join(
            str(value) for value in description.get("preservation_constraints", [])
        )
        generation_prompt = str(description.get("generation_prompt", "")).strip()

        results: list[dict[str, Any]] = []
        async with self._client() as client:
            for variant, instruction in self.VARIANTS:
                prompt = (
                    f"{instruction}\nProduct: {subject}.\n"
                    f"Preservation constraints: {constraints}.\n"
                    f"Visual guidance: {generation_prompt}."
                )
                image_bytes = await self._request_variant(client, source, prompt)

                # Normalize provider output to PNG bytes so the saved extension and
                # browser content type stay correct even if a provider returns JPEG.
                try:
                    with Image.open(io.BytesIO(image_bytes)) as generated:
                        normalized = ImageOps.exif_transpose(generated).convert("RGB")
                        buffer = io.BytesIO()
                        normalized.save(buffer, format="PNG", optimize=True)
                        png_bytes = buffer.getvalue()
                except Exception as exc:
                    raise RuntimeError(
                        f"Pollinations returned an unreadable image for variant {variant}"
                    ) from exc

                filename = f"{uuid4().hex}_{variant}.png"
                output_path = output_dir / filename
                output_path.write_bytes(png_bytes)
                results.append({"variant": variant, "path": str(output_path)})

        return results


class _ImageUrlReturned(Exception):
    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.url = url
