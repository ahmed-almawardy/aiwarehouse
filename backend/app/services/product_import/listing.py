"""What a store page gave us: the product and its variants. Any field a store does not show stays empty (skipped)."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

MAX_VARIANTS = 50
MAX_PHOTOS = 20
MAX_VIDEOS = 10


@dataclass
class ImportedVariant:
    sku: str | None = None
    color_name: str | None = None
    color_name_ar: str | None = None
    #: Other choices of the variant (size, storage …), shown after the colour name.
    options: str | None = None
    options_ar: str | None = None
    price: Decimal | None = None
    quantity: int | None = None
    photos: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)


@dataclass
class Listing:
    source: str
    url: str
    name: str | None = None
    name_ar: str | None = None
    brand: str | None = None
    description_en: str | None = None
    description_ar: str | None = None
    #: Colour of a product without colour choices (from its specifications).
    color_name: str | None = None
    color_name_ar: str | None = None
    photos: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    variants: list[ImportedVariant] = field(default_factory=list)
    #: Things worth telling the user (i18n codes): more variants than fit, videos that are streams …
    notes: set[str] = field(default_factory=set)


def unique(values, limit: int | None = None) -> list[str]:
    """Non-empty values in order, without repeats, at most ``limit``."""
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
            if limit is not None and len(seen) >= limit:
                break
    return seen


def describe(bullets: list[str], body: str | None) -> str | None:
    """A description from a store's bullet points ("• …" lines) and its description text."""
    lines = [f"• {line.strip().lstrip('•·-–— ').strip()}" for line in bullets if line.strip()]
    parts = ["\n".join(lines), (body or "").strip()]
    value = "\n\n".join(part for part in parts if part)
    return value or None
