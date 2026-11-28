from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from PIL import Image, ImageDraw, ImageOps

from app.core.config import settings
from app.services.product_descriptions import normalize_generated_description


class CloudflareVisionProvider:
    """Two-stage Cloudflare image analysis with a JSON-Mode text model.

    Llama 3.2 Vision is used only for image understanding. It returns text
    observations through ``result.response``. A separate text-generation model
    (default: Llama 3.3 70B Instruct) receives those observations and applies
    Cloudflare JSON Mode. The application then validates every field.

    This separation is intentional: Cloudflare's current JSON Mode supported
    model list does not include the Llama 3.2 Vision model.
    """

    DESCRIPTION_SCHEMA: dict[str, Any] = {
        "type": "object",
        "properties": {
            "subject": {"type": "string"},
            "description_ar": {"type": "string"},
            "description_en": {"type": "string"},
            "primary_color_name": {"type": "string"},
            "primary_color_hex": {"type": ["string", "null"]},
            "primary_color_confidence": {"type": "number"},
            "objects": {"type": "array", "items": {"type": "string"}},
            "colors": {"type": "array", "items": {"type": "string"}},
            "materials": {"type": "array", "items": {"type": "string"}},
            "preservation_constraints": {"type": "array", "items": {"type": "string"}},
            "generation_prompt": {"type": "string"},
        },
        "required": [
            "subject", "description_ar", "description_en", "primary_color_name",
            "primary_color_hex", "primary_color_confidence", "objects", "colors",
            "materials", "preservation_constraints", "generation_prompt",
        ],
        "additionalProperties": False,
    }

    VERIFY_SCHEMA: dict[str, Any] = {
        "type": "object",
        "properties": {
            "relation": {
                "type": "string",
                "enum": ["same_product", "similar_concept", "no_match", "uncertain"],
            },
            "candidate_product_id": {"type": ["string", "null"]},
            "confidence": {"type": "number"},
            "explanation": {"type": "string"},
        },
        "required": ["relation", "candidate_product_id", "confidence", "explanation"],
        "additionalProperties": False,
    }

    def __init__(self) -> None:
        if not settings.cloudflare_account_id or not settings.cloudflare_api_token:
            raise RuntimeError("Cloudflare account ID and Workers AI token are required")
        base_url = settings.workers_ai_run_url
        self.vision_url = f"{base_url}/{settings.vision_model}"
        self.structured_url = f"{base_url}/{settings.cloudflare_structured_output_model}"
        # Kept as a compatibility alias for code which inspects provider.url.
        self.url = self.vision_url
        self.headers = {"Authorization": f"Bearer {settings.cloudflare_api_token}"}

    @staticmethod
    def _jpeg_bytes(path: Path, max_side: int = 1400) -> bytes:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((max_side, max_side))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=88, optimize=True)
            return buffer.getvalue()

    @staticmethod
    def _json_object(text: str) -> dict[str, Any]:
        """Parse a JSON object, allowing only a plain JSON response or one fenced block."""
        candidate = text.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", candidate, flags=re.IGNORECASE | re.DOTALL)
        if fenced:
            candidate = fenced.group(1).strip()
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError as exc:
            preview = candidate[:180].replace("\n", " ")
            raise ValueError(
                "Cloudflare structured-output model returned non-JSON text "
                f"(preview={preview!r})"
            ) from exc
        if not isinstance(value, dict):
            raise ValueError("Cloudflare structured output must be a JSON object")
        return value

    @staticmethod
    def _provider_error(payload: dict[str, Any]) -> str | None:
        if payload.get("success") is not False:
            return None
        errors = payload.get("errors") or []
        detail = "; ".join(
            str(item.get("message", item))[:300] if isinstance(item, dict) else str(item)[:300]
            for item in errors[:3]
        )
        return detail or "success=false"

    async def _post_workers_ai(self, url: str, body: dict[str, Any], *, stage: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180.0)) as client:
            response = await client.post(url, headers=self.headers, json=body)
            try:
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                detail = (exc.response.text or "")[:500]
                raise RuntimeError(
                    f"Cloudflare {stage} request failed with HTTP {exc.response.status_code}: {detail}"
                ) from exc
            try:
                payload = response.json()
            except ValueError as exc:
                detail = (response.text or "")[:300]
                raise RuntimeError(
                    f"Cloudflare {stage} returned a non-JSON HTTP envelope: {detail}"
                ) from exc
        if not isinstance(payload, dict):
            raise RuntimeError(f"Cloudflare {stage} response envelope must be an object")
        provider_error = self._provider_error(payload)
        if provider_error:
            raise RuntimeError(f"Cloudflare {stage} failed: {provider_error}")
        return payload

    @staticmethod
    def _vision_text(payload: dict[str, Any]) -> str:
        """Extract ordinary-text observations from the documented vision response."""
        result: Any = payload.get("result", payload)
        if isinstance(result, dict):
            response = result.get("response")
            if isinstance(response, str) and response.strip():
                return response.strip()
            for key in ("text", "output", "generated_text"):
                value = result.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        elif isinstance(result, str) and result.strip():
            return result.strip()
        raise RuntimeError("Cloudflare vision model returned no textual observations")

    @classmethod
    def _structured_object(cls, payload: dict[str, Any]) -> dict[str, Any]:
        """Extract JSON-Mode result.response, supporting object and JSON-string envelopes."""
        result: Any = payload.get("result", payload)
        if isinstance(result, dict):
            response_value = result.get("response")
            if isinstance(response_value, dict):
                return response_value
            if isinstance(response_value, str):
                return cls._json_object(response_value)
            # A few Workers AI compatible endpoints return the parsed object directly.
            if "description_ar" in result or "relation" in result:
                return result
            for key in ("text", "output", "generated_text"):
                value = result.get(key)
                if isinstance(value, dict):
                    return value
                if isinstance(value, str):
                    return cls._json_object(value)
        if isinstance(result, str):
            return cls._json_object(result)
        raise RuntimeError(
            "Cloudflare JSON Mode response did not contain result.response as a JSON object"
        )

    async def _vision_observations(self, prompt: str, image_bytes: bytes) -> str:
        """Stage 1: ask the vision model to describe only visible evidence."""
        body = {
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a visual product analyst. Describe only facts visibly supported by the image. "
                        "Do not attempt to format JSON. Return concise observations as ordinary text."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            # Cloudflare's Llama Vision tutorial uses a data URL for the image input.
            "image": "data:image/jpeg;base64," + base64.b64encode(image_bytes).decode("ascii"),
            "max_tokens": 1400,
            "temperature": 0,
        }
        payload = await self._post_workers_ai(self.vision_url, body, stage="vision")
        return self._vision_text(payload)

    async def _structure_observations(
        self,
        observations: str,
        response_schema: dict[str, Any],
        *,
        task_instruction: str,
    ) -> dict[str, Any]:
        """Stage 2: use a text model documented to support Cloudflare JSON Mode."""
        body = {
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a strict structured-data converter. Convert only the supplied visual observations "
                        "into the requested JSON Schema. Do not add facts, brands, specifications, or claims. "
                        "If a visual attribute is uncertain, express uncertainty using the schema's allowed fields. "
                        "Return no prose or markdown."
                    ),
                },
                {
                    "role": "user",
                    "content": f"{task_instruction}\n\nVISUAL OBSERVATIONS:\n{observations}",
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": response_schema,
            },
            "max_tokens": 1800,
            "temperature": 0,
        }
        payload = await self._post_workers_ai(
            self.structured_url,
            body,
            stage="JSON structuring",
        )
        return self._structured_object(payload)

    @classmethod
    def _validate_description(cls, payload: dict[str, Any]) -> dict[str, Any]:
        required = set(cls.DESCRIPTION_SCHEMA["required"])
        missing = sorted(required - payload.keys())
        if missing:
            raise ValueError(f"Cloudflare product description is missing fields: {', '.join(missing)}")

        for key in ("subject", "primary_color_name", "generation_prompt"):
            if not isinstance(payload.get(key), str) or not payload[key].strip():
                raise ValueError(f"Cloudflare product description field {key} must be a non-empty string")

        for key in ("objects", "colors", "materials", "preservation_constraints"):
            value = payload.get(key)
            if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
                raise ValueError(f"Cloudflare product description field {key} must be an array of strings")

        color_hex = payload.get("primary_color_hex")
        if color_hex is not None and (
            not isinstance(color_hex, str) or re.fullmatch(r"#[0-9A-Fa-f]{6}", color_hex) is None
        ):
            raise ValueError("primary_color_hex must be null or a six-digit #RRGGBB color")

        raw_confidence = payload.get("primary_color_confidence")
        if isinstance(raw_confidence, bool) or not isinstance(raw_confidence, (int, float)):
            raise ValueError("primary_color_confidence must be a JSON number")
        confidence = float(raw_confidence)
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("primary_color_confidence must be between 0 and 1")

        color_name = payload["primary_color_name"].strip()
        if color_name.casefold() == "unknown":
            if color_hex is not None or confidence >= 0.5:
                raise ValueError("Unknown product color requires null HEX and confidence below 0.5")
        elif color_hex is None or confidence < 0.5:
            raise ValueError("A known product color requires a valid HEX and confidence of at least 0.5")

        normalized = normalize_generated_description(payload)
        normalized["primary_color_confidence"] = confidence
        normalized["primary_color_name"] = color_name
        return normalized

    @classmethod
    def _validate_verification(cls, result: dict[str, Any]) -> dict[str, Any]:
        relation = result.get("relation")
        product_id = result.get("candidate_product_id")
        raw_confidence = result.get("confidence")
        if isinstance(raw_confidence, bool) or not isinstance(raw_confidence, (int, float)):
            raise ValueError("Image verification confidence must be a JSON number")
        confidence = float(raw_confidence)
        if relation not in {"same_product", "similar_concept", "no_match", "uncertain"}:
            raise ValueError("Image verification returned an unsupported relation")
        if not 0.0 <= confidence <= 1.0:
            raise ValueError("Image verification confidence must be between 0 and 1")
        if product_id is not None and not isinstance(product_id, str):
            product_id = str(product_id)
        explanation = result.get("explanation")
        if not isinstance(explanation, str):
            raise ValueError("Image verification explanation must be a string")
        return {
            "relation": relation,
            "candidate_product_id": product_id,
            "confidence": confidence,
            "explanation": explanation,
        }

    async def describe(self, image_path: Path) -> dict[str, Any]:
        vision_prompt = (
            "Analyze this product photograph. Describe the product's visible subject, shape, construction, "
            "materials, logos/labels if legible, and visible colors. Identify the dominant body color of the "
            "product itself, ignoring background, packaging and lighting. Mention when color or material is "
            "uncertain. Do not invent brand names, model numbers, ingredients, specifications, certifications, "
            "labels or marketing claims. Note features that must be preserved if generating alternate product images."
        )
        observations = await self._vision_observations(vision_prompt, self._jpeg_bytes(image_path))
        structure_instruction = (
            "Create a product description object. description_ar MUST be natural professional Modern Standard "
            "Arabic, and description_en a faithful English equivalent. Both must describe the same visible facts "
            "with equivalent detail, 2-4 concise sentences each. primary_color_name must be concise English; "
            "primary_color_hex must be a best-effort #RRGGBB or null. If color is obscured/uncertain, use "
            "primary_color_name='Unknown', primary_color_hex=null and confidence below 0.5. Keep facts grounded "
            "in the visual observations. Populate arrays and generation_prompt without inventing details."
        )
        structured = await self._structure_observations(
            observations,
            self.DESCRIPTION_SCHEMA,
            task_instruction=structure_instruction,
        )
        return self._validate_description(structured)

    @staticmethod
    def _contact_sheet(reference: Path, candidates: list[dict[str, Any]]) -> bytes:
        entries: list[tuple[str, Path]] = [("REFERENCE", reference)]
        entries.extend(
            (f"CANDIDATE PRODUCT ID: {item['product_id']}", Path(item["image_path"]))
            for item in candidates
            if item.get("image_path") and Path(item["image_path"]).is_file()
        )
        columns = 2
        cell_w, cell_h, header_h = 420, 360, 42
        rows = (len(entries) + columns - 1) // columns
        sheet = Image.new("RGB", (columns * cell_w, rows * (cell_h + header_h)), "white")
        draw = ImageDraw.Draw(sheet)
        for index, (label, path) in enumerate(entries):
            x = (index % columns) * cell_w
            y = (index // columns) * (cell_h + header_h)
            draw.rectangle((x, y, x + cell_w - 1, y + header_h - 1), fill="#172033")
            draw.text((x + 12, y + 12), label[:58], fill="white")
            try:
                with Image.open(path) as source:
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.thumbnail((cell_w - 20, cell_h - 20))
                    px = x + (cell_w - image.width) // 2
                    py = y + header_h + (cell_h - image.height) // 2
                    sheet.paste(image, (px, py))
            except Exception:
                draw.text((x + 12, y + header_h + 12), "Image could not be opened", fill="red")
        output = io.BytesIO()
        sheet.save(output, format="JPEG", quality=88, optimize=True)
        return output.getvalue()

    async def verify(self, reference: Path, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        valid = [item for item in candidates if item.get("image_path") and Path(item["image_path"]).is_file()]
        if not valid:
            return {"relation": "no_match", "candidate_product_id": None, "confidence": 0.0, "explanation": "No readable candidates."}
        labels = "; ".join(
            (
                f"{item['product_id']} (DINO score={item.get('dino_score', item.get('score'))}, "
                f"LightGlue inliers={item.get('geometric_inliers', 0)}, "
                f"inlier ratio={item.get('inlier_ratio', 0.0)})"
            )
            for item in valid
        )
        vision_prompt = (
            "Compare the REFERENCE tile against each labelled candidate tile in this contact sheet. "
            "Describe visible identity evidence and differences for every candidate. Similar category or color "
            "alone is not proof of the same product. Candidate labels and local DINOv2/DISK/LightGlue metrics "
            "are supporting evidence, not proof. Candidate IDs and metrics: " + labels
        )
        observations = await self._vision_observations(
            vision_prompt,
            self._contact_sheet(reference, valid),
        )
        structure_instruction = (
            "Convert the visual comparison observations into the requested verification object. "
            "Allowed candidate_product_id values are exactly these IDs or null: " + labels + ". "
            "Use relation same_product only with distinctive identity evidence; similar_concept when category/design "
            "is similar but identity is unproven; no_match when clearly different; uncertain when evidence is weak. "
            "Confidence must be between 0 and 1."
        )
        result = await self._structure_observations(
            observations,
            self.VERIFY_SCHEMA,
            task_instruction=structure_instruction,
        )
        result = self._validate_verification(result)
        allowed = {str(item["product_id"]) for item in valid}
        if result.get("candidate_product_id") not in allowed:
            result["candidate_product_id"] = None
            if result.get("relation") in {"same_product", "similar_concept"}:
                result["relation"] = "uncertain"
        return result


class CloudflareFluxImageGenerator:
    """FLUX.2 Klein 4B reference-image editing adapter."""

    VARIANTS = (
        ("studio", "Create a high-end clean studio product photograph. Preserve the exact source product identity, geometry, proportions, colors, materials, logos and visible labels. Change only background and studio lighting."),
        ("lifestyle", "Create a realistic lifestyle product photograph in an appropriate environment. Preserve the product itself as faithfully as possible. Change the surroundings and lighting, not the product design."),
        ("editorial", "Create a premium editorial product photograph with sophisticated composition and background. Keep the source product recognizable and faithful. Do not add, remove or redesign product components."),
    )

    def __init__(self) -> None:
        if not settings.cloudflare_account_id or not settings.cloudflare_api_token:
            raise RuntimeError("Cloudflare account ID and Workers AI token are required")
        self.url = f"{settings.workers_ai_run_url}/{settings.image_generation_model}"
        self.headers = {"Authorization": f"Bearer {settings.cloudflare_api_token}"}

    @staticmethod
    def _reference_bytes(path: Path) -> bytes:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((500, 500))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=90)
            return buffer.getvalue()

    @staticmethod
    def _extract_image(response: httpx.Response) -> bytes:
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("image/"):
            return response.content
        payload = response.json()
        result = payload.get("result", payload)
        encoded = result.get("image") if isinstance(result, dict) else None
        if not encoded:
            raise RuntimeError(f"Workers AI image response did not contain result.image: {payload}")
        return base64.b64decode(encoded)

    async def generate_variants(self, source: Path, description: dict[str, Any]) -> list[dict[str, Any]]:
        output_dir = settings.media_dir / "generated"
        output_dir.mkdir(parents=True, exist_ok=True)
        subject = str(description.get("subject", "the product"))
        constraints = "; ".join(str(x) for x in description.get("preservation_constraints", []))
        reference = self._reference_bytes(source)
        results: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
            for variant, instruction in self.VARIANTS:
                prompt = f"{instruction}\nSubject: {subject}.\nPreservation constraints: {constraints}."
                files = {
                    "input_image_0": (source.name, reference, "image/jpeg"),
                }
                data = {"prompt": prompt, "width": "1024", "height": "1024"}
                response = await client.post(self.url, headers=self.headers, data=data, files=files)
                response.raise_for_status()
                image_bytes = self._extract_image(response)
                filename = f"{uuid4().hex}_{variant}.png"
                output_path = output_dir / filename
                output_path.write_bytes(image_bytes)
                results.append({"variant": variant, "path": str(output_path)})
        return results
