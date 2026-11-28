"""Google Gemini vision provider (free AI Studio tier).

Gemini Flash models are natively multimodal and follow JSON instructions
reliably, so product-image understanding is done in a single chat-completions
call through Google's OpenAI-compatible endpoint instead of the two-stage
vision-then-JSON-Mode design required by Cloudflare Workers AI.

The provider returns exactly the same validated payloads as the Cloudflare
and OpenAI vision providers; only the transport layer differs.
"""
from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageOps

from app.ai.providers.cloudflare import CloudflareVisionProvider
from app.core.config import settings


def _api_key() -> str:
    key = settings.gemini_api_key or settings.vision_api_key or settings.chat_api_key
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is required for the Gemini vision provider "
            "(free key: https://aistudio.google.com)"
        )
    return key


def _data_url(path: Path, max_side: int = 1400) -> str:
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((max_side, max_side))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=88, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _extract_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object, allowing a plain JSON response or one fenced block."""
    candidate = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        candidate = fenced.group(1).strip()
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("Gemini vision model did not return a JSON object")
        value = json.loads(candidate[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Gemini vision response must be a JSON object")
    return value


class GeminiVisionProvider:
    """Single-call multimodal product analysis backed by Gemini."""

    DESCRIPTION_SCHEMA = CloudflareVisionProvider.DESCRIPTION_SCHEMA
    VERIFY_SCHEMA = CloudflareVisionProvider.VERIFY_SCHEMA

    def __init__(self) -> None:
        base_url = (settings.vision_base_url or settings.gemini_base_url).rstrip("/")
        self.url = f"{base_url}/chat/completions"
        self.model = settings.vision_model
        self.headers = {
            "Authorization": f"Bearer {_api_key()}",
            "Content-Type": "application/json",
        }

    async def _generate_json(
        self,
        *,
        system: str,
        prompt: str,
        images: list[str],
        schema: dict[str, Any],
        max_tokens: int,
        stage: str,
    ) -> dict[str, Any]:
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        for image_url in images:
            content.append({"type": "image_url", "image_url": {"url": image_url}})
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": content},
            ],
            "max_tokens": max_tokens,
            "temperature": 0,
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0)) as client:
            response = await client.post(self.url, headers=self.headers, json=body)
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = (exc.response.text or "")[:500]
                raise RuntimeError(
                    f"Gemini {stage} request failed with HTTP {exc.response.status_code}: {detail}"
                ) from exc
            payload = response.json()
        choices = payload.get("choices") or []
        text = ""
        if choices and isinstance(choices[0], dict):
            message = choices[0].get("message") or {}
            text = str(message.get("content") or "")
        if not text.strip():
            raise RuntimeError(f"Gemini {stage} returned an empty response: {payload}")
        return _extract_json_object(text)

    async def describe(self, image_path: Path) -> dict[str, Any]:
        schema_text = json.dumps(self.DESCRIPTION_SCHEMA, ensure_ascii=False)
        prompt = (
            "Analyze this product photograph and return ONE valid JSON object matching this JSON Schema. "
            "Return JSON only, no prose and no markdown fences.\n"
            f"JSON Schema: {schema_text}\n\n"
            "Rules:\n"
            "- Describe only facts visibly supported by the image. Do not invent brand names, model numbers, "
            "ingredients, specifications, certifications, labels or marketing claims.\n"
            "- description_ar MUST be natural professional Modern Standard Arabic, description_en a faithful "
            "English equivalent. Both describe the same visible facts with equivalent detail, 2-4 concise "
            "sentences each.\n"
            "- primary_color_name is the dominant body color of the product itself in concise English, ignoring "
            "background, packaging and lighting. primary_color_hex is a best-effort #RRGGBB or null.\n"
            "- If color is obscured/uncertain, use primary_color_name='Unknown', primary_color_hex=null and "
            "primary_color_confidence below 0.5.\n"
            "- preservation_constraints and generation_prompt must cover features to keep when generating "
            "alternate product images."
        )
        result = await self._generate_json(
            system="You are a visual product analyst that answers with schema-constrained JSON only.",
            prompt=prompt,
            images=[_data_url(image_path)],
            schema=self.DESCRIPTION_SCHEMA,
            max_tokens=1800,
            stage="vision",
        )
        return CloudflareVisionProvider._validate_description(result)

    async def verify(self, reference: Path, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        valid = [
            item for item in candidates
            if item.get("image_path") and Path(item["image_path"]).is_file()
        ]
        if not valid:
            return {
                "relation": "no_match",
                "candidate_product_id": None,
                "confidence": 0.0,
                "explanation": "No readable candidates.",
            }
        labels = "; ".join(
            (
                f"{item['product_id']} (DINO score={item.get('dino_score', item.get('score'))}, "
                f"LightGlue inliers={item.get('geometric_inliers', 0)}, "
                f"inlier ratio={item.get('inlier_ratio', 0.0)})"
            )
            for item in valid
        )
        schema_text = json.dumps(self.VERIFY_SCHEMA, ensure_ascii=False)
        prompt = (
            "The first image is a REFERENCE product photo; each following image is one labelled candidate. "
            "Compare the REFERENCE against every candidate and return ONE valid JSON object matching this JSON "
            "Schema. Return JSON only, no prose and no markdown fences.\n"
            f"JSON Schema: {schema_text}\n\n"
            "Rules:\n"
            "- Similar category or color alone is not proof of the same product.\n"
            "- Candidate labels and local DINOv2/DISK/LightGlue metrics are supporting evidence, not proof.\n"
            f"- Allowed candidate_product_id values are exactly these IDs or null: {labels}.\n"
            "- Use relation same_product only with distinctive identity evidence; similar_concept when "
            "category/design is similar but identity is unproven; no_match when clearly different; uncertain "
            "when evidence is weak. Confidence must be between 0 and 1."
        )
        images = [_data_url(reference)]
        for item in valid:
            images.append(_data_url(Path(item["image_path"]), max_side=900))
        result = await self._generate_json(
            system="You are a strict product-identity verifier that answers with schema-constrained JSON only.",
            prompt=prompt,
            images=images,
            schema=self.VERIFY_SCHEMA,
            max_tokens=1200,
            stage="verification",
        )
        result = CloudflareVisionProvider._validate_verification(result)
        allowed = {str(item["product_id"]) for item in valid}
        if result.get("candidate_product_id") not in allowed:
            result["candidate_product_id"] = None
            if result.get("relation") in {"same_product", "similar_concept"}:
                result["relation"] = "uncertain"
        return result
