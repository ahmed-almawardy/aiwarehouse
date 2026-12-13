"""Bilingual product-description helpers for the AI pipeline.

Products and variants store their descriptions in two columns, ``description_ar`` and ``description_en``. The
canonical "Arabic section, then English section" text below is only how the AI pipeline and the moderator approval
requests carry a generated description around; it is split into the two columns when a product is created.
"""

from __future__ import annotations

import re
from typing import Any

ARABIC_HEADER = "الوصف بالعربية:"
ENGLISH_HEADER = "English description:"

_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def format_bilingual_description(description_ar: str, description_en: str) -> str:
    """Return the canonical persisted format: Arabic section first, English second."""
    arabic = str(description_ar or "").strip()
    english = str(description_en or "").strip()
    if not arabic or not english:
        raise ValueError("Product descriptions must include both Arabic and English.")
    if not _ARABIC_RE.search(arabic):
        raise ValueError("The Arabic product description must contain Arabic text.")
    if not _LATIN_RE.search(english):
        raise ValueError("The English product description must contain English text.")
    return f"{ARABIC_HEADER}\n{arabic}\n\n{ENGLISH_HEADER}\n{english}"


def split_bilingual_description(value: str | None) -> tuple[str | None, str | None]:
    """Read a canonical bilingual description; return (None, None) if legacy/unstructured."""
    text = str(value or "").strip()
    if not text:
        return None, None
    ar_marker = f"{ARABIC_HEADER}\n"
    en_marker = f"\n\n{ENGLISH_HEADER}\n"
    if not text.startswith(ar_marker) or en_marker not in text:
        return None, None
    arabic, english = text[len(ar_marker):].split(en_marker, 1)
    arabic = arabic.strip()
    english = english.strip()
    if not arabic or not english:
        return None, None
    return arabic, english


def normalize_generated_description(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate provider output and attach canonical + structured bilingual fields."""
    result = dict(payload)
    description_ar = (
        result.get("description_ar")
        or result.get("arabic_description")
        or result.get("descriptionArabic")
    )
    description_en = (
        result.get("description_en")
        or result.get("english_description")
        or result.get("descriptionEnglish")
    )

    legacy = result.get("description")
    if (not description_ar or not description_en) and isinstance(legacy, str):
        parsed_ar, parsed_en = split_bilingual_description(legacy)
        description_ar = description_ar or parsed_ar
        description_en = description_en or parsed_en

    if not description_ar or not description_en:
        raise ValueError(
            "The vision model must return both description_ar and description_en; "
            "a monolingual product description is not accepted."
        )

    canonical = format_bilingual_description(str(description_ar), str(description_en))
    parsed_ar, parsed_en = split_bilingual_description(canonical)
    result["description_ar"] = parsed_ar
    result["description_en"] = parsed_en
    result["description"] = canonical
    return result


def resolve_bilingual_description(
    *,
    description: str | None = None,
    description_ar: str | None = None,
    description_en: str | None = None,
) -> str | None:
    """Resolve agent-supplied language fields; reject one-language descriptions.

    A legacy `description` is accepted only when it already follows the
    canonical two-section format. This prevents AI tool calls from persisting
    newly generated monolingual text.
    """
    has_ar = bool(str(description_ar or "").strip())
    has_en = bool(str(description_en or "").strip())

    if has_ar != has_en:
        raise ValueError("Provide both description_ar and description_en.")
    if has_ar and has_en:
        if description and str(description).strip():
            raise ValueError(
                "Provide description_ar and description_en, or a canonical bilingual description, not both."
            )
        return format_bilingual_description(str(description_ar), str(description_en))

    if description and str(description).strip():
        ar, en = split_bilingual_description(description)
        if not ar or not en:
            raise ValueError(
                "Product descriptions must be bilingual. Provide description_ar and description_en separately."
            )
        return format_bilingual_description(ar, en)

    return None
