"""Civitai Orchestration image editing with a strict earned-Blue-Buzz-only policy.

Primary: Juggernaut XL (SDXL) image-to-image variants.
Fallback: Qwen-Image-Edit 2511 image editing.

Every preview and submission pins currencies=["blue"]. Civitai documents Blue as
earned currency; Green and Yellow are purchased. The orchestrator rejects a job
when the allowed currency cannot cover it, so this adapter never permits a paid
currency fallback.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from app.ai.providers.image_prompts import IMAGE_VARIANTS, build_variant_prompt
from app.core.config import settings
from app.services.civitai_source_media import create_civitai_source_url

logger = logging.getLogger(__name__)

ORCHESTRATOR_URL = "https://orchestration.civitai.com"
BLUE_ONLY_CURRENCIES = ["blue"]
SDXL_JUGGERNAUT_AIR = "urn:air:sdxl:checkpoint:civitai:101055@128078"


class CivitaiWorkflowError(RuntimeError):
    """Raised when Civitai rejects or fails an image workflow."""


class _CivitaiBaseImageGenerator:
    provider_name = "civitai"

    def __init__(self) -> None:
        self.base_url = (settings.civitai_orchestrator_base_url or ORCHESTRATOR_URL).rstrip("/")
        self.token = settings.civitai_api_token.strip()
        self.poll_interval = float(settings.civitai_poll_interval_seconds)
        self.timeout_seconds = int(settings.civitai_task_timeout_seconds)
        self.max_input_dimension = int(settings.civitai_image_max_dimension)
        self.max_blue_buzz_per_image = float(settings.civitai_max_blue_buzz_per_image)
        self.preview_retry_attempts = int(settings.civitai_preview_retry_attempts)
        self.preview_retry_base_seconds = float(settings.civitai_preview_retry_base_seconds)
        self.preview_retry_max_seconds = float(settings.civitai_preview_retry_max_seconds)

    def _headers(self) -> dict[str, str]:
        if not self.token or self.token.lower().startswith(("replace-with-", "your-", "your_")):
            raise RuntimeError(
                "CIVITAI_API_TOKEN is required. Create a Civitai API token with AI Services generation permission."
            )
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _source_data_uri(self, source: Path) -> str:
        """Encode the private source photo as a bounded data URI; no public upload needed."""
        if not source.is_file():
            raise FileNotFoundError(f"Product source image does not exist: {source}")
        try:
            with Image.open(source) as opened:
                image = ImageOps.exif_transpose(opened).convert("RGB")
                image.thumbnail((self.max_input_dimension, self.max_input_dimension))
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=84, optimize=True)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise RuntimeError("Civitai could not read the original product photograph") from exc
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"

    def _workflow_body(self, *, source_image: str, variant: str, prompt: str) -> dict[str, Any]:
        raise NotImplementedError

    @staticmethod
    def _blue_only_workflow_steps(steps: list[dict[str, Any]]) -> dict[str, Any]:
        # Blue is earned. Green and Yellow are purchased. The orchestrator rejects
        # the workflow if Blue cannot cover the entire three-image set.
        return {
            "steps": steps,
            "currencies": ["blue"],
            "allowMatureContent": False,
            # Never automatically upgrade mature outputs to a paid Yellow balance.
            "upgradeMode": "manual",
        }

    @classmethod
    def _blue_only_workflow(cls, variant: str, step_input: dict[str, Any]) -> dict[str, Any]:
        return cls._blue_only_workflow_steps([
            {"name": variant, "$type": "imageGen", "input": step_input}
        ])

    def _source_image(self, source: Path) -> str:
        raise NotImplementedError

    @staticmethod
    def _extract_cost(payload: dict[str, Any]) -> float | None:
        """Extract the Blue-only estimate from Civitai's preview response.

        The current orchestrator returns `transactions.list` entries with an
        `accountType` and `amount`. Some deployments also expose a per-currency
        `cost` map. Ambiguous totals are rejected rather than guessed.
        """
        transactions = payload.get("transactions")
        if isinstance(transactions, dict):
            entries = transactions.get("list")
            if isinstance(entries, list):
                blue_total = 0.0
                saw_blue_debit = False
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    if str(entry.get("type", "")).lower() != "debit":
                        continue
                    amount = entry.get("amount")
                    account_type = str(entry.get("accountType") or "").lower()
                    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
                        continue
                    if amount <= 0:
                        continue
                    if account_type != "blue":
                        raise CivitaiWorkflowError(
                            "Civitai cost preview included a non-Blue debit despite the Blue-only request; refusing to submit"
                        )
                    blue_total += float(amount)
                    saw_blue_debit = True
                if saw_blue_debit:
                    return blue_total

        cost = payload.get("cost")
        if isinstance(cost, dict):
            # Any quoted purchased-currency debit is a hard stop, even though
            # the submitted workflow is also restricted to Blue server-side.
            for paid_key in ("green", "yellow"):
                paid_value = cost.get(paid_key)
                if isinstance(paid_value, (int, float)) and paid_value > 0:
                    raise CivitaiWorkflowError(
                        "Civitai cost preview included purchased Buzz; refusing to submit"
                    )
            # Current/alternate API response: cost broken down by Buzz currency.
            for key in ("blue", "blueBuzz", "blueTotal"):
                value = cost.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    return float(value)

            # Some response versions wrap the currency map in `currencies` or
            # `breakdown`; only the earned Blue entry is accepted.
            for key in ("currencies", "breakdown", "byCurrency"):
                nested = cost.get(key)
                if isinstance(nested, dict):
                    for paid_key in ("green", "yellow"):
                        paid_value = nested.get(paid_key)
                        if isinstance(paid_value, (int, float)) and paid_value > 0:
                            raise CivitaiWorkflowError(
                                "Civitai cost preview included purchased Buzz; refusing to submit"
                            )
                    for blue_key in ("blue", "blueBuzz", "blueTotal"):
                        value = nested.get(blue_key)
                        if isinstance(value, (int, float)) and not isinstance(value, bool):
                            return float(value)
                elif isinstance(nested, list):
                    blue_total = 0.0
                    found = False
                    for item in nested:
                        if not isinstance(item, dict):
                            continue
                        currency = str(item.get("currency") or item.get("type") or item.get("accountType") or "").lower()
                        value = item.get("amount", item.get("cost", item.get("total")))
                        if currency == "blue" and isinstance(value, (int, float)):
                            blue_total += float(value)
                            found = True
                        elif currency in {"green", "yellow"} and isinstance(value, (int, float)) and value > 0:
                            raise CivitaiWorkflowError(
                                "Civitai cost preview included purchased Buzz; refusing to submit"
                            )
                    if found:
                        return blue_total

            # Explicitly currency-tagged flat quote.
            currency = str(cost.get("currency") or cost.get("type") or "").lower()
            value = cost.get("amount", cost.get("value"))
            if currency == "blue" and isinstance(value, (int, float)):
                return float(value)

            # A generic total is accepted only when the API echoes the exact
            # Blue-only currency restriction on this response.
            echoed = payload.get("currencies")
            if echoed == ["blue"]:
                for key in ("total", "amount", "estimatedTotal"):
                    value = cost.get(key)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        return float(value)
        elif isinstance(cost, (int, float)) and not isinstance(cost, bool):
            if payload.get("currencies") == ["blue"]:
                return float(cost)

        for container_key in ("workflow", "result", "snapshot"):
            nested = payload.get(container_key)
            if isinstance(nested, dict):
                found = _CivitaiBaseImageGenerator._extract_cost(nested)
                if found is not None:
                    return found
        return None

    @staticmethod
    def _preview_has_insufficient_blue(payload: dict[str, Any]) -> bool:
        transactions = payload.get("transactions")
        if isinstance(transactions, dict) and transactions.get("insufficientBuzz") is True:
            return True
        for key in ("workflow", "result", "snapshot"):
            nested = payload.get(key)
            if isinstance(nested, dict) and _CivitaiBaseImageGenerator._preview_has_insufficient_blue(nested):
                return True
        return False

    @staticmethod
    def _error_detail(payload: Any) -> str:
        if not isinstance(payload, dict):
            return str(payload)[:800]
        parts: list[str] = []
        for key in ("message", "error", "detail", "reason", "errorCode"):
            value = payload.get(key)
            if value:
                parts.append(f"{key}={str(value)[:300]}")
        for key in ("snapshot", "workflow"):
            nested = payload.get(key)
            if isinstance(nested, dict):
                nested_text = _CivitaiBaseImageGenerator._error_detail(nested)
                if nested_text and nested_text != "Civitai request failed":
                    parts.append(nested_text)
        for step in payload.get("steps", []) if isinstance(payload.get("steps"), list) else []:
            if isinstance(step, dict):
                for key in ("error", "reason", "blockedReason"):
                    if step.get(key):
                        parts.append(f"step {step.get('name', '?')}: {str(step[key])[:300]}")
        return "; ".join(dict.fromkeys(parts))[:1200] or "Civitai request failed"

    @staticmethod
    def _retry_after_seconds(response: httpx.Response, fallback_seconds: float, max_seconds: float) -> float:
        """Read Retry-After as seconds or an HTTP date, with a safe upper bound."""
        raw_value = response.headers.get("Retry-After") or response.headers.get("retry-after")
        if raw_value:
            try:
                parsed = float(raw_value.strip())
                return min(max(parsed, 0.0), max_seconds)
            except (TypeError, ValueError):
                try:
                    retry_at = parsedate_to_datetime(raw_value)
                    if retry_at.tzinfo is None:
                        retry_at = retry_at.replace(tzinfo=timezone.utc)
                    wait_seconds = (retry_at - datetime.now(timezone.utc)).total_seconds()
                    return min(max(wait_seconds, 0.0), max_seconds)
                except (TypeError, ValueError, OverflowError):
                    logger.warning("Civitai returned an invalid Retry-After header; using bounded backoff")
        return min(max(fallback_seconds, 0.0), max_seconds)

    async def _post_cost_preview(
        self,
        client: httpx.AsyncClient,
        url: str,
        body: dict[str, Any],
        *,
        variant: str,
    ) -> httpx.Response:
        """Retry only the non-billing what-if request on transient failures.

        A preview does not create a generation job or spend Buzz, so retrying it
        is safe. Actual workflow submissions are deliberately never retried here
        because a repeated submit could create duplicate jobs or charges.
        """
        retryable_statuses = {429, 500, 502, 503, 504}
        last_error: Exception | None = None

        for attempt in range(1, self.preview_retry_attempts + 1):
            try:
                response = await client.post(
                    url,
                    params={"whatif": "true", "wait": "0"},
                    headers=self._headers(),
                    json=body,
                )
            except httpx.RequestError as exc:
                last_error = exc
                if attempt >= self.preview_retry_attempts:
                    break
                delay = min(
                    self.preview_retry_base_seconds * (2 ** (attempt - 1)),
                    self.preview_retry_max_seconds,
                )
                logger.warning(
                    "Civitai cost preview network error for %s (attempt %d/%d, retrying in %.1fs): %s",
                    variant, attempt, self.preview_retry_attempts, delay, type(exc).__name__,
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code not in retryable_statuses or attempt >= self.preview_retry_attempts:
                return response

            fallback_delay = min(
                self.preview_retry_base_seconds * (2 ** (attempt - 1)),
                self.preview_retry_max_seconds,
            )
            delay = self._retry_after_seconds(response, fallback_delay, self.preview_retry_max_seconds)
            logger.warning(
                "Civitai cost preview returned HTTP %d for %s (attempt %d/%d, retrying in %.1fs)",
                response.status_code, variant, attempt, self.preview_retry_attempts, delay,
            )
            await asyncio.sleep(delay)

        if last_error is not None:
            raise CivitaiWorkflowError(
                f"Civitai Blue-Buzz cost preview failed after {self.preview_retry_attempts} attempts "
                f"due to a temporary network error ({type(last_error).__name__}); no generation was submitted"
            ) from last_error
        # The final HTTP response is returned by the loop; this guard is defensive.
        raise CivitaiWorkflowError("Civitai Blue-Buzz cost preview could not be completed; no generation was submitted")

    async def _preview_and_submit(
        self,
        client: httpx.AsyncClient,
        body: dict[str, Any],
        *,
        variant: str,
        expected_image_count: int,
    ) -> dict[str, Any]:
        # Defensive assertion: never permit a code/config change to submit paid Buzz.
        if body.get("currencies") != BLUE_ONLY_CURRENCIES:
            raise RuntimeError("Civitai image generation is locked to earned Blue Buzz only")
        if body.get("allowMatureContent") is not False:
            raise RuntimeError("Civitai product image generation must remain SFW")

        preview_url = f"{self.base_url}/v2/consumer/workflows"
        preview_response = await self._post_cost_preview(
            client, preview_url, body, variant=variant
        )
        self._raise_response(preview_response, "Blue-Buzz cost preview")
        preview_payload = preview_response.json()
        if not isinstance(preview_payload, dict):
            raise CivitaiWorkflowError("Civitai returned an invalid Blue-Buzz cost preview")
        if self._preview_has_insufficient_blue(preview_payload):
            raise CivitaiWorkflowError(
                f"Insufficient earned Blue Buzz for {variant}; no image generation was submitted and no purchased balance can be used"
            )
        preview_error = self._error_detail(preview_payload) if self._is_rejected(preview_payload) else ""
        if preview_error:
            raise CivitaiWorkflowError(f"Civitai rejected the free-Blue-Buzz preview for {variant}: {preview_error}")

        estimated_cost = self._extract_cost(preview_payload)
        if estimated_cost is not None:
            if estimated_cost <= 0:
                raise CivitaiWorkflowError(
                    f"Civitai returned a non-positive Blue Buzz estimate for {variant}; refusing to submit"
                )
            max_workflow_cost = self.max_blue_buzz_per_image * max(1, expected_image_count)
            if estimated_cost > max_workflow_cost:
                raise CivitaiWorkflowError(
                    f"Civitai estimated {estimated_cost:g} Blue Buzz for {variant}, above the configured "
                    f"free-only safety ceiling ({self.max_blue_buzz_per_image:g} per image / "
                    f"{max_workflow_cost:g} for this workflow); no generation was submitted"
                )
            logger.info("Civitai %s preview: %.2f Blue Buzz (Blue-only billing)", variant, estimated_cost)
        else:
            # Cost preview is part of the free-only guard. Fail closed if Civitai
            # changes the response shape; never submit a request we cannot price.
            raise CivitaiWorkflowError(
                f"Civitai did not return a readable Blue Buzz cost estimate for {variant}; "
                "refusing to submit rather than risk an unexpected charge"
            )

        submit_response = await client.post(
            preview_url,
            params={"whatif": "false", "wait": "60"},
            headers=self._headers(),
            json=body,
        )
        self._raise_response(submit_response, "Blue-only generation submission")
        workflow = submit_response.json()
        if not isinstance(workflow, dict):
            raise CivitaiWorkflowError("Civitai returned a non-object workflow response")
        workflow_id = workflow.get("id") or workflow.get("workflowId")
        if workflow_id and self._workflow_needs_polling(workflow):
            workflow = await self._poll_workflow(client, str(workflow_id))
        if self._is_rejected(workflow) or str(workflow.get("status", "")).lower() in {
            "failed", "expired", "canceled", "cancelled"
        }:
            raise CivitaiWorkflowError(
                f"Civitai workflow failed for {variant}: {self._error_detail(workflow)}"
            )
        return workflow

    @staticmethod
    def _raise_response(response: httpx.Response, operation: str) -> None:
        if response.status_code >= 400:
            try:
                payload = response.json()
            except Exception:
                payload = {"message": response.text[:800]}
            detail = _CivitaiBaseImageGenerator._error_detail(payload)
            if response.status_code in {402, 403, 422} and any(
                marker in detail.lower() for marker in ("buzz", "currency", "payment", "balance")
            ):
                raise CivitaiWorkflowError(
                    f"Civitai refused {operation}; no paid currency was allowed. "
                    f"Check your earned Blue Buzz balance and token permissions. HTTP {response.status_code}: {detail}"
                )
            raise CivitaiWorkflowError(
                f"Civitai {operation} failed with HTTP {response.status_code}: {detail}"
            )

    @staticmethod
    def _is_rejected(payload: dict[str, Any]) -> bool:
        status = str(payload.get("status", "")).lower()
        snapshot = payload.get("snapshot")
        error_code = payload.get("errorCode")
        if status in {"failed", "expired", "canceled", "cancelled"} or error_code:
            return True
        if isinstance(snapshot, dict) and (snapshot.get("errorCode") or snapshot.get("error")):
            return True
        return bool(payload.get("error") or payload.get("errors"))

    @staticmethod
    def _workflow_needs_polling(workflow: dict[str, Any]) -> bool:
        return str(workflow.get("status", "")).lower() in {
            "unassigned", "preparing", "scheduled", "processing", "pending", "running"
        }

    async def _poll_workflow(self, client: httpx.AsyncClient, workflow_id: str) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + self.timeout_seconds
        url = f"{self.base_url}/v2/consumer/workflows/{workflow_id}"
        delay = self.poll_interval
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(delay)
            response = await client.get(url, headers=self._headers())
            self._raise_response(response, "workflow status polling")
            workflow = response.json()
            if not isinstance(workflow, dict):
                raise CivitaiWorkflowError("Civitai returned an invalid workflow status response")
            status = str(workflow.get("status", "")).lower()
            if status in {"succeeded", "failed", "expired", "canceled", "cancelled"}:
                return workflow
            delay = min(max(delay * 1.5, self.poll_interval), 20.0)
        raise TimeoutError(f"Civitai workflow {workflow_id} did not finish within {self.timeout_seconds}s")

    @staticmethod
    def _step_image_url(step: dict[str, Any]) -> str | None:
        output = step.get("output")
        if not isinstance(output, dict):
            return None
        for key in ("images", "blobs"):
            items = output.get(key)
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, str) and item.startswith(("https://", "http://")):
                        return item
                    if isinstance(item, dict):
                        url = item.get("url") or item.get("downloadUrl")
                        if isinstance(url, str) and url.startswith(("https://", "http://")):
                            return url
        for key in ("image", "blob"):
            item = output.get(key)
            if isinstance(item, dict):
                url = item.get("url")
                if isinstance(url, str) and url.startswith(("https://", "http://")):
                    return url
        return None

    @staticmethod
    def _save_image(image_bytes: bytes, output_path: Path) -> None:
        try:
            with Image.open(io.BytesIO(image_bytes)) as image:
                image.load()
                normalized = image.convert("RGBA" if "A" in image.getbands() else "RGB")
                normalized.save(output_path, format="PNG", optimize=True)
        except Exception as exc:
            raise RuntimeError("Civitai returned an invalid or unreadable image") from exc

    async def _download_step_result(
        self,
        client: httpx.AsyncClient,
        workflow: dict[str, Any],
        *,
        variant: str,
        output_dir: Path,
    ) -> dict[str, str]:
        steps = workflow.get("steps")
        if not isinstance(steps, list):
            raise CivitaiWorkflowError("Civitai workflow returned no step results")
        matching = next(
            (item for item in steps if isinstance(item, dict) and item.get("name") == variant),
            None,
        )
        if matching is None:
            raise CivitaiWorkflowError(f"Civitai workflow did not return the '{variant}' step")
        step_status = str(matching.get("status", "")).lower()
        if step_status and step_status != "succeeded":
            raise CivitaiWorkflowError(
                f"Civitai '{variant}' step status is '{step_status}': {self._error_detail(matching)}"
            )
        image_url = self._step_image_url(matching)
        if not image_url:
            raise CivitaiWorkflowError(f"Civitai '{variant}' step returned no downloadable image URL")
        response = await client.get(image_url)
        self._raise_response(response, f"{variant} image download")
        content_type = response.headers.get("content-type", "").lower()
        if content_type and not (content_type.startswith("image/") or content_type == "application/octet-stream"):
            raise CivitaiWorkflowError(f"Civitai '{variant}' output URL returned non-image content")
        output_path = output_dir / f"{uuid4().hex}_{variant}.png"
        self._save_image(response.content, output_path)
        return {"variant": variant, "path": str(output_path)}

    async def _generate_all(self, source: Path, description: dict[str, Any]) -> list[dict[str, str]]:
        source_path = Path(source)
        if not source_path.is_file():
            raise FileNotFoundError(f"Product source image does not exist: {source_path}")
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        results: list[dict[str, str]] = []
        timeout = httpx.Timeout(150.0, connect=25.0)
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                # Preview and submit one workflow containing all three variants.
                # Civitai can therefore reject an insufficient Blue balance for
                # the complete set before any individual image is generated.
                steps: list[dict[str, Any]] = []
                variants = list(IMAGE_VARIANTS)
                for variant, instruction in variants:
                    prompt = build_variant_prompt(instruction, description)
                    source_image = self._source_image(source_path)
                    single = self._workflow_body(
                        source_image=source_image,
                        variant=variant,
                        prompt=prompt,
                    )
                    single_steps = single.get("steps")
                    if not isinstance(single_steps, list) or len(single_steps) != 1:
                        raise CivitaiWorkflowError(
                            f"Civitai {self.provider_name} adapter did not produce one valid step for {variant}"
                        )
                    steps.append(single_steps[0])

                body = self._blue_only_workflow_steps(steps)
                workflow = await self._preview_and_submit(
                    client,
                    body,
                    variant="complete three-variant product set",
                    expected_image_count=len(variants),
                )
                for variant, _instruction in variants:
                    result = await self._download_step_result(
                        client,
                        workflow,
                        variant=variant,
                        output_dir=output_dir,
                    )
                    results.append(result)
            return results
        except Exception:
            for item in results:
                try:
                    Path(item["path"]).unlink(missing_ok=True)
                except OSError:
                    logger.warning("Could not remove a partial Civitai image output")
            raise


class CivitaiJuggernautXLImageGenerator(_CivitaiBaseImageGenerator):
    """Primary: Civitai-hosted Juggernaut XL SDXL image-to-image."""

    provider_name = "civitai_sdxl"

    def _source_image(self, source: Path) -> str:
        # Civitai's SDXL createVariant contract expects a fetchable image URL.
        # The URL is HMAC-signed and expires; the private uploads tree is not public.
        return create_civitai_source_url(source)

    def _workflow_body(self, *, source_image: str, variant: str, prompt: str) -> dict[str, Any]:
        step_input = {
            "engine": "sdcpp",
            "ecosystem": "sdxl",
            "operation": "createVariant",
            "model": settings.civitai_sdxl_model_urn,
            "prompt": prompt,
            "negativePrompt": settings.civitai_negative_prompt,
            "width": 1024,
            "height": 1024,
            "cfgScale": float(settings.civitai_sdxl_cfg_scale),
            "steps": int(settings.civitai_sdxl_steps),
            "image": source_image,
            "strength": float(settings.civitai_sdxl_strength),
        }
        return self._blue_only_workflow(variant, step_input)

    async def generate_variants(self, source: Path, description: dict[str, Any]) -> list[dict[str, str]]:
        return await self._generate_all(source, description)


class CivitaiQwenImageEditGenerator(_CivitaiBaseImageGenerator):
    """Fallback: Civitai-hosted Qwen-Image-Edit 2511."""

    provider_name = "civitai_qwen_edit"

    def _source_image(self, source: Path) -> str:
        # Qwen's documented editImage operation accepts Base64/data URLs, so its
        # source can stay in memory and does not need a remotely fetchable URL.
        return self._source_data_uri(source)

    def _workflow_body(self, *, source_image: str, variant: str, prompt: str) -> dict[str, Any]:
        step_input = {
            "engine": "sdcpp",
            "ecosystem": "qwen",
            "model": "20b",
            "operation": "editImage",
            "version": settings.civitai_qwen_edit_version,
            "prompt": prompt,
            "images": [source_image],
            "cfgScale": float(settings.civitai_qwen_cfg_scale),
            "steps": int(settings.civitai_qwen_steps),
        }
        return self._blue_only_workflow(variant, step_input)

    async def generate_variants(self, source: Path, description: dict[str, Any]) -> list[dict[str, str]]:
        return await self._generate_all(source, description)

