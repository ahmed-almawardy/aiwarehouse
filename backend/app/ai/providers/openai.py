from __future__ import annotations

import asyncio
import base64
import io
import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from openai import AsyncOpenAI
from PIL import Image, ImageOps

from app.core.config import settings
from app.services.product_descriptions import normalize_generated_description


def _vision_client() -> AsyncOpenAI:
    api_key = settings.vision_api_key or settings.chat_api_key
    if not api_key:
        raise RuntimeError("VISION_API_KEY (or CHAT_API_KEY fallback) is required")
    return AsyncOpenAI(api_key=api_key, base_url=settings.vision_base_url or None)


def _image_client() -> AsyncOpenAI:
    api_key = settings.image_generation_api_key or settings.chat_api_key
    if not api_key:
        raise RuntimeError("IMAGE_GENERATION_API_KEY (or CHAT_API_KEY fallback) is required")
    return AsyncOpenAI(api_key=api_key, base_url=settings.image_generation_base_url or None)


def _data_url(path: Path) -> str:
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1280, 1280))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _parse_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("Vision model did not return JSON")
    value = json.loads(cleaned[start : end + 1])
    if not isinstance(value, dict):
        raise ValueError("Vision response must be an object")
    return value


class OpenAIVisionProvider:
    async def describe(self, image_path: Path) -> dict[str, Any]:
        response = await _vision_client().responses.create(
            model=settings.vision_model,
            input=[{
                "role": "user",
                "content": [
                    {"type": "input_text", "text": (
                        "Analyze this product photo. Return valid JSON only with keys: subject, description_ar, "
                        "description_en, primary_color_name, primary_color_hex, primary_color_confidence, "
                        "objects (array), colors (array), materials (array), preservation_constraints (array), generation_prompt. "
                        "description_ar MUST be a natural, professional Modern Standard Arabic product description. "
                        "description_en MUST be a faithful, natural English equivalent. Both sections must describe "
                        "the same visible facts with equivalent detail; Arabic must come first in the final product "
                        "description. Write 2-4 concise sentences per language. Describe only what is visible; do not "
                        "invent brands, model numbers, ingredients, specifications, certifications or marketing claims. "
                        "Also identify the dominant visible body color of the product itself (ignore background, packaging and lighting). "
                        "Return primary_color_name in concise English, primary_color_hex as a best-effort six-digit #RRGGBB "
                        "estimate, and primary_color_confidence from 0 to 1. If the product color is obscured or uncertain, "
                        "use primary_color_name='Unknown', primary_color_hex=null and confidence below 0.5. "
                        "Preserve product geometry, colors, materials, logos and labels. Do not put English text inside "
                        "description_ar or Arabic prose inside description_en (brand/model names may remain unchanged)."
                    )},
                    {"type": "input_image", "image_url": _data_url(image_path), "detail": "high"},
                ],
            }],
        )
        return normalize_generated_description(_parse_json(response.output_text))

    async def verify(self, reference: Path, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        content: list[dict[str, Any]] = [
            {"type": "input_text", "text": (
                "Compare the reference product photo with candidate images. Classify as same_product, "
                "similar_concept, no_match, or uncertain. Same product requires distinctive identity evidence, "
                "not just category/color. Return JSON only: relation, candidate_product_id, confidence, explanation."
            )},
            {"type": "input_text", "text": "REFERENCE IMAGE"},
            {"type": "input_image", "image_url": _data_url(reference), "detail": "high"},
        ]
        for item in candidates:
            path = Path(item["image_path"])
            if path.is_file():
                content.extend([
                    {"type": "input_text", "text": (
                        f"CANDIDATE PRODUCT ID: {item['product_id']}. "
                        f"DINO retrieval score: {item.get('dino_score', item.get('score'))}. "
                        f"DISK/LightGlue geometric inliers: {item.get('geometric_inliers', 0)}. "
                        f"Inlier ratio: {item.get('inlier_ratio', 0.0)}. "
                        "These are visual matching signals, not proof of SKU identity."
                    )},
                    {"type": "input_image", "image_url": _data_url(path), "detail": "high"},
                ])
        response = await _vision_client().responses.create(
            model=settings.vision_model,
            input=[{"role": "user", "content": content}],
        )
        result = _parse_json(response.output_text)
        allowed = {str(item["product_id"]) for item in candidates}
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
        return result


class OpenAIImageGenerator:
    VARIANTS = (
        ("studio", "Create a high-end clean studio product photograph. Preserve exact product identity, geometry, proportions, colors, materials, logo and labels. Change background and studio lighting only."),
        ("lifestyle", "Create a realistic lifestyle product photograph. Preserve the source product itself; change the environment and lighting, not the product design."),
        ("editorial", "Create a premium editorial product photograph. Preserve the source product identity and all visible features; change composition and background only."),
    )

    async def generate_variants(self, source: Path, description: dict[str, Any]) -> list[dict[str, Any]]:
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        subject = str(description.get("subject", "the product"))
        constraints = "; ".join(str(item) for item in description.get("preservation_constraints", []))
        result: list[dict[str, Any]] = []
        client = _image_client()
        for variant, instruction in self.VARIANTS:
            with source.open("rb") as file:
                response = await client.images.edit(
                    model=settings.image_generation_model,
                    image=file,
                    prompt=f"{instruction}\nSubject: {subject}.\nPreserve: {constraints}",
                    size="1024x1024",
                    quality="high",
                    output_format="png",
                )
            if not response.data or not response.data[0].b64_json:
                raise RuntimeError(f"OpenAI returned no image for variant {variant}")
            filename = f"{uuid4().hex}_{variant}.png"
            path = output_dir / filename
            path.write_bytes(base64.b64decode(response.data[0].b64_json))
            result.append({"variant": variant, "path": str(path)})
        return result
