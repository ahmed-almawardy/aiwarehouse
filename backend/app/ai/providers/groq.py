from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from app.core.config import settings
from app.services.product_descriptions import normalize_generated_description


def _client():
    """Create an OpenAI-compatible client pointed at GroqCloud."""
    try:
        from openai import AsyncOpenAI
    except ImportError as exc:
        raise RuntimeError("The `openai` Python package is required for Groq vision") from exc
    api_key = settings.vision_api_key or settings.groq_api_key or settings.chat_api_key
    if not api_key:
        raise RuntimeError(
            "VISION_API_KEY (or CHAT_API_KEY containing a Groq API key) is required"
        )
    return AsyncOpenAI(
        api_key=api_key,
        base_url=settings.vision_base_url or "https://api.groq.com/openai/v1",
        timeout=180.0,
        max_retries=2,
    )


def _data_url(path: Path) -> str:
    """Prepare a compact, orientation-correct JPEG data URL for Groq vision."""
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1280, 1280))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=88, optimize=True)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _parse_json(value: str | None) -> dict[str, Any]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Groq vision model returned an empty response")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", value.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Groq vision model did not return a JSON object")
    result = json.loads(cleaned[start : end + 1])
    if not isinstance(result, dict):
        raise ValueError("Groq vision response must be a JSON object")
    return result


class GroqVisionProvider:
    """Groq-hosted Qwen vision adapter using OpenAI-compatible Chat Completions.

    Qwen 3.8 27B accepts up to three images per request. Candidate verification
    therefore batches at most two catalog candidates alongside the reference.
    """

    MODEL_MAX_IMAGES = 3
    CANDIDATES_PER_VERIFY_REQUEST = MODEL_MAX_IMAGES - 1

    @staticmethod
    def _text_content(response: Any) -> str:
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, TypeError) as exc:
            raise RuntimeError("Groq vision returned an unexpected chat-completion response") from exc
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                item.get("text", "")
                for item in content
                if isinstance(item, dict) and item.get("type") in {"text", "output_text"}
            ]
            return "\n".join(part for part in parts if part)
        raise RuntimeError("Groq vision response did not contain text content")

    async def _complete_json(self, content: list[dict[str, Any]], *, max_tokens: int = 2048) -> dict[str, Any]:
        response = await _client().chat.completions.create(
            model=settings.vision_model,
            messages=[{"role": "user", "content": content}],
            response_format={"type": "json_object"},
            temperature=0.2,
            max_completion_tokens=max_tokens,
        )
        return _parse_json(self._text_content(response))

    async def describe(self, image_path: Path) -> dict[str, Any]:
        prompt = (
            "Analyze this product photo. Return a JSON object with keys: subject, description_ar, "
            "description_en, primary_color_name, primary_color_hex, primary_color_confidence, "
            "objects (array), colors (array), materials (array), preservation_constraints (array), "
            "generation_prompt. description_ar MUST be natural, professional Modern EGYPTIAN Arabic. "
            "description_en MUST be a faithful, natural English equivalent. Both sections must describe "
            "the same visible facts with equivalent detail; Arabic must come first in the final product "
            "description. Write 2-4 concise sentences per language. Describe only what is visible; do not "
            "invent brands, model numbers, ingredients, specifications, certifications or marketing claims. "
            "Identify the dominant visible body color of the product itself; ignore background, packaging "
            "and lighting. Return primary_color_name in concise English, primary_color_hex as a best-effort "
            "six-digit #RRGGBB estimate, and primary_color_confidence from 0 to 1. If the color is obscured "
            "or uncertain, use primary_color_name='Unknown', primary_color_hex=null and confidence below 0.5. "
            "Preserve product geometry, colors, materials, logos and labels. Do not put English prose inside "
            "description_ar or Arabic prose inside description_en."
        )
        payload = await self._complete_json(
            [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": _data_url(image_path)}},
            ],
            max_tokens=2048,
        )
        return normalize_generated_description(payload)

    async def verify(self, reference: Path, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        valid_candidates: list[dict[str, Any]] = []
        for item in candidates:
            candidate_path = Path(str(item.get("image_path", "")))
            product_id = str(item.get("product_id", ""))
            if product_id and candidate_path.is_file():
                valid_candidates.append({**item, "product_id": product_id, "image_path": candidate_path})

        if not valid_candidates:
            return {
                "relation": "no_match",
                "candidate_product_id": None,
                "confidence": 0.0,
                "explanation": "No valid candidate images were available for visual verification.",
            }

        results: list[dict[str, Any]] = []
        for offset in range(0, len(valid_candidates), self.CANDIDATES_PER_VERIFY_REQUEST):
            batch = valid_candidates[offset : offset + self.CANDIDATES_PER_VERIFY_REQUEST]
            content: list[dict[str, Any]] = [
                {
                    "type": "text",
                    "text": (
                        "Compare the reference product photo with the candidate images. Classify the best "
                        "candidate as same_product, similar_concept, no_match, or uncertain. Same product "
                        "requires distinctive identity evidence, not just category or color. Choose a "
                        "candidate_product_id only from the candidate IDs listed below. If none matches, "
                        "return candidate_product_id=null. Return JSON only with keys: relation, "
                        "candidate_product_id, confidence (0 to 1), explanation."
                    ),
                },
                {"type": "text", "text": "REFERENCE IMAGE"},
                {"type": "image_url", "image_url": {"url": _data_url(reference)}},
            ]

            for item in batch:
                content.extend(
                    [
                        {
                            "type": "text",
                            "text": (
                                f"CANDIDATE PRODUCT ID: {item['product_id']}. "
                                f"DINO retrieval score: {item.get('dino_score', item.get('score'))}. "
                                f"DISK/LightGlue geometric inliers: {item.get('geometric_inliers', 0)}. "
                                f"Inlier ratio: {item.get('inlier_ratio', 0.0)}. "
                                "These are visual matching signals, not proof of SKU identity."
                            ),
                        },
                        {
                            "type": "image_url",
                            "image_url": {"url": _data_url(Path(item["image_path"]))},
                        },
                    ]
                )

            # Always no more than three image_url blocks: reference + two candidates.
            result = await self._complete_json(content, max_tokens=1200)
            allowed = {item["product_id"] for item in batch}
            if result.get("candidate_product_id") not in allowed:
                result["candidate_product_id"] = None
                if result.get("relation") in {"same_product", "similar_concept"}:
                    result["relation"] = "uncertain"
            if result.get("relation") not in {"same_product", "similar_concept", "no_match", "uncertain"}:
                result["relation"] = "uncertain"
            try:
                result["confidence"] = max(0.0, min(1.0, float(result.get("confidence", 0))))
            except (TypeError, ValueError):
                result["confidence"] = 0.0
            results.append(result)

        # Prefer a positive identity classification over a high-confidence
        # no-match from a different batch; confidence breaks ties within a class.
        relation_priority = {
            "same_product": 3,
            "similar_concept": 2,
            "uncertain": 1,
            "no_match": 0,
        }
        return max(
            results,
            key=lambda item: (
                relation_priority.get(str(item.get("relation")), 0),
                float(item.get("confidence", 0.0)),
            ),
        )
