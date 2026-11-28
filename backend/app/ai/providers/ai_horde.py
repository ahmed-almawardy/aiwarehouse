"""AI Horde Juggernaut XL image-to-image fallback adapter."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageOps

from app.ai.providers.image_prompts import IMAGE_VARIANTS, build_variant_prompt
from app.core.config import settings

logger = logging.getLogger(__name__)

NEGATIVE_PROMPT = (
    "blurry, low quality, deformed product, changed logo, misspelled text, extra product parts, "
    "missing product parts, watermark, duplicate product, distorted packaging, malformed geometry"
)


class AIHordeHTTPError(RuntimeError):
    """AI Horde API error retaining its structured response details."""

    def __init__(self, status_code: int, message: str, *, rc: str | None = None) -> None:
        self.status_code = status_code
        self.rc = rc
        self.message = message
        super().__init__(f"AI Horde HTTP {status_code}" + (f" [{rc}]" if rc else "") + f": {message}")


class AIHordeImageGenerator:
    """Edit source product images through AI Horde's asynchronous img2img endpoint."""

    PROVIDER_NAME = "ai_horde"

    def __init__(self) -> None:
        self.base_url = settings.ai_horde_api_base_url.rstrip("/")
        self.model = settings.ai_horde_image_model
        self.poll_interval = float(settings.ai_horde_poll_interval_seconds)
        self.request_timeout = float(settings.ai_horde_request_timeout_seconds)
        self.submission_retries = int(settings.ai_horde_submission_retries)
        self.submission_retry_seconds = float(settings.ai_horde_submission_retry_seconds)
        self.submission_interval_seconds = float(settings.ai_horde_submission_interval_seconds)
        # A single cached generator is shared by the application. Serialize submit calls
        # across product requests to avoid bursts against the public Horde API. Polling
        # remains concurrent after each request has been accepted.
        self._submit_lock = asyncio.Lock()
        self._last_submit_at = 0.0

    @staticmethod
    def _source_webp(source: Path) -> tuple[str, int, int]:
        if not source.is_file():
            raise FileNotFoundError(f"Product source image does not exist: {source}")
        max_dimension = int(settings.ai_horde_image_max_dimension)
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
            image.thumbnail((max_dimension, max_dimension))
            width, height = image.size
            # AI Horde/SDXL dimensions must be multiples of 64. Preserve the source aspect ratio.
            width = max(64, int(round(width / 64)) * 64)
            height = max(64, int(round(height / 64)) * 64)
            image = image.resize((width, height), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, format="WEBP", quality=88, method=5)
        return base64.b64encode(buffer.getvalue()).decode("ascii"), width, height

    @staticmethod
    def _decode_generation_image(encoded: str) -> bytes:
        value = encoded.strip()
        if value.startswith("data:"):
            try:
                value = value.split(",", 1)[1]
            except IndexError as exc:
                raise RuntimeError("AI Horde returned a malformed image data URI") from exc
        try:
            return base64.b64decode(value, validate=True)
        except Exception as exc:
            raise RuntimeError("AI Horde returned invalid base64 image data") from exc

    @staticmethod
    def _save_image(image_bytes: bytes, output_path: Path) -> None:
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.load()
                normalized = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                normalized.save(output_path, format="PNG", optimize=True)
        except Exception as exc:
            raise RuntimeError("AI Horde returned an invalid or unreadable image") from exc

    @staticmethod
    def _response_error(response: httpx.Response, operation: str) -> None:
        """Raise an actionable error and preserve AI Horde's JSON `rc` and message."""
        if response.status_code < 400:
            return
        try:
            payload = response.json()
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        rc = str(payload.get("rc") or "").strip() or None
        message = str(payload.get("message") or payload.get("error") or "").strip()
        if not message:
            message = (response.text or "No response body").strip()[:1000]
        if response.status_code == 429 and rc == "TooManyPrompts":
            message = (
                f"AI Horde refused the {operation} because this account already has too many "
                f"generations in progress. Wait for queued jobs to finish and retry. Original message: {message}"
            )
        raise AIHordeHTTPError(response.status_code, message, rc=rc)

    @staticmethod
    def _retry_after_seconds(response: httpx.Response, fallback: float) -> float:
        raw = response.headers.get("Retry-After")
        if raw:
            try:
                parsed = max(0.0, min(float(raw), 60.0))
                if parsed > 0:
                    return parsed
            except ValueError:
                pass
        return fallback

    async def _submit_generation(
        self, client: httpx.AsyncClient, *, url: str, headers: dict[str, str], payload: dict[str, Any]
    ) -> httpx.Response:
        """Submit one job with serialized requests and bounded 429 backoff."""
        async with self._submit_lock:
            loop = asyncio.get_running_loop()
            spacing = self.submission_interval_seconds - (loop.time() - self._last_submit_at)
            if spacing > 0:
                await asyncio.sleep(spacing)

            for attempt in range(self.submission_retries + 1):
                response = await client.post(url, headers=headers, json=payload)
                self._last_submit_at = loop.time()
                if response.status_code != 429:
                    self._response_error(response, "generation submission")
                    return response

                try:
                    error_payload = response.json()
                except Exception:
                    error_payload = {}
                rc = error_payload.get("rc") if isinstance(error_payload, dict) else None
                error_message = error_payload.get("message", "rate limited") if isinstance(error_payload, dict) else "rate limited"
                if attempt >= self.submission_retries:
                    self._response_error(response, "generation submission")

                backoff = self.submission_retry_seconds * (2 ** attempt)
                delay = self._retry_after_seconds(response, backoff)
                # Do not hammer the API when Retry-After is missing, zero or malformed.
                if delay <= 0:
                    delay = backoff
                logger.warning(
                    "AI Horde rate-limited a generation submission (rc=%s, attempt=%d/%d): %s; retrying in %.1fs",
                    rc or "unknown", attempt + 1, self.submission_retries + 1, error_message, delay,
                )
                await asyncio.sleep(delay)

        raise RuntimeError("AI Horde generation submission exhausted its retry policy")

    @staticmethod
    def _headers() -> dict[str, str]:
        api_key = settings.ai_horde_api_key.strip()
        if not api_key or api_key.lower().startswith("replace-with-"):
            raise RuntimeError(
                "Set a valid AI_HORDE_API_KEY for the AI Horde fallback. Register a free AI Horde key."
            )
        client_agent = settings.ai_horde_client_agent.strip()
        if not client_agent or "your-contact-email" in client_agent:
            raise RuntimeError(
                "Set AI_HORDE_CLIENT_AGENT to 'CatalogAI:version:your-real-contact' before using AI Horde."
            )
        return {"apikey": api_key, "Client-Agent": client_agent}

    async def _generate_one(
        self,
        client: httpx.AsyncClient,
        *,
        source_image: str,
        width: int,
        height: int,
        prompt: str,
        variant: str,
        output_dir: Path,
        headers: dict[str, str],
    ) -> dict[str, str]:
        job_id: str | None = None
        completed = False
        output_path: Path | None = None
        try:
            response = await self._submit_generation(
                client,
                url=f"{self.base_url}/generate/async",
                headers=headers,
                payload={
                    "prompt": f"{prompt}### {NEGATIVE_PROMPT}",
                    "params": {
                        "width": width,
                        "height": height,
                        "steps": int(settings.ai_horde_steps),
                        "cfg_scale": float(settings.ai_horde_cfg_scale),
                        "sampler_name": settings.ai_horde_sampler,
                        "denoising_strength": float(settings.ai_horde_denoising_strength),
                        "n": 1,
                    },
                    "models": [self.model],
                    "source_image": source_image,
                    "source_processing": "img2img",
                    "nsfw": False,
                    "censor_nsfw": True,
                    "shared": False,
                    # Avoid the optional R2 image-hosting path; results are returned as base64 WebP.
                    "r2": False,
                    "replacement_filter": True,
                    "dry_run": False,
                },
            )
            payload = response.json()
            job_id = payload.get("id")
            if not job_id:
                raise RuntimeError(f"AI Horde did not return a generation ID: {payload}")

            loop = asyncio.get_running_loop()
            deadline = loop.time() + self.request_timeout
            while loop.time() < deadline:
                await asyncio.sleep(self.poll_interval)
                check_response = await client.get(
                    f"{self.base_url}/generate/check/{job_id}", headers=headers
                )
                self._response_error(check_response, "generation status check")
                check = check_response.json()
                if check.get("faulted"):
                    raise RuntimeError(f"AI Horde generation {job_id} faulted")
                if check.get("done"):
                    status_response = await client.get(
                        f"{self.base_url}/generate/status/{job_id}", headers=headers
                    )
                    self._response_error(status_response, "generation result retrieval")
                    status = status_response.json()
                    generations = status.get("generations") or []
                    if not generations:
                        raise RuntimeError("AI Horde completed the job without returning an image")
                    generation = generations[0]
                    if generation.get("censored"):
                        raise RuntimeError("AI Horde censored the generated product image")
                    encoded_image = generation.get("img")
                    if not encoded_image:
                        raise RuntimeError("AI Horde response contained no generated image")
                    image_bytes = self._decode_generation_image(str(encoded_image))
                    output_path = output_dir / f"{uuid4().hex}_{variant}.png"
                    self._save_image(image_bytes, output_path)
                    completed = True
                    return {"variant": variant, "path": str(output_path)}

            raise TimeoutError(
                f"AI Horde model '{self.model}' did not complete variant '{variant}' "
                f"within {self.request_timeout:.0f} seconds"
            )
        finally:
            if job_id and not completed:
                # Best-effort cancellation prevents abandoned fallback jobs after timeout/errors.
                try:
                    await client.delete(
                        f"{self.base_url}/generate/status/{job_id}", headers=headers
                    )
                except Exception:
                    logger.debug("AI Horde cancellation failed for job %s", job_id, exc_info=True)
            if not completed and output_path is not None:
                output_path.unlink(missing_ok=True)

    async def generate_variants(
        self, source: Path, description: dict[str, Any]
    ) -> list[dict[str, str]]:
        headers = self._headers()
        source_image, width, height = self._source_webp(Path(source))
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)

        timeout = httpx.Timeout(60.0, connect=20.0)
        results: list[dict[str, str]] = []
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                # Submit and finish one variant at a time. The previous version submitted
                # all three generation requests simultaneously; AI Horde can reject this
                # with HTTP 429 / TooManyPrompts, especially on low-priority free accounts.
                # Serial execution trades some latency for reliable admission on the fallback.
                for variant, instruction in IMAGE_VARIANTS:
                    result = await self._generate_one(
                        client,
                        source_image=source_image,
                        width=width,
                        height=height,
                        prompt=build_variant_prompt(instruction, description),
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
                    logger.warning("Could not remove a partial AI Horde image output")
            raise
