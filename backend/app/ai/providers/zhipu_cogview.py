"""Zhipu CogView-3-Flash background-plate provider.

CogView-3-Flash is text-to-image only; it does not accept a source product image.
To keep CatalogAI from silently replacing a real SKU with an invented product,
this adapter generates *empty backgrounds* and composites the original pixels
back on top. It only proceeds when the source is transparent or has a confidently
uniform, border-connected background. Ambiguous source images fail closed.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import ipaddress
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import cv2
import httpx
import numpy as np
from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from app.core.config import settings

logger = logging.getLogger(__name__)


class ZhipuCogViewBackgroundGenerator:
    """Generate empty backgrounds and composite the source product cutout."""

    PROVIDER_NAME = "zhipu_cogview"
    VARIANT_SCENES = {
        "studio": (
            "empty premium e-commerce product photography studio background, seamless warm white "
            "to very light grey cyclorama, matte floor, soft diffused studio lighting, subtle floor "
            "gradient, completely empty central foreground"
        ),
        "lifestyle": (
            "empty premium lifestyle photography environment suitable for the product category "
            "described below, natural daylight, elegant real-world setting, realistic materials, "
            "clear empty surface in the lower center for a product to be composited later"
        ),
        "editorial": (
            "empty luxury editorial product photography set, restrained architectural backdrop, "
            "elegant plinth or subtle platform, refined directional studio lighting, premium art "
            "direction, open empty foreground center for a product to be composited later"
        ),
    }

    def __init__(self) -> None:
        self.base_url = settings.zhipu_base_url.rstrip("/")
        self.model = settings.zhipu_cogview_model
        self.size = settings.zhipu_cogview_size
        self.timeout_seconds = float(settings.zhipu_timeout_seconds)
        self.background_tolerance = int(settings.zhipu_background_color_tolerance)
        self._generation_semaphore = asyncio.Semaphore(
            max(1, int(settings.zhipu_max_concurrency))
        )

    def _headers(self) -> dict[str, str]:
        api_key = settings.zhipu_api_key.strip()
        if not api_key or api_key.lower().startswith(("replace-with-", "your-", "your_")):
            raise RuntimeError(
                "Set ZHIPU_API_KEY from the Zhipu Open Platform before using CogView fallback"
            )
        return {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    @staticmethod
    def _is_public_https_url(value: str) -> bool:
        parsed = urlparse(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return False
        try:
            address = ipaddress.ip_address(parsed.hostname)
            return address.is_global
        except ValueError:
            hostname = parsed.hostname.lower().rstrip(".")
            return hostname not in {"localhost", "localhost.localdomain"} and not hostname.endswith(
                (".localhost", ".local", ".internal")
            )

    @staticmethod
    def _extract_image_bytes(payload: dict[str, Any]) -> tuple[bytes | None, str | None]:
        data = payload.get("data")
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise RuntimeError(f"CogView response did not contain data[0]: {str(payload)[:500]}")
        item = data[0]
        encoded = item.get("b64_json")
        if isinstance(encoded, str) and encoded.strip():
            try:
                return base64.b64decode(encoded, validate=True), None
            except (binascii.Error, ValueError) as exc:
                raise RuntimeError("CogView returned invalid Base64 image data") from exc
        image_url = item.get("url")
        if isinstance(image_url, str) and image_url.strip():
            if not ZhipuCogViewBackgroundGenerator._is_public_https_url(image_url):
                raise RuntimeError("CogView returned a non-HTTPS or non-public image URL")
            return None, image_url
        raise RuntimeError("CogView response contained neither b64_json nor url")

    async def _generate_background(
        self, client: httpx.AsyncClient, *, prompt: str, headers: dict[str, str]
    ) -> bytes:
        response = await client.post(
            f"{self.base_url}/images/generations",
            headers=headers,
            json={
                "model": self.model,
                "prompt": prompt,
                "n": 1,
                "size": self.size,
            },
        )
        if response.is_error:
            raise RuntimeError(
                f"CogView background generation failed with HTTP {response.status_code}: "
                f"{response.text[:1000]}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("CogView returned a non-JSON generation response") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("CogView returned an unexpected generation response shape")
        image_bytes, image_url = self._extract_image_bytes(payload)
        if image_bytes is not None:
            return image_bytes
        assert image_url is not None
        # Do not follow arbitrary redirects from the provider's returned URL.
        image_response = await client.get(image_url, follow_redirects=False)
        if image_response.is_error:
            raise RuntimeError(
                f"Could not download CogView output image (HTTP {image_response.status_code})"
            )
        content_type = image_response.headers.get("content-type", "").lower()
        if not content_type.startswith("image/"):
            raise RuntimeError("CogView output URL did not return an image content type")
        return image_response.content

    @staticmethod
    def _transparent_cutout(source: Path, tolerance: int) -> Image.Image:
        """Return a cropped RGBA subject; reject uncertain opaque backgrounds."""
        if not source.is_file():
            raise FileNotFoundError(f"Product source image does not exist: {source}")
        try:
            with Image.open(source) as opened:
                image = ImageOps.exif_transpose(opened).convert("RGBA")
                image.load()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise RuntimeError("CogView fallback could not read the original product image") from exc

        rgba = np.asarray(image).copy()
        existing_alpha = rgba[:, :, 3]
        if int(existing_alpha.min()) < 255 and int(existing_alpha.max()) > 0:
            alpha = existing_alpha
        else:
            rgb = rgba[:, :, :3]
            height, width = rgb.shape[:2]
            if width < 32 or height < 32:
                raise RuntimeError("CogView fallback requires a source image of at least 32x32px")

            # Estimate background colour from corner patches. Requiring the four
            # estimates to agree makes this intentionally conservative.
            patch_h = max(2, height // 24)
            patch_w = max(2, width // 24)
            corners = [
                rgb[:patch_h, :patch_w],
                rgb[:patch_h, -patch_w:],
                rgb[-patch_h:, :patch_w],
                rgb[-patch_h:, -patch_w:],
            ]
            corner_medians = np.array(
                [np.median(patch.reshape(-1, 3), axis=0) for patch in corners], dtype=np.float32
            )
            background = np.median(corner_medians, axis=0)
            corner_spread = np.linalg.norm(corner_medians - background, axis=1).max()
            if corner_spread > max(24, tolerance * 1.25):
                raise RuntimeError(
                    "CogView fallback refused this source: background is not uniformly coloured "
                    "at all four corners. Use an image with a transparent or plain background."
                )

            distance = np.linalg.norm(rgb.astype(np.float32) - background, axis=2)
            candidate_background = (distance <= tolerance).astype(np.uint8)
            border = np.concatenate(
                [candidate_background[0, :], candidate_background[-1, :],
                 candidate_background[:, 0], candidate_background[:, -1]]
            )
            if float(border.mean()) < 0.70:
                raise RuntimeError(
                    "CogView fallback refused this source: too much foreground touches the image border"
                )
            count, labels = cv2.connectedComponents(candidate_background, connectivity=8)
            if count <= 1:
                raise RuntimeError("CogView fallback could not identify the plain image background")
            border_labels = np.unique(
                np.concatenate([labels[0, :], labels[-1, :], labels[:, 0], labels[:, -1]])
            )
            background_mask = np.isin(labels, border_labels)
            foreground_ratio = float((~background_mask).mean())
            background_ratio = float(background_mask.mean())
            # A thin frame or border must not be mistaken for the whole background.
            # Requiring a meaningful background area is deliberately conservative.
            if not 0.025 <= foreground_ratio <= 0.75 or background_ratio < 0.25:
                raise RuntimeError(
                    "CogView fallback refused this source: detected product/background mask is not trustworthy"
                )
            alpha = np.where(background_mask, 0, 255).astype(np.uint8)
            alpha = cv2.GaussianBlur(alpha, (0, 0), sigmaX=0.8)

        rgba[:, :, 3] = alpha
        cutout = Image.fromarray(rgba, mode="RGBA")
        bbox = cutout.getchannel("A").point(lambda value: 255 if value > 12 else 0).getbbox()
        if not bbox:
            raise RuntimeError("CogView fallback could not isolate the product from its background")
        left, top, right, bottom = bbox
        pad_x = max(2, int((right - left) * 0.025))
        pad_y = max(2, int((bottom - top) * 0.025))
        left = max(0, left - pad_x)
        top = max(0, top - pad_y)
        right = min(cutout.width, right + pad_x)
        bottom = min(cutout.height, bottom + pad_y)
        return cutout.crop((left, top, right, bottom))

    @staticmethod
    def _compose(background_bytes: bytes, cutout: Image.Image, output_path: Path) -> None:
        try:
            with Image.open(io.BytesIO(background_bytes)) as opened:
                background = ImageOps.exif_transpose(opened).convert("RGB")
                background = ImageOps.fit(
                    background, (1024, 1024), method=Image.Resampling.LANCZOS
                ).convert("RGBA")
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise RuntimeError("CogView returned an invalid background image") from exc

        subject = cutout.copy()
        max_width, max_height = 700, 700
        scale = min(max_width / subject.width, max_height / subject.height, 1.0)
        if scale < 1.0:
            subject = subject.resize(
                (max(1, int(subject.width * scale)), max(1, int(subject.height * scale))),
                Image.Resampling.LANCZOS,
            )

        x = (background.width - subject.width) // 2
        y = background.height - subject.height - 92

        # Add a subtle contact shadow from the original alpha mask; the actual
        # product pixels remain sourced from the uploaded image, not CogView.
        alpha = subject.getchannel("A")
        shadow_alpha = alpha.filter(ImageFilter.GaussianBlur(radius=13)).point(
            lambda value: int(value * 0.28)
        )
        shadow = Image.new("RGBA", subject.size, (0, 0, 0, 0))
        shadow.putalpha(shadow_alpha)
        background.alpha_composite(shadow, (x + 4, y + 13))
        background.alpha_composite(subject, (x, y))
        background.convert("RGB").save(output_path, format="PNG", optimize=True)

    @staticmethod
    def _background_prompt(variant: str, description: dict[str, Any]) -> str:
        scene = ZhipuCogViewBackgroundGenerator.VARIANT_SCENES[variant]
        category = str(description.get("category") or description.get("product_type") or "consumer product").strip()
        return (
            f"Create a photorealistic empty background plate for commercial e-commerce photography. {scene}. "
            f"Product category context: {category}. "
            "CRITICAL: generate the environment only. Absolutely no product, no merchandise, no object, "
            "no bottle, no box, no appliance, no furniture, no people, no hands, no typography, no letters, "
            "no logos, no watermark. Keep the lower central foreground uncluttered so an existing real "
            "product photograph can be composited there. Professional realistic lighting, high detail."
        )

    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, str]]:
        headers = self._headers()
        cutout = self._transparent_cutout(Path(source), self.background_tolerance)
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        results: list[dict[str, str]] = []

        async with self._generation_semaphore:
            timeout = httpx.Timeout(self.timeout_seconds, connect=30.0)
            try:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    for variant in ("studio", "lifestyle", "editorial"):
                        background_bytes = await self._generate_background(
                            client,
                            prompt=self._background_prompt(variant, description),
                            headers=headers,
                        )
                        output_path = output_dir / f"{uuid4().hex}_{variant}.png"
                        self._compose(background_bytes, cutout, output_path)
                        results.append({"variant": variant, "path": str(output_path)})
                return results
            except Exception:
                for item in results:
                    try:
                        Path(item["path"]).unlink(missing_ok=True)
                    except OSError:
                        logger.warning("Could not remove a partial CogView output")
                raise
